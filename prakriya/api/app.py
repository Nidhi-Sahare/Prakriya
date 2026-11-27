"""FastAPI application factory. Run with `uvicorn prakriya.api.app:app`."""
from __future__ import annotations

import json
import sqlite3
from contextlib import asynccontextmanager
from math import isfinite
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from prakriya import __version__
from prakriya.api.routes.assembly import build_router
from prakriya.api.routes.projects import project_router
from prakriya.api.sessions import SessionNotFound, SessionStore
from prakriya.api.uploads import manual_uploads
from prakriya.assembly.config import EngineConfig
from prakriya.database import Database, is_lock_error
from prakriya.manual.ocr import OCR
from prakriya.manual.ollama import Ollama
from prakriya.manual.pipeline import DocumentProcessor
from prakriya.manual.validator import validate_plan
from prakriya.projects.errors import ProjectError
from prakriya.projects.files import FileStorage
from prakriya.projects.manuals import ProjectManuals
from prakriya.projects.store import ProjectStore
from prakriya.schemas import AssemblyPlan, PlanIssue
from prakriya.settings import load_settings, resolve
from prakriya.vocab import MODEL_VERBS
from prakriya.vision.service import VideoAnalysis


def create_app(settings: dict | None = None, *, shared_vision: VideoAnalysis | None = None) -> FastAPI:
    cfg = settings or load_settings()
    storage = cfg.get("storage", {})
    database = storage.get("session_db") or Path(storage.get("data_dir", "data/prakriya")) / "sessions.sqlite3"
    database = Database(resolve(database))
    store = SessionStore(database, EngineConfig.from_dict(cfg.get("assembly")))
    projects = ProjectStore(database, store)
    manual_cfg = cfg.get("manual", {})
    llm = cfg.get("llm", {})
    files = FileStorage(resolve(storage.get("project_files") or Path(storage.get("data_dir", "data/prakriya")) /
                                "projects"), database)
    manuals = ProjectManuals(
        database, files, DocumentProcessor(OCR(**cfg.get("ocr", {})), manual_cfg.get("max_pdf_pages", 40),
                                    manual_cfg.get("ocr_min_characters", 25)),
        Ollama(host=llm.get("host", Ollama.host), text_model=llm.get("text_model"), vision_model=llm.get("vision_model"),
               timeout_s=llm.get("timeout_s", 120)),
        project_file_limit=manual_cfg.get("max_project_files", 12),
        max_vision_pages=llm.get("max_vision_pages", 16), max_context_chars=llm.get("max_context_chars", 50000),
    )
    models_dir = resolve(cfg.get("model", {}).get("models_dir", "models"))
    vision_cfg = cfg.get("vision", {})
    video_analysis = shared_vision if shared_vision is not None else VideoAnalysis(
        resolve(vision_cfg["cache_db"]) if vision_cfg.get("cache_db") else database.path.with_name("video-cache.sqlite3"),
        vision_cfg,
    )

    def initialize_storage():
        store.validate_sessions()
        files.collect()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize_storage()
        yield

    app = FastAPI(title="Prakriya", version=__version__, lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=cfg["server"].get("cors_origins", []),
                       allow_methods=["*"], allow_headers=["*"])
    app.state.sessions = store
    app.state.initialize_storage = initialize_storage
    app.include_router(build_router(store))
    app.include_router(project_router(projects, manuals, max_file_bytes=manual_cfg.get("max_file_bytes", 20 * 1024**2),
                                      max_request_bytes=manual_cfg.get("max_request_bytes", 48 * 1024**2),
                                      max_upload_files=manual_cfg.get("max_upload_files", 8)))

    @app.exception_handler(ProjectError)
    async def project_error(request: Request, exc: ProjectError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"detail": exc.detail})

    @app.exception_handler(SessionNotFound)
    async def session_not_found(request: Request, exc: SessionNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={
            "detail": {"code": "session_not_found", "message": f"No session '{exc.args[0]}'."},
        })

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = jsonable_encoder(exc.errors(), custom_encoder={
            float: lambda value: value if isfinite(value) else str(value),
        })
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        if not is_lock_error(exc):
            raise exc
        return JSONResponse(status_code=503, headers={"Retry-After": "1"}, content={
            "detail": {"code": "session_store_busy", "message": "Session storage is busy. Try again shortly."},
        })

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/api/vocab")
    def vocab() -> dict:
        return {"model_verbs": list(MODEL_VERBS)}

    @app.get("/api/models")
    def models(verify: bool = False) -> dict:
        """List model cards and optionally verify the configured vision bundle."""
        bundles = []
        for path in sorted(models_dir.glob("*/model_card.json")):
            verified = False if verify else None
            try:
                card = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(card, dict):
                    raise ValueError("expected an object")
                json.dumps(card, allow_nan=False)
                error = None
                if verify and path.parent.resolve() == video_analysis.bundle_path:
                    status = video_analysis.status()
                    error = status.get("reason") or status.get("model_warning")
                    verified = error is None
                elif verify:
                    error = "Model verification is unavailable for bundles outside the vision configuration."
            except (OSError, ValueError):
                card = {}
                error = "Unreadable or invalid model card."
            bundles.append({
                "name": path.parent.name, "path": str(path.parent), "task_vocab": card.get("task_vocab"),
                "ensemble_size": card.get("ensemble_size"), "synthetic_training_data": card.get("synthetic_training_data"),
                "verified": verified, "error": error,
            })
        return {"models_dir": str(models_dir), "bundles": bundles}

    @app.get("/api/vision/status")
    def vision_status() -> dict:
        return video_analysis.status()

    @app.post("/api/vision/analyze")
    async def analyze_video(request: Request, task: str | None = Query(default=None, max_length=100)) -> dict:
        maximum = 50 * 1024**2
        (filename, _, data), = await manual_uploads(request, maximum, maximum + 64 * 1024, 1)
        return await run_in_threadpool(video_analysis.analyze, filename, data, task)

    @app.post("/api/plans/validate", response_model=list[PlanIssue])
    def validate(plan: AssemblyPlan) -> list[PlanIssue]:
        return validate_plan(plan)

    @app.get("/api/plans/{plan_id}")
    def get_plan(plan_id: str) -> AssemblyPlan:
        plan = projects.lookup_plan(plan_id)
        if plan is not None:
            return plan
        raise HTTPException(status_code=501, detail="Plan storage arrives with manual upload (Phase 4).")

    return app


app = create_app()
