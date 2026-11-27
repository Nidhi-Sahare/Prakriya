"""Assembly session state. ``SessionCore`` holds everything an undo must restore; the logs live beside it."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from prakriya.assembly.guidance import Guidance
from prakriya.assembly.matcher import RunTracker, is_trackable, required
from prakriya.schemas import AssemblyPlan, SessionStatus, Step, StepStatus


@dataclass
class StepRecord:
    state: StepStatus = StepStatus.PENDING
    counts: list[int] = field(default_factory=list)      # credited occurrences per expected action
    finished_via: Optional[str] = None                   # "confirm" | "next" | "skip"


@dataclass
class SessionCore:
    status: SessionStatus = SessionStatus.IDLE
    current_step_id: Optional[int] = None
    steps: dict[int, StepRecord] = field(default_factory=dict)
    trail: list[int] = field(default_factory=list)       # finished steps (completed or skipped), oldest first
    run: RunTracker = field(default_factory=RunTracker)
    last_t: Optional[float] = None
    last_activity_t: Optional[float] = None              # last credited occurrence (or first observation on the step)
    waiting_since_t: Optional[float] = None              # when the engine began waiting for the user's confirmation
    unclear_since_t: Optional[float] = None
    low_tracking_since_t: Optional[float] = None
    last_emitted: dict[str, float] = field(default_factory=dict)
    misfit: Optional[dict] = None                        # a mismatching run waiting to be sustained
    guidance: Optional[Guidance] = None


def initial_core(plan: AssemblyPlan) -> SessionCore:
    return SessionCore(steps={s.step_id: StepRecord(counts=[0] * len(s.expected_actions)) for s in plan.steps})


def step_summary(step: Step, rec: StepRecord) -> dict:
    return {
        "step_id": step.step_id, "instruction": step.instruction, "state": rec.state.value,
        "finished_via": rec.finished_via, "tracking": "camera" if is_trackable(step) else "manual",
        "source_pages": list(step.source_pages),
        "expected_actions": [
            {"verb": ea.verb, "alternatives": list(ea.alternatives), "optional": ea.optional,
             "required": required(step, i), "observed": rec.counts[i] if i < len(rec.counts) else 0}
            for i, ea in enumerate(step.expected_actions)],
    }
