"""Project and plan transactions built on the shared session database."""
import json
import sqlite3
import uuid
from time import time

from prakriya.api.sessions import SessionStore
from prakriya.database import Database, json_text, timestamp
from prakriya.manual.schemas import ManualAnalysis, ManualContent
from prakriya.projects.errors import ProjectError
from prakriya.projects.plan_review import project_plan_issues
from prakriya.projects.schemas import (
    ContentView, ManualFile, PlanView, Project, ProjectCreate,
    ProjectDetail, ProjectResume, ProjectUpdate, SessionSummary,
)
from prakriya.schemas import AssemblyPlan, ReviewStatus, Severity


def project_row(db: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ProjectError(404, "project_not_found", "Project does not exist.")
    return row


def is_processing(row: sqlite3.Row) -> bool:
    return row["processing_until"] is not None and row["processing_until"] > time()


def require_idle(row: sqlite3.Row) -> None:
    if is_processing(row):
        raise ProjectError(409, "project_processing", "Wait for manual processing to finish.")


def manual_rows(db: sqlite3.Connection, project_id: str) -> list[sqlite3.Row]:
    return db.execute("SELECT * FROM manual_files WHERE project_id = ? ORDER BY position", (project_id,)).fetchall()


def file_view(row: sqlite3.Row) -> ManualFile:
    return ManualFile(id=row["id"], filename=row["filename"], media_type=row["media_type"], size=row["size"],
                      position=row["position"], created_at=row["created_at"], processed=row["content"] is not None)


def content_view(db: sqlite3.Connection, row: sqlite3.Row) -> ContentView:
    return ContentView(documents=[ManualContent.model_validate_json(f["content"])
                                  for f in manual_rows(db, row["id"]) if f["content"] is not None],
                       analysis=ManualAnalysis.model_validate_json(row["analysis"]) if row["analysis"] else None)


def stored_plan(row: sqlite3.Row) -> AssemblyPlan | None:
    return AssemblyPlan.model_validate_json(row["plan"]) if row["plan"] is not None else None


def plan_view(db: sqlite3.Connection, row: sqlite3.Row) -> PlanView:
    plan = stored_plan(row)
    issues = project_plan_issues(plan, content_view(db, row).documents) if plan else []
    return PlanView(plan=plan, status="processing" if is_processing(row) else row["plan_status"],
                    revision=row["revision"], issues=issues)


def write_plan(db: sqlite3.Connection, project_id: str, plan: AssemblyPlan, status: str) -> None:
    db.execute("""UPDATE projects SET plan = ?, plan_status = ?, updated_at = ?, revision = revision + 1
                  WHERE id = ?""", (json_text(plan.model_dump()), status, timestamp(), project_id))


def _session_summary(row: sqlite3.Row) -> SessionSummary:
    core = json.loads(row["snapshot"])["core"]
    steps = list(core["steps"].values())
    return SessionSummary(session_id=row["session_id"], status=core["status"], current_step_id=core["current_step_id"],
                          total_steps=len(steps), confirmed_steps=sum(s["state"] == "completed" for s in steps),
                          skipped_steps=sum(s["state"] == "skipped" for s in steps),
                          created_at=row["created_at"], updated_at=row["updated_at"])


_SESSION_SUMMARIES = """SELECT session_id, created_at, updated_at, snapshot FROM sessions
                       WHERE project_id = ? ORDER BY updated_at DESC, session_id DESC"""


class ProjectStore:
    def __init__(self, database: Database, sessions: SessionStore):
        self.database = database
        self.sessions = sessions

    @staticmethod
    def _project(db: sqlite3.Connection, row: sqlite3.Row) -> Project:
        latest = db.execute(_SESSION_SUMMARIES + " LIMIT 1", (row["id"],)).fetchone()
        session = _session_summary(latest) if latest else None
        status = "not_started"
        if session and session.status != "idle":
            status = "completed" if session.status == "completed" else "in_progress"
        return Project(id=row["id"], name=row["name"], product=row["product"], description=row["description"],
                       settings=json.loads(row["settings"]), created_at=row["created_at"], updated_at=row["updated_at"],
                       status=status, plan_status="processing" if is_processing(row) else row["plan_status"],
                       revision=row["revision"], latest_session=session,
                       file_count=db.execute("SELECT COUNT(*) FROM manual_files WHERE project_id = ?",
                                             (row["id"],)).fetchone()[0])

    def create(self, body: ProjectCreate) -> Project:
        project_id, now = uuid.uuid4().hex, timestamp()
        try:
            settings = json_text(body.settings)
        except ValueError as exc:
            raise ProjectError(422, "invalid_settings", "Project settings must contain finite JSON values.") from exc
        with self.database.write() as db:
            db.execute("""INSERT INTO projects(id, name, product, description, created_at, updated_at, settings)
                          VALUES (?, ?, ?, ?, ?, ?, ?)""",
                       (project_id, body.name, body.product, body.description, now, now, settings))
            return self._project(db, project_row(db, project_id))

    def list_projects(self) -> list[Project]:
        with self.database.read() as db:
            return [self._project(db, row) for row in db.execute("SELECT * FROM projects ORDER BY updated_at DESC, id")]

    def _detail(self, db: sqlite3.Connection, row: sqlite3.Row) -> ProjectDetail:
        return ProjectDetail(**self._project(db, row).model_dump(),
                             files=[file_view(f) for f in manual_rows(db, row["id"])], plan=plan_view(db, row))

    def get(self, project_id: str) -> ProjectDetail:
        with self.database.read() as db:
            return self._detail(db, project_row(db, project_id))

    def resume(self, project_id: str) -> ProjectResume:
        with self.database.read() as db:
            project = self._detail(db, project_row(db, project_id))
            latest = project.latest_session
            session = self.sessions.load_in(db, latest.session_id).state() if latest else None
            return ProjectResume(project=project, session_state=session)

    def update(self, project_id: str, body: ProjectUpdate) -> Project:
        edits = body.model_dump(exclude_unset=True)
        if any(edits.get(field, "") is None for field in ("name", "product", "settings")):
            raise ProjectError(422, "null_project_field", "Name, product and settings cannot be null.")
        if "settings" in edits:
            try:
                edits["settings"] = json_text(edits["settings"])
            except ValueError as exc:
                raise ProjectError(422, "invalid_settings", "Project settings must contain finite JSON values.") from exc
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            if edits:
                db.execute("""UPDATE projects SET name = ?, product = ?, description = ?, settings = ?,
                              updated_at = ?, revision = revision + 1 WHERE id = ?""",
                           (*(edits.get(key, row[key]) for key in ("name", "product", "description", "settings")),
                            timestamp(), project_id))
            return self._project(db, project_row(db, project_id))

    def delete(self, project_id: str) -> None:
        with self.database.write() as db:
            require_idle(project_row(db, project_id))
            db.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    def list_sessions(self, project_id: str) -> list[SessionSummary]:
        with self.database.read() as db:
            project_row(db, project_id)
            return [_session_summary(row) for row in db.execute(_SESSION_SUMMARIES, (project_id,))]

    def get_plan(self, project_id: str) -> PlanView:
        with self.database.read() as db:
            return plan_view(db, project_row(db, project_id))

    def lookup_plan(self, plan_id: str) -> AssemblyPlan | None:
        with self.database.connect() as db:
            row = db.execute("SELECT plan FROM projects WHERE id = ?", (plan_id,)).fetchone()
            return stored_plan(row) if row else None

    @staticmethod
    def _check_revision(row: sqlite3.Row, revision: int | None) -> None:
        if revision is not None and revision != row["revision"]:
            raise ProjectError(409, "revision_conflict", "Reload the project before saving changes.",
                               revision=row["revision"])

    def save_plan(self, project_id: str, plan: AssemblyPlan, revision: int | None) -> PlanView:
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            self._check_revision(row, revision)
            previous = stored_plan(row)
            provenance = ({**previous.extractor, "user_edited": True} if previous
                          else {"origin": "manual", "user_edited": True})
            draft = plan.model_copy(update={"plan_id": project_id, "review_status": ReviewStatus.DRAFT,
                                            "extractor": provenance})
            write_plan(db, project_id, draft, "draft")
            return plan_view(db, project_row(db, project_id))

    def review_plan(self, project_id: str, revision: int | None, *, approve: bool = False) -> PlanView:
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            self._check_revision(row, revision)
            view = plan_view(db, row)
            expected = "reviewed" if approve else "draft"
            if view.status != expected or not view.plan:
                raise ProjectError(409, "invalid_plan_status", f"The plan must be {expected} first.")
            if approve and any(issue.severity == Severity.BLOCKING for issue in view.issues):
                raise ProjectError(422, "plan_has_blocking_issues", "Resolve blocking issues before approving.",
                                   issues=[issue.model_dump(mode="json") for issue in view.issues])
            status = "approved" if approve else "reviewed"
            plan = view.plan.model_copy(update={"review_status": (
                ReviewStatus.APPROVED if approve else ReviewStatus.IN_REVIEW)})
            write_plan(db, project_id, plan, status)
            return plan_view(db, project_row(db, project_id))

    def create_session(self, project_id: str, config: dict[str, float], *, manual_only: bool = False):
        with self.database.write() as db:
            row = project_row(db, project_id)
            require_idle(row)
            view = plan_view(db, row)
            if view.status != "approved" or view.plan is None:
                raise ProjectError(409, "plan_not_approved", "Approve the current plan before creating a session.")
            if any(issue.severity == Severity.BLOCKING for issue in view.issues):
                raise ProjectError(422, "plan_has_blocking_issues", "Resolve blocking issues before assembly.")
            plan = view.plan
            if manual_only:
                # Keep the approved plan intact. Optional actions give this session a manual confirmation path.
                steps = [step.model_copy(update={"expected_actions": [
                    action.model_copy(update={"optional": True}) for action in step.expected_actions
                ]}) for step in plan.steps]
                plan = plan.model_copy(update={"steps": steps})
            try:
                engine = self.sessions.create_in(db, plan, config, project_id)
            except ValueError as exc:
                raise ProjectError(422, "invalid_config", str(exc)) from exc
            except OverflowError as exc:
                raise ProjectError(429, "too_many_sessions", str(exc)) from exc
            db.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (timestamp(), project_id))
            return engine
