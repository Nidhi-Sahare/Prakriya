"""Deterministic simulated observation streams (for tests, demos and development).

Everything produced here is SIMULATED and labelled as such: it exercises the engine; it says nothing about how a
real perception model behaves. Real observations will come from the perception layer in a later unit.
"""
from __future__ import annotations

from typing import Optional

from prakriya.schemas import Observation


class Timeline:
    """Builds a stream of observations at a fixed rate. Methods chain: ``Timeline().add("attach", 1.0).idle(1)``."""

    def __init__(self, fps: float = 6.25, t0: float = 0.0):
        if fps <= 0:
            raise ValueError("fps must be positive")
        self.dt, self.t = 1.0 / fps, float(t0)
        self.observations: list[Observation] = []

    def add(self, verb: str, seconds: float, confidence: float = 0.9, tracking_quality: float = 1.0,
            runner_up: Optional[tuple[str, float]] = None) -> "Timeline":
        n = max(1, int(round(seconds / self.dt)))
        for _ in range(n):
            self.observations.append(Observation(
                t=round(self.t, 4), verb=verb, confidence=confidence, tracking_quality=tracking_quality,
                runner_up_verb=runner_up[0] if runner_up else None,
                runner_up_confidence=runner_up[1] if runner_up else None))
            self.t += self.dt
        return self

    def idle(self, seconds: float, confidence: float = 0.9) -> "Timeline":
        return self.add("none", seconds, confidence)

    def drain(self) -> list[Observation]:
        """Return the observations built so far and start a fresh batch (time keeps running)."""
        out, self.observations = self.observations, []
        return out
