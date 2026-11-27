"""Project, manual, plan review, and project-linked session endpoints."""
from urllib.parse import quote

from fastapi import APIRouter, Body, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from prakriya.api.routes.assembly import CommandResponse
from prakriya.api.uploads import manual_uploads
from prakriya.projects.manuals import ProjectManuals
from prakriya.projects.schemas import (
    ContentView, ManualFile, PlanView, ProcessRequest, ProcessResult, Project, ProjectCreate, ProjectDetail,
    ProjectResume, ProjectUpdate, SessionSummary,
)
from prakriya.projects.store import ProjectStore
from prakriya.schemas import AssemblyPlan

_UPLOAD_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {
    "schema": {"type": "object", "required": ["files"],
               "properties": {"files": {"type": "array", "items": {"type": "string", "format": "binary"}}}}
}}}}
_BINARY_SCHEMA = {"schema": {"type": "string", "format": "binary"}}


def project_router(projects: ProjectStore, manuals: ProjectManuals, *, max_file_bytes: int,
                   max_request_bytes: int, max_upload_files: int) -> APIRouter:
    router = APIRouter(prefix="/api/projects", tags=["projects"], responses={
        404: {"description": "Project, file or diagram not found"},
        409: {"description": "Conflict with the current project state or revision"},
        422: {"description": "Invalid request, manual or plan"},
    })

    @router.post("", status_code=201, response_model=Project)
    def create_project(body: ProjectCreate):
        return projects.create(body)

    @router.get("", response_model=list[Project])
    def list_projects():
        return projects.list_projects()

    @router.get("/{project_id}", response_model=ProjectDetail)
    def get_project(project_id: str):
        return projects.get(project_id)

    @router.patch("/{project_id}", response_model=Project)
    def update_project(project_id: str, body: ProjectUpdate):
        return projects.update(project_id, body)

    @router.delete("/{project_id}", status_code=204)
    def delete_project(project_id: str):
        projects.delete(project_id)
        manuals.files.collect()

    @router.get("/{project_id}/resume", response_model=ProjectResume)
    def resume_project(project_id: str):
        return projects.resume(project_id)

    @router.get("/{project_id}/sessions", response_model=list[SessionSummary])
    def list_sessions(project_id: str):
        return projects.list_sessions(project_id)

    @router.post("/{project_id}/sessions", status_code=201, response_model=CommandResponse)
    def create_session(project_id: str, config: dict[str, float] = Body(default_factory=dict, embed=True),
                       manual_only: bool = Body(False)):
        engine = projects.create_session(project_id, config, manual_only=manual_only)
        return CommandResponse(applied=True, guidance=None, state=engine.state())

    @router.post("/{project_id}/files", status_code=201, response_model=list[ManualFile], openapi_extra=_UPLOAD_BODY,
                 responses={400: {"description": "Malformed multipart request"},
                            413: {"description": "Upload or project limit exceeded"},
                            415: {"description": "Unsupported upload format"}})
    async def upload_files(project_id: str, request: Request):
        uploads = await manual_uploads(request, max_file_bytes, max_request_bytes, max_upload_files)
        return await run_in_threadpool(manuals.upload, project_id, uploads)

    @router.get("/{project_id}/files", response_model=list[ManualFile])
    def list_files(project_id: str):
        return manuals.list_files(project_id)

    @router.get("/{project_id}/files/{file_id}", response_model=ManualFile)
    def get_file(project_id: str, file_id: str):
        return manuals.get(project_id, file_id)

    @router.get("/{project_id}/files/{file_id}/download", response_class=Response,
                responses={200: {"content": {kind: _BINARY_SCHEMA for kind in
                                             ("application/pdf", "image/png", "image/jpeg")}}})
    def download_file(project_id: str, file_id: str):
        file, data = manuals.download(project_id, file_id)
        return Response(data, media_type=file.media_type, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(file.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
        })

    @router.delete("/{project_id}/files/{file_id}", status_code=204)
    def delete_file(project_id: str, file_id: str):
        manuals.delete(project_id, file_id)

    @router.get("/{project_id}/diagrams/{asset_id}", response_class=Response,
                responses={200: {"content": {"image/jpeg": _BINARY_SCHEMA}}})
    def get_diagram(project_id: str, asset_id: str):
        return Response(manuals.asset(project_id, asset_id), media_type="image/jpeg",
                        headers={"X-Content-Type-Options": "nosniff"})

    @router.get("/{project_id}/content", response_model=ContentView)
    def get_content(project_id: str):
        return manuals.content(project_id)

    @router.post("/{project_id}/process", response_model=ProcessResult)
    def process_manuals(project_id: str, body: ProcessRequest = Body(default_factory=ProcessRequest)):
        return manuals.process(project_id, body)

    @router.get("/{project_id}/plan", response_model=PlanView)
    def get_plan(project_id: str):
        return projects.get_plan(project_id)

    @router.put("/{project_id}/plan", response_model=PlanView)
    def save_plan(project_id: str, plan: AssemblyPlan, revision: int | None = Query(None, ge=0)):
        return projects.save_plan(project_id, plan, revision)

    @router.post("/{project_id}/plan/review", response_model=PlanView)
    def review_plan(project_id: str, revision: int | None = Query(None, ge=0)):
        return projects.review_plan(project_id, revision)

    @router.post("/{project_id}/plan/approve", response_model=PlanView)
    def approve_plan(project_id: str, revision: int | None = Query(None, ge=0)):
        return projects.review_plan(project_id, revision, approve=True)

    return router
