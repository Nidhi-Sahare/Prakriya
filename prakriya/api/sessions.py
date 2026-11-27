"""SQLite-backed session storage with one transaction per mutation."""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from prakriya.assembly.config import EngineConfig
from prakriya.assembly.engine import AssemblyEngine, PlanError
from prakriya.assembly.snapshot import SNAPSHOT_VERSION, encode, restore
from prakriya.database import Database, timestamp
from prakriya.projects.errors import ProjectError
from prakriya.schemas import AssemblyPlan


class SessionNotFound(KeyError):
    pass


class SessionStore:
    def __init__(self, path: Path | str | Database, default_config: EngineConfig | None = None,
                 max_sessions: int = 200):
        self.database = path if isinstance(path, Database) else Database(path)
        self.path = self.database.path
        self.default_config = default_config or EngineConfig()
        self.max_sessions = max_sessions

    def validate_sessions(self) -> None:
        """Check that all persisted sessions can be restored before serving requests."""
        with self.database.connect() as db:
            for sid, version, payload in db.execute("SELECT session_id, snapshot_version, snapshot FROM sessions"):
                restore(sid, version, payload)

    def create(self, plan: AssemblyPlan, overrides: dict | None = None) -> AssemblyEngine:
        with self.database.write() as db:
            if db.execute("SELECT 1 FROM projects WHERE id = ?", (plan.plan_id,)).fetchone():
                raise ProjectError(409, "project_plan_requires_project_session",
                                   "Create a session from this plan through its project.")
            return self.create_in(db, plan, overrides)

    def create_in(self, db: sqlite3.Connection, plan: AssemblyPlan, overrides: dict | None = None,
                  project_id: str | None = None) -> AssemblyEngine:
        cfg = EngineConfig.from_dict(overrides, base=self.default_config)
        sid = uuid.uuid4().hex[:12]
        engine = AssemblyEngine(plan, cfg, session_id=sid)
        try:
            payload = encode(engine)
        except (TypeError, ValueError) as exc:
            raise PlanError("The plan must contain only JSON data with finite numbers.") from exc
        if db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] >= self.max_sessions:
            raise OverflowError(f"too many sessions (limit {self.max_sessions}); delete one first")
        now = timestamp()
        db.execute("""INSERT INTO sessions (session_id, snapshot_version, snapshot, project_id, created_at, updated_at)
                      VALUES (?, ?, ?, ?, ?, ?)""", (sid, SNAPSHOT_VERSION, payload, project_id, now, now))
        return engine

    @staticmethod
    def load_in(db: sqlite3.Connection, sid: str) -> AssemblyEngine:
        row = db.execute("SELECT snapshot_version, snapshot FROM sessions WHERE session_id = ?", (sid,)).fetchone()
        if row is None:
            raise SessionNotFound(sid)
        return restore(sid, *row)

    def get(self, sid: str) -> AssemblyEngine:
        with self.database.connect() as db:
            return self.load_in(db, sid)

    @contextmanager
    def edit(self, sid: str) -> Iterator[AssemblyEngine]:
        with self.database.write() as db:
            engine = self.load_in(db, sid)
            yield engine
            now = timestamp()
            db.execute("UPDATE sessions SET snapshot_version = ?, snapshot = ?, updated_at = ? WHERE session_id = ?",
                       (SNAPSHOT_VERSION, encode(engine), now, sid))
            db.execute("UPDATE projects SET updated_at = ? WHERE id = (SELECT project_id FROM sessions WHERE session_id = ?)",
                       (now, sid))

    def delete(self, sid: str) -> None:
        with self.database.write() as db:
            db.execute("UPDATE projects SET updated_at = ? WHERE id = (SELECT project_id FROM sessions WHERE session_id = ?)",
                       (timestamp(), sid))
            if db.execute("DELETE FROM sessions WHERE session_id = ?", (sid,)).rowcount == 0:
                raise SessionNotFound(sid)

    def ids(self) -> list[str]:
        with self.database.connect() as db:
            return [sid for (sid,) in db.execute("SELECT session_id FROM sessions ORDER BY rowid")]
