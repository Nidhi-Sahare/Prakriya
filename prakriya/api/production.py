"""Same-origin hosted Prakriya with isolated, persistent browser workspaces."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import re
import secrets
import shutil
from contextlib import asynccontextmanager
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import HTTPConnection
from starlette.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles

from prakriya.api.app import create_app
from prakriya.settings import load_settings
from prakriya.vision.service import VideoAnalysis

_COOKIE = "prakriya_workspace"
_ID = re.compile(r"[0-9a-f]{32}\Z")
_SIZE_LIMIT = 52 * 1024**2
_JSON_LIMIT = 2 * 1024**2
_PUBLIC_API = {"/api/health", "/api/vocab", "/api/models", "/api/vision/status", "/api/vision/analyze", "/api/plans/validate"}


def _error(status, code, message, retry_after=None):
    headers = {"Retry-After": str(retry_after)} if retry_after else {}
    return JSONResponse({"detail": {"code": code, "message": message}}, status, headers)


def create_production_app():
    data_root = Path(os.environ.get("PRAKRIYA_DATA_DIR", "/var/lib/prakriya")).resolve()
    dist = Path(os.environ.get("PRAKRIYA_STATIC_DIR", "frontend/dist")).resolve()
    origin = os.environ.get("PRAKRIYA_PUBLIC_ORIGIN")
    if not origin and os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        origin = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"]
    if not origin:
        raise RuntimeError("Set PRAKRIYA_PUBLIC_ORIGIN or attach a Railway public domain.")
    parts = urlsplit(origin)
    if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or
            parts.path or parts.query or parts.fragment or
            parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1"}):
        raise RuntimeError("PRAKRIYA_PUBLIC_ORIGIN must be an HTTPS origin, or loopback HTTP for local testing.")
    key = os.environ.get("PRAKRIYA_COOKIE_SECRET", "")
    if len(key) < 32:
        raise RuntimeError("Set PRAKRIYA_COOKIE_SECRET to a stable random secret of at least 32 characters.")
    mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    if os.environ.get("RAILWAY_ENVIRONMENT_NAME") and (not mount or data_root != Path(mount).resolve()):
        raise RuntimeError("Attach a Railway volume at PRAKRIYA_DATA_DIR before serving traffic.")
    if not (dist / "index.html").is_file():
        raise RuntimeError("The built frontend is missing.")
    data_root.mkdir(parents=True, exist_ok=True)

    config = load_settings()
    config["server"]["cors_origins"] = []
    for variable, setting in (("PRAKRIYA_OLLAMA_HOST", "host"), ("PRAKRIYA_OLLAMA_TEXT_MODEL", "text_model"),
                              ("PRAKRIYA_OLLAMA_VISION_MODEL", "vision_model")):
        if os.environ.get(variable):
            config["llm"][setting] = os.environ[variable]

    vision = VideoAnalysis(data_root / "video-cache.sqlite3", config["vision"])

    def storage_app(folder):
        settings = deepcopy(config)
        settings["storage"].update(data_dir=str(folder), project_files=None, session_db=None)
        app = create_app(settings, shared_vision=vision)
        app.state.initialize_storage()
        return app

    @lru_cache(maxsize=16)
    def workspace(owner):
        return storage_app(data_root / "workspaces" / owner)

    shared_api = storage_app(data_root / "shared-api")

    @asynccontextmanager
    async def lifespan(app):
        status = await run_in_threadpool(vision.status)
        if not status["available"] or len(status["tasks"]) != 4 or status["model_warning"]:
            raise RuntimeError("The hosted MediaPipe runtime and five-seed PAPNet bundle must be ready.")
        yield

    def signed(owner):
        mac = hmac.new(key.encode(), owner.encode(), hashlib.sha256).hexdigest()
        return f"{owner}.{mac}"

    def owner_for(connection):
        token = connection.cookies.get(_COOKIE, "")
        owner = token.partition(".")[0]
        if _ID.fullmatch(owner) and hmac.compare_digest(signed(owner), token):
            return owner
        return None

    site = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @site.get("/", include_in_schema=False)
    def homepage(request: Request):
        response = FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
        if not owner_for(request):
            response.set_cookie(_COOKIE, signed(secrets.token_hex(16)), max_age=90 * 86400,
                                httponly=True, secure=parts.scheme == "https", samesite="lax")
        return response

    site.mount("/", StaticFiles(directory=dist), name="frontend")
    expensive = asyncio.Lock()
    writes = asyncio.Lock()
    last_analysis = float("-inf")

    async def route(scope, receive, send):
        nonlocal last_analysis
        if scope["type"] != "http":
            await site(scope, receive, send)
            return
        request = HTTPConnection(scope)
        path = scope["path"]

        async def protected_send(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"same-origin"),
                    (b"permissions-policy", b"camera=(self), microphone=(self), geolocation=()"),
                ])
                if path.startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
            await send(message)

        async def fail(status, code, message, retry_after=None):
            await _error(status, code, message, retry_after)(scope, receive, protected_send)

        if not path.startswith("/api/"):
            await site(scope, receive, protected_send)
            return

        method = scope["method"]
        mutating = method not in {"GET", "HEAD", "OPTIONS"}
        origin_header = request.headers.get("origin")
        if mutating and ((origin_header and origin_header != origin) or
                         request.headers.get("sec-fetch-site") == "cross-site"):
            await fail(403, "origin_rejected", "Open Prakriya on its public website before submitting changes.")
            return

        owner = owner_for(request)
        if not owner and (path not in _PUBLIC_API or mutating):
            await fail(401, "workspace_required", "Open the Prakriya homepage to start a private browser workspace.")
            return

        content_type = request.headers.get("content-type", "")
        if mutating and content_type.lower().startswith("multipart/form-data"):
            limit = _SIZE_LIMIT  # File endpoints also count streamed multipart bytes.
        else:
            limit = _JSON_LIMIT
        length = request.headers.get("content-length", "")
        if length.isdecimal() and int(length) > limit:
            await fail(413, "request_too_large", "This request exceeds the upload limit.")
            return

        request_body = receive
        if mutating and limit == _JSON_LIMIT and not length:
            # Uvicorn also accepts HTTP chunked bodies without Content-Length.
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > limit:
                    await fail(413, "request_too_large", "This request exceeds the upload limit.")
                    return
                if not message.get("more_body"):
                    break

            async def request_body():
                return {"type": "http.request", "body": bytes(body), "more_body": False}

        async def serve():
            current = shared_api if path in _PUBLIC_API else await run_in_threadpool(workspace, owner)
            await current(scope, request_body, protected_send)

        heavy = method == "POST" and (path == "/api/vision/analyze" or path.endswith(("/process", "/files")))
        if heavy:
            if expensive.locked() or monotonic() - last_analysis < 2:
                await fail(429, "processing_busy", "The server is processing another upload. Try again shortly.", 3)
                return
            async with expensive:
                free_bytes = await run_in_threadpool(lambda: shutil.disk_usage(data_root).free)
                if free_bytes < 96 * 1024**2:
                    await fail(507, "storage_full", "The server needs more storage before it can accept uploads.")
                    return
                try:
                    await serve()
                finally:
                    last_analysis = monotonic()
        elif mutating:
            if writes.locked():
                await fail(429, "workspace_busy", "Another change is being saved. Try again shortly.", 1)
                return
            async with writes:
                await serve()
        else:
            await serve()

    return TrustedHostMiddleware(route, allowed_hosts=[parts.hostname, "healthcheck.railway.app"])
