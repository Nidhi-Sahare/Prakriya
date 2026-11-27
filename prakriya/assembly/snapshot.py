"""Versioned JSON representation of a running engine, including undo snapshots."""
from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import TypeAdapter

from prakriya.assembly.config import EngineConfig
from prakriya.assembly.engine import AssemblyEngine
from prakriya.assembly.history import EventLog, ObservationLog, ObservationRecord, UndoEntry, UndoStack
from prakriya.assembly.session import SessionCore
from prakriya.schemas import AssemblyPlan

SNAPSHOT_VERSION = 1


@dataclass
class SessionSnapshot:
    plan: AssemblyPlan
    config: EngineConfig
    core: SessionCore
    events: list[dict]
    observations: list[ObservationRecord]
    observations_total: int
    undo: list[UndoEntry]
    resets: int


_SNAPSHOT = TypeAdapter(SessionSnapshot)


def encode(engine: AssemblyEngine) -> str:
    snapshot = SessionSnapshot(
        engine.plan, engine.cfg, engine.core, engine.events.all(), engine.observations.records(),
        engine.observations.total, engine.undo_stack.entries(), engine.resets,
    )
    return json.dumps(_SNAPSHOT.dump_python(snapshot, mode="python"), allow_nan=False, separators=(",", ":"))


def restore(session_id: str, version: int, payload: str) -> AssemblyEngine:
    if version != SNAPSHOT_VERSION:
        raise ValueError(f"unsupported session snapshot version {version} for session {session_id}")
    snapshot = _SNAPSHOT.validate_json(payload, strict=True)
    engine = AssemblyEngine(snapshot.plan, snapshot.config, session_id)
    engine.core = snapshot.core
    engine.events = EventLog(snapshot.events)
    engine.observations = ObservationLog(
        engine.cfg.max_logged_observations, snapshot.observations, snapshot.observations_total,
    )
    engine.undo_stack = UndoStack(engine.cfg.undo_depth, snapshot.undo)
    engine.resets = snapshot.resets
    return engine
