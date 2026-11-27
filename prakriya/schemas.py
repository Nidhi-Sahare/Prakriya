"""Product data schemas (Pydantic v2): the assembly plan extracted from a manual, and runtime assembly state.

Design rules
* Structure is validated strictly (unique ids, prerequisites exist, no cycles). Content problems the LLM may
  produce (unknown part references, no source page) are *reported* by ``prakriya.manual.validator`` instead of
  rejected, so a user can review and fix them.
* Anything inferred rather than read from the manual carries an ``Uncertainty`` entry. Nothing is invented silently.
* Expected actions use the model's own verbs (``prakriya.vocab``) so they can be compared with observations.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from prakriya.vocab import MODEL_VERBS

SCHEMA_VERSION = "1"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Severity(str, Enum):
    NOTE = "note"
    WARNING = "warning"
    BLOCKING = "blocking"      # the step cannot be tracked until the user resolves it


class Uncertainty(Strict):
    field: str = Field(description="which field is uncertain, e.g. 'parts' or 'expected_actions'")
    reason: str
    severity: Severity = Severity.NOTE


class SourcePage(Strict):
    file_id: str = Field(min_length=1)
    page: int = Field(ge=1)
    diagram_id: Optional[str] = None


class Part(Strict):
    id: str = Field(min_length=1, description="identifier as printed in the manual, e.g. 'A' or '101350'")
    name: str = ""
    description: str = ""
    quantity: Optional[int] = Field(default=None, ge=1)
    source_pages: list[int] = Field(default_factory=list)
    source_refs: list[SourcePage] = Field(default_factory=list)
    uncertainty: list[Uncertainty] = Field(default_factory=list)


class Hardware(Strict):
    id: str = Field(min_length=1)
    name: str = ""
    quantity: Optional[int] = Field(default=None, ge=1)
    source_pages: list[int] = Field(default_factory=list)
    source_refs: list[SourcePage] = Field(default_factory=list)
    uncertainty: list[Uncertainty] = Field(default_factory=list)


class Tool(Strict):
    name: str = Field(min_length=1)
    required: bool = True
    source_pages: list[int] = Field(default_factory=list)
    source_refs: list[SourcePage] = Field(default_factory=list)


class ExpectedAction(Strict):
    verb: str
    optional: bool = False
    min_occurrences: int = Field(default=1, ge=1)
    alternatives: list[str] = Field(default_factory=list, description="other verbs that may stand in for this one")

    @field_validator("verb")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in MODEL_VERBS or v in ("none", "other"):
            raise ValueError(f"'{v}' is not an action verb the perception model reports")
        return v

    @field_validator("alternatives")
    @classmethod
    def _alts_known(cls, v: list[str]) -> list[str]:
        for a in v:
            if a not in MODEL_VERBS or a in ("none", "other"):
                raise ValueError(f"'{a}' is not an action verb the perception model reports")
        return v


class Step(Strict):
    step_id: int = Field(ge=1)
    instruction: str = Field(min_length=1)
    parts: list[str] = Field(default_factory=list)
    hardware: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    expected_actions: list[ExpectedAction] = Field(default_factory=list)
    prerequisites: list[int] = Field(default_factory=list)
    repeat_count: int = Field(default=1, ge=1, description="e.g. 4 for 'attach the four legs'")
    actions_ordered: bool = Field(default=True, description="expected actions must happen in listed order; "
                                                           "false = any order within the step")
    order_group: Optional[str] = Field(default=None, description="steps sharing a group may be done in any order")
    diagram_reference: Optional[str] = None
    orientation: str = ""
    source_pages: list[int] = Field(default_factory=list)
    source_refs: list[SourcePage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    uncertainty: list[Uncertainty] = Field(default_factory=list)
    user_verified: bool = False

    @property
    def trackable(self) -> bool:
        """A step can be matched to camera observations only if it states expected actions and is not blocked."""
        return bool(self.expected_actions) and not any(u.severity == Severity.BLOCKING for u in self.uncertainty)


class ReviewStatus(str, Enum):
    DRAFT = "draft"            # straight from extraction
    IN_REVIEW = "in_review"
    APPROVED = "approved"      # the user accepted it for assembly


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AssemblyPlan(Strict):
    schema_version: str = SCHEMA_VERSION
    plan_id: str = Field(min_length=1)
    product: str = ""
    source_file: str = ""
    created_utc: str = Field(default_factory=_utcnow)
    review_status: ReviewStatus = ReviewStatus.DRAFT
    source_refs: list[SourcePage] = Field(default_factory=list)
    extractor: dict = Field(default_factory=dict, description="model names/versions used; for provenance")
    parts: list[Part] = Field(default_factory=list)
    hardware: list[Hardware] = Field(default_factory=list)
    tools: list[Tool] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    uncertainty: list[Uncertainty] = Field(default_factory=list)

    @model_validator(mode="after")
    def _structure(self) -> "AssemblyPlan":
        ids = [s.step_id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("step_id values must be unique")
        known = set(ids)
        for s in self.steps:
            for p in s.prerequisites:
                if p not in known:
                    raise ValueError(f"step {s.step_id} lists prerequisite {p}, which does not exist")
                if p == s.step_id:
                    raise ValueError(f"step {s.step_id} cannot be its own prerequisite")
        # cycle check (Kahn)
        indeg = {s.step_id: len(set(s.prerequisites)) for s in self.steps}
        children: dict[int, list[int]] = {i: [] for i in ids}
        for s in self.steps:
            for p in set(s.prerequisites):
                children[p].append(s.step_id)
        queue = [i for i, d in indeg.items() if d == 0]
        seen = 0
        while queue:
            n = queue.pop()
            seen += 1
            for c in children[n]:
                indeg[c] -= 1
                if indeg[c] == 0:
                    queue.append(c)
        if seen != len(ids):
            raise ValueError("step prerequisites contain a cycle")
        return self

    def step(self, step_id: int) -> Step:
        for s in self.steps:
            if s.step_id == step_id:
                return s
        raise KeyError(step_id)


# ---- runtime state (used by the assembly engine and the API) --------------------------------------------------

class SessionStatus(str, Enum):
    IDLE = "idle"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"       # every step confirmed or skipped by the user; NOT a physical verification


class StepStatus(str, Enum):
    PENDING = "pending"
    ACTIVE = "active"
    APPEARS_COMPLETE = "appears_complete"        # observed actions match the step; physically unverified
    NEEDS_CONFIRMATION = "needs_confirmation"    # the engine cannot judge this step; the user must say when done
    COMPLETED = "completed"                      # the user confirmed
    SKIPPED = "skipped"                          # the user skipped it after a warning


class Observation(Strict):
    """One perception output at one time: the most likely verb, its probability and (optionally) the runner-up."""
    t: float = Field(ge=0, allow_inf_nan=False, description="seconds on the session clock; must not decrease between observations")
    verb: str
    confidence: float = Field(ge=0, le=1)
    tracking_quality: float = Field(default=1.0, ge=0, le=1)
    runner_up_verb: Optional[str] = None
    runner_up_confidence: Optional[float] = Field(default=None, ge=0, le=1)

    @field_validator("verb", "runner_up_verb")
    @classmethod
    def _known(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in MODEL_VERBS:
            raise ValueError(f"unknown verb '{v}'")
        return v

    @model_validator(mode="after")
    def _runner_up(self) -> "Observation":
        if (self.runner_up_verb is None) != (self.runner_up_confidence is None):
            raise ValueError("runner_up_verb and runner_up_confidence must be given together")
        if self.runner_up_confidence is not None and self.runner_up_confidence > self.confidence + 1e-9:
            raise ValueError("runner_up_confidence cannot exceed the top confidence")
        return self


class PlanIssue(Strict):
    severity: Severity
    step_id: Optional[int] = None
    code: str
    message: str
