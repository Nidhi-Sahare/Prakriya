"""Shared SQLite connections and ordered schema migrations."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
from typing import Iterator


_LOCK_TIMEOUT = 10


def is_lock_error(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
    return code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


# Migration i upgrades PRAGMA user_version from i to i + 1.
_MIGRATIONS = (
    ("""CREATE TABLE sessions (
        session_id TEXT PRIMARY KEY NOT NULL,
        snapshot_version INTEGER NOT NULL,
        snapshot TEXT NOT NULL CHECK (json_valid(snapshot))
    )""",),
    (
        """CREATE TABLE projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, product TEXT NOT NULL, description TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            settings TEXT NOT NULL CHECK(json_valid(settings)),
            plan_status TEXT NOT NULL DEFAULT 'unprocessed'
                CHECK(plan_status IN ('unprocessed','draft','reviewed','approved')),
            plan TEXT CHECK(plan IS NULL OR json_valid(plan)),
            analysis TEXT CHECK(analysis IS NULL OR json_valid(analysis)),
            revision INTEGER NOT NULL DEFAULT 0,
            processing_token TEXT, processing_until REAL
        )""",
        """CREATE TABLE manual_files (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            filename TEXT NOT NULL, media_type TEXT NOT NULL, size INTEGER NOT NULL,
            position INTEGER NOT NULL, created_at TEXT NOT NULL, blob TEXT NOT NULL UNIQUE,
            cache_key TEXT, content TEXT CHECK(content IS NULL OR json_valid(content)),
            UNIQUE(project_id, position)
        )""",
        """CREATE TABLE manual_assets (
            id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES manual_files(id) ON DELETE CASCADE,
            blob TEXT NOT NULL UNIQUE
        )""",
        "ALTER TABLE sessions ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE CASCADE",
        "ALTER TABLE sessions ADD COLUMN created_at TEXT",
        "ALTER TABLE sessions ADD COLUMN updated_at TEXT",
        "CREATE TABLE file_storage (id TEXT NOT NULL)",
        "INSERT INTO file_storage VALUES (lower(hex(randomblob(16))))",
        "CREATE INDEX sessions_project ON sessions(project_id, updated_at DESC)",
    ),
)


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def json_text(value) -> str:
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=_LOCK_TIMEOUT, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous = FULL")
            db.execute("PRAGMA foreign_keys = ON")
            db.row_factory = sqlite3.Row
            yield db

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as db:
            db.execute("BEGIN")
            with db:
                yield db

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                yield db

    @staticmethod
    def _enable_wal(db: sqlite3.Connection) -> None:
        # Changing the journal mode can return SQLITE_BUSY without invoking SQLite's busy handler.
        deadline = monotonic() + _LOCK_TIMEOUT
        while True:
            try:
                mode = db.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            except sqlite3.OperationalError as exc:
                if not is_lock_error(exc) or monotonic() >= deadline:
                    raise
                sleep(0.025)
            else:
                if mode != "wal":
                    raise RuntimeError(f"Session database could not enable WAL mode (current mode: {mode})")
                return

    def _initialize(self) -> None:
        with self.connect() as db:
            self._enable_wal(db)
        with self.write() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(_MIGRATIONS):
                raise RuntimeError(f"Unsupported session database schema version {version}")
            for migration in _MIGRATIONS[version:]:
                for statement in migration:
                    db.execute(statement)
                version += 1
                db.execute(f"PRAGMA user_version = {version}")
