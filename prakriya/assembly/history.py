"""Append-only event log, bounded observation log, and the undo stack."""
from __future__ import annotations

import copy
from collections import deque
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from prakriya.assembly.session import SessionCore
from prakriya.schemas import Observation


class EventLog:
    """Everything that changed state or was decided, in order. Never rolled back by undo (it is the audit trail)."""

    def __init__(self, events: Iterable[dict] = ()) -> None:
        self._events = list(events)

    def add(self, kind: str, t: Optional[float] = None, step_id: Optional[int] = None, **detail: Any) -> dict:
        ev = {"seq": len(self._events) + 1, "kind": kind, "t": t, "step_id": step_id, "detail": detail}
        self._events.append(ev)
        return ev

    def __len__(self) -> int:
        return len(self._events)

    def since(self, seq: int) -> list[dict]:
        return [e for e in self._events if e["seq"] > seq]

    def all(self) -> list[dict]:
        return list(self._events)


@dataclass
class ObservationRecord:
    observation: Observation
    classification: Optional[str]
    decision: str
    step_id: Optional[int]

    def summary(self) -> dict:
        obs = self.observation
        return {"t": obs.t, "verb": obs.verb, "confidence": obs.confidence, "classification": self.classification,
                "decision": self.decision, "step_id": self.step_id}


class ObservationLog:
    """The most recent observations and their decisions, plus the full count since reset."""

    def __init__(self, limit: int, records: Iterable[ObservationRecord] = (), total: int = 0) -> None:
        self._rows = deque(records, maxlen=limit)
        self.total = total

    def add(self, obs: Observation, classification: Optional[str], decision: str, step_id: Optional[int]) -> None:
        self._rows.append(ObservationRecord(obs.model_copy(), classification, decision, step_id))
        self.total += 1

    def records(self) -> list[ObservationRecord]:
        return list(self._rows)

    def rows(self) -> list[dict]:
        return [row.summary() for row in self._rows]

    def clear(self) -> None:
        self._rows.clear()
        self.total = 0


@dataclass
class UndoEntry:
    label: str                 # what the undone event was, e.g. "confirm" or "credit"
    state: SessionCore         # deep copy of the session core BEFORE the event
    consumed_run: Optional[tuple[str, float]] = None   # (verb, t) of a credited run, so it cannot re-credit


class UndoStack:
    def __init__(self, depth: int, entries: Iterable[UndoEntry] = ()) -> None:
        self._stack = deque(entries, maxlen=depth)

    def entries(self) -> list[UndoEntry]:
        return list(self._stack)

    def push(self, label: str, state: SessionCore, consumed_run: Optional[tuple[str, float]] = None) -> None:
        self._stack.append(UndoEntry(label, copy.deepcopy(state), consumed_run))

    def pop(self) -> UndoEntry:
        return self._stack.pop()

    def peek(self) -> Optional[UndoEntry]:
        return self._stack[-1] if self._stack else None

    def clear(self) -> None:
        self._stack.clear()

    def __len__(self) -> int:
        return len(self._stack)
