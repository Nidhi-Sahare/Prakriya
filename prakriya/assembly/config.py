"""Engine thresholds. One frozen dataclass; nothing in the engine hardcodes a threshold."""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from math import isfinite

_INT_FIELDS = {"min_run_observations", "correction_min_run_observations", "undo_depth", "max_logged_observations",
               "max_batch"}


@dataclass(frozen=True)
class EngineConfig:
    min_confidence: float = 0.5
    min_tracking_quality: float = 0.5
    ambiguity_margin: float = 0.15
    min_run_observations: int = 3
    correction_min_run_observations: int = 8
    max_gap_s: float = 1.0
    guidance_cooldown_s: float = 8.0
    unclear_notice_s: float = 4.0
    low_tracking_notice_s: float = 3.0
    stuck_after_s: float = 45.0
    confirm_reprompt_s: float = 20.0
    undo_depth: int = 50
    max_logged_observations: int = 5000
    max_batch: int = 1000

    def __post_init__(self) -> None:
        for setting in fields(self):
            if not isfinite(getattr(self, setting.name)):
                raise ValueError(f"{setting.name} must be finite")
        for name in ("min_confidence", "min_tracking_quality"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise ValueError(f"{name} must be within [0, 1]")
        if not 0.0 <= self.ambiguity_margin <= 1.0:
            raise ValueError("ambiguity_margin must be within [0, 1]")
        if self.min_run_observations < 1:
            raise ValueError("min_run_observations must be at least 1")
        if self.correction_min_run_observations < self.min_run_observations:
            raise ValueError("correction_min_run_observations must be >= min_run_observations")
        for name in ("max_gap_s", "guidance_cooldown_s", "unclear_notice_s", "low_tracking_notice_s",
                     "stuck_after_s", "confirm_reprompt_s"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")
        for name in ("undo_depth", "max_logged_observations", "max_batch"):
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be at least 1")

    @classmethod
    def from_dict(cls, data: dict | None, base: "EngineConfig | None" = None) -> "EngineConfig":
        """Apply overrides on top of ``base`` (or the defaults). Unknown keys are rejected."""
        data = dict(data or {})
        names = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - names)
        if unknown:
            raise ValueError(f"unknown engine setting(s): {', '.join(unknown)}")
        coerced = {}
        for k, v in data.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"engine setting '{k}' must be a number")
            if not isfinite(v):
                raise ValueError(f"engine setting '{k}' must be finite")
            coerced[k] = int(v) if k in _INT_FIELDS else float(v)
        return replace(base or cls(), **coerced)

    def to_dict(self) -> dict:
        return asdict(self)
