"""Request and response models for persistent projects."""
from typing import Literal

from pydantic import Field, JsonValue

from prakriya.manual.schemas import ManualAnalysis, ManualContent
from prakriya.schemas import AssemblyPlan, PlanIssue, Strict

PlanStatus = Literal["unprocessed", "processing", "draft", "reviewed", "approved"]


class ProjectCreate(Strict):
    name: str = Field(min_length=1, max_length=200)
    product: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    settings: dict[str, JsonValue] = Field(default_factory=dict)


class ProjectUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    product: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    settings: dict[str, JsonValue] | None = None


class SessionSummary(Strict):
    session_id: str
    status: str
    current_step_id: int | None
    total_steps: int
    confirmed_steps: int
    skipped_steps: int
    created_at: str
    updated_at: str


class Project(Strict):
    id: str
    name: str
    product: str
    description: str | None
    settings: dict[str, JsonValue]
    created_at: str
    updated_at: str
    status: Literal["not_started", "in_progress", "completed"]
    plan_status: PlanStatus
    revision: int
    file_count: int
    latest_session: SessionSummary | None


class ManualFile(Strict):
    id: str
    filename: str
    media_type: str
    size: int
    position: int
    created_at: str
    processed: bool


class PlanView(Strict):
    status: PlanStatus
    revision: int
    plan: AssemblyPlan | None
    issues: list[PlanIssue]


class ProcessRequest(Strict):
    generate_plan: bool = True
    replace_plan: bool = False
    refresh_documents: bool = False


class ContentView(Strict):
    documents: list[ManualContent]
    analysis: ManualAnalysis | None


class ProcessResult(ContentView):
    plan: PlanView


class ProjectDetail(Project):
    files: list[ManualFile]
    plan: PlanView


class ProjectResume(Strict):
    project: ProjectDetail
    session_state: dict | None
