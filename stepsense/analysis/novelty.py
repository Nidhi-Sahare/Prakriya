"""StepSense motion novelty features, independent of the optional neural model runtime."""
from __future__ import annotations

from typing import Sequence

import numpy as np

from stepsense.analysis.similarity import repetition_scores
from stepsense.data.normalize import make_features, motion_energy


def pose_window_stats(features: np.ndarray, window: int) -> np.ndarray:
    """Causal per-frame descriptor: windowed mean/std of joint coordinates and mean speed."""
    coords = features[..., :2].reshape(len(features), -1).astype(np.float64)
    speed = motion_energy(features)[:, None].astype(np.float64)
    data = np.concatenate([coords, speed], axis=1)
    c1 = np.cumsum(np.vstack([np.zeros((1, data.shape[1])), data]), axis=0)
    c2 = np.cumsum(np.vstack([np.zeros((1, data.shape[1])), data ** 2]), axis=0)
    idx = np.arange(1, len(data) + 1)
    lo = np.maximum(idx - max(1, window), 0)
    n = (idx - lo)[:, None]
    mean = (c1[idx] - c1[lo]) / n
    var = np.maximum((c2[idx] - c2[lo]) / n - mean ** 2, 0.0)
    return np.concatenate([mean, np.sqrt(var)], axis=1).astype(np.float32)


class MotionNoveltyBaseline:
    name = "motion_novelty"

    def __init__(self, fps: float, window_s: float = 3.0, history_s: float = 90.0, min_gap_s: float = 4.0):
        self.fps = float(fps)
        self.window = max(1, int(round(window_s * fps)))
        self.history = max(1, int(round(history_s * fps)))
        self.min_gap = max(1, int(round(min_gap_s * fps)))
        self.mu: np.ndarray | None = None
        self.sigma: np.ndarray | None = None
        self.total_novelty: dict[int, float] = {}
        self.global_total = 1.0

    def descriptors(self, features: np.ndarray) -> np.ndarray:
        d = pose_window_stats(features, self.window)
        if self.mu is not None:
            d = (d - self.mu) / self.sigma
        n = np.linalg.norm(d, axis=1, keepdims=True)
        return (d / np.maximum(n, 1e-8)).astype(np.float32)

    def novelty(self, features: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        desc = self.descriptors(features)
        score, match = repetition_scores(desc, self.history, self.min_gap)
        nov = np.clip(1.0 - np.maximum(score, 0.0), 0.0, 1.0)
        nov[match < 0] = 1.0
        return nov.astype(np.float32), score, desc

    def fit(self, records: Sequence[dict]) -> "MotionNoveltyBaseline":
        feats = [make_features(r["coords"], r["mask"], self.fps) for r in records]
        stats = np.concatenate([pose_window_stats(f, self.window) for f in feats], axis=0)
        self.mu = stats.mean(axis=0)
        self.sigma = stats.std(axis=0) + 1e-6
        totals: dict[int, list[float]] = {}
        for r, f in zip(records, feats):
            totals.setdefault(int(r["task"]), []).append(float(self.novelty(f)[0].sum()))
        self.total_novelty = {k: float(np.median(v)) for k, v in totals.items()}
        self.global_total = float(np.median([x for v in totals.values() for x in v])) if totals else 1.0
        return self

    def predict(self, features: np.ndarray, task: int) -> dict:
        nov, score, desc = self.novelty(features)
        total = max(1e-6, self.total_novelty.get(int(task), self.global_total))
        progress = np.minimum(1.0, np.cumsum(nov) / total).astype(np.float32)
        return {"progress": progress, "repetition_score": score, "embedding": desc}

    def to_dict(self) -> dict:
        return {"fps": self.fps, "window": self.window, "history": self.history, "min_gap": self.min_gap,
                "mu": None if self.mu is None else self.mu.tolist(),
                "sigma": None if self.sigma is None else self.sigma.tolist(),
                "total_novelty": {str(k): v for k, v in self.total_novelty.items()}, "global_total": self.global_total}

    @classmethod
    def from_dict(cls, d: dict) -> "MotionNoveltyBaseline":
        m = cls(d["fps"])
        m.window, m.history, m.min_gap = int(d["window"]), int(d["history"]), int(d["min_gap"])
        m.mu = None if d["mu"] is None else np.asarray(d["mu"], np.float32)
        m.sigma = None if d["sigma"] is None else np.asarray(d["sigma"], np.float32)
        m.total_novelty = {int(k): float(v) for k, v in d["total_novelty"].items()}
        m.global_total = float(d["global_total"])
        return m
