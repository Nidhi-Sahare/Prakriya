"""Rule-based event detection on top of model outputs (not learned; thresholds tuned on validation).

Per-frame state, using a trailing window of W seconds:
  idle              mean motion energy E_W < motion_threshold
  progressing       progress gain over the window  > progress_eps
  active_no_advance otherwise (moving, but estimated procedural progress is flat)

Events:
  possible_stall    active_no_advance lasting >= min_stall_s  ("possible stalled procedural progress")
  repetition        windowed motion embedding matches an earlier window (cosine >= threshold) while active
  recovery          progressing resumes within recovery_window_s after a possible stall (stored on the stall)
  idle              little movement for >= min_stall_s (pauses are normal and not treated as a problem)
  low_quality       pose tracking unreliable
  high_uncertainty  ensemble members disagree about progress

Wording rule: explanations describe observable movement and the model's proxy estimate only.
They never describe emotions, cognition, injury, or task success/failure.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from stepsense.analysis.similarity import repetition_scores, window_descriptors
from stepsense.utils import format_time

STATE_NAMES = ["idle", "progressing", "active_no_advance", "active"]   # "active" = progress unavailable
IDLE, PROGRESSING, ACTIVE_NO_ADVANCE, ACTIVE = range(4)
BANNED_TERMS = ("frustrat", "confus", "fail", "injur", "angry", "anger", "stress", "struggl", "mistake",
                "incompeten", "upset", "anxious", "anxiety", "lazy", "careless")


def assert_safe_text(text: str) -> str:
    low = text.lower()
    for term in BANNED_TERMS:
        if term in low:
            raise ValueError(f"explanation contains disallowed term '{term}': {text}")
    return text


@dataclass
class AnalysisParams:
    fps: float
    window_s: float = 6.0
    progress_eps: float = 0.01
    motion_threshold: float = 0.15
    similarity_threshold: float = 0.92
    repeat_window_s: float = 3.0
    history_s: float = 90.0
    min_gap_s: float = 4.0
    min_stall_s: float = 6.0
    min_repeat_s: float = 3.0
    recovery_window_s: float = 15.0
    low_quality_threshold: float = 0.5
    high_uncertainty: float = 0.1

    @classmethod
    def from_config(cls, cfg, fps: float, calibration: dict | None = None) -> "AnalysisParams":
        a = cfg.analysis
        params = cls(fps=float(fps), window_s=a.window_s, progress_eps=a.progress_eps,
                     motion_threshold=a.motion_threshold, similarity_threshold=a.similarity_threshold,
                     repeat_window_s=a.repeat_window_s, history_s=a.history_s, min_gap_s=a.min_gap_s,
                     min_stall_s=a.min_stall_s, min_repeat_s=a.min_repeat_s, recovery_window_s=a.recovery_window_s,
                     low_quality_threshold=a.low_quality_threshold, high_uncertainty=a.high_uncertainty)
        for key, value in (calibration or {}).items():
            if hasattr(params, key) and key != "fps" and value is not None and not isinstance(value, dict):
                setattr(params, key, float(value))
        return params

    def frames(self, seconds: float) -> int:
        return max(1, int(round(seconds * self.fps)))

    def to_dict(self) -> dict:
        return asdict(self)


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Maximal runs of True as (start, end_exclusive)."""
    m = np.asarray(mask, dtype=bool)
    if not m.any():
        return []
    d = np.diff(np.concatenate([[0], m.astype(np.int8), [0]]))
    return list(zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist()))


def trailing_mean(x: np.ndarray, window: int) -> np.ndarray:
    c = np.cumsum(np.concatenate([[0.0], np.asarray(x, np.float64)]))
    idx = np.arange(1, len(x) + 1)
    lo = np.maximum(idx - window, 0)
    return ((c[idx] - c[lo]) / (idx - lo)).astype(np.float32)


def trailing_gain(progress: np.ndarray, window: int) -> np.ndarray:
    idx = np.arange(len(progress))
    return (progress - progress[np.maximum(idx - window, 0)]).astype(np.float32)


def compute_states(progress: np.ndarray | None, motion: np.ndarray, params: AnalysisParams) -> tuple[np.ndarray, dict]:
    W = params.frames(params.window_s)
    E = trailing_mean(motion, W)
    if progress is None:
        state = np.where(E < params.motion_threshold, IDLE, ACTIVE)
        return state.astype(np.int8), {"motion_window": E, "progress_gain": None}
    gain = trailing_gain(progress, W)
    state = np.where(E < params.motion_threshold, IDLE,
                     np.where(gain > params.progress_eps, PROGRESSING, ACTIVE_NO_ADVANCE))
    return state.astype(np.int8), {"motion_window": E, "progress_gain": gain}


def _pct_rank(values: np.ndarray, x: float) -> float:
    return float(np.mean(values <= x)) if len(values) else 0.0


def _event(kind: str, a: int, b: int, fps: float, details: dict, explanation: str, confidence: str) -> dict:
    return {"kind": kind, "start_idx": int(a), "end_idx": int(b), "start_s": a / fps, "end_s": b / fps,
            "details": details, "explanation": assert_safe_text(explanation), "confidence": confidence}


def analyze(progress: np.ndarray | None, progress_std: np.ndarray | None, embedding: np.ndarray,
            motion: np.ndarray, quality: np.ndarray, params: AnalysisParams) -> dict:
    T = len(motion)
    fps = params.fps
    W = params.frames(params.window_s)
    state, aux = compute_states(progress, motion, params)
    E = aux["motion_window"]
    desc = window_descriptors(embedding, params.frames(params.repeat_window_s))
    rep_score, rep_match = repetition_scores(desc, params.frames(params.history_s), params.frames(params.min_gap_s))
    repeating = (rep_score >= params.similarity_threshold) & (E >= params.motion_threshold) & (rep_match >= 0)
    events: list[dict] = []

    def conf_of(a: int, b: int) -> str:
        low_q = float(np.mean(quality[a:b])) < params.low_quality_threshold
        low_u = progress_std is not None and float(np.mean(progress_std[a:b])) > params.high_uncertainty
        return "low" if (low_q or low_u) else "normal"

    def match_span(a: int, b: int) -> tuple[int, int, float] | None:
        sel = np.arange(a, b)[repeating[a:b]]
        if len(sel) == 0:
            return None
        m = rep_match[sel]
        return int(m.min()), int(m.max()) + 1, float(rep_score[sel].mean())

    if progress is not None:
        for a, b in runs(state == ACTIVE_NO_ADVANCE):
            if (b - a) < params.frames(params.min_stall_s):
                continue
            start = max(0, a - W // 2)
            gain = float(progress[b - 1] - progress[start])
            motion_pct = _pct_rank(E, float(np.mean(E[a:b])))
            rep_frac = float(np.mean(repeating[a:b]))
            rec_end = min(T, b + params.frames(params.recovery_window_s))
            rec_idx = np.nonzero(state[b:rec_end] == PROGRESSING)[0]
            recovery = int(b + rec_idx[0]) if len(rec_idx) else None
            span = match_span(a, b)
            text = (f"From {format_time(start / fps)} to {format_time(b / fps)} the upper body kept moving "
                    f"(more activity than {motion_pct:.0%} of this video) while estimated procedural progress "
                    f"rose by only {gain * 100:.1f}%. This is flagged as possible stalled procedural progress; "
                    f"it does not tell whether the step itself was done correctly.")
            if span is not None and rep_frac > 0.2:
                text += (f" Much of this movement resembles the motion at {format_time(span[0] / fps)}–"
                         f"{format_time(span[1] / fps)} (similarity {span[2]:.2f}).")
            if recovery is not None:
                text += f" Estimated progress resumed at {format_time(recovery / fps)}."
            details = {"progress_gain": gain, "motion_percentile": motion_pct, "repetition_fraction": rep_frac,
                       "recovery_s": None if recovery is None else recovery / fps,
                       "matched_interval_s": None if span is None else [span[0] / fps, span[1] / fps]}
            events.append(_event("possible_stall", start, b, fps, details, text, conf_of(start, b)))
            if recovery is not None:
                events.append(_event("recovery", recovery, min(T, recovery + 1), fps,
                                     {"after_stall_end_s": b / fps},
                                     f"Estimated progress started rising again at {format_time(recovery / fps)} "
                                     f"after the flagged interval.", conf_of(recovery, min(T, recovery + 1))))

    for a, b in runs(repeating):
        if (b - a) < params.frames(params.min_repeat_s):
            continue
        span = match_span(a, b)
        start = max(0, a - params.frames(params.repeat_window_s) + 1)
        text = f"Repeated motion detected from {format_time(start / fps)} to {format_time(b / fps)}"
        if span is not None:
            text += (f": it closely matches the movement at {format_time(span[0] / fps)}–"
                     f"{format_time(span[1] / fps)} (similarity {span[2]:.2f}).")
        else:
            text += "."
        gain = None
        if progress is not None:
            gain = float(progress[b - 1] - progress[start])
            if gain > params.progress_eps:
                text += (f" Estimated progress increased by {gain * 100:.1f}% meanwhile, so this repetition "
                         f"looks like part of the procedure (for example, the same step on another part).")
            else:
                text += " Estimated progress did not increase during this repetition."
        details = {"similarity": None if span is None else span[2], "progress_gain": gain,
                   "matched_interval_s": None if span is None else [span[0] / fps, span[1] / fps]}
        events.append(_event("repetition", start, b, fps, details, text, conf_of(start, b)))

    for a, b in runs(state == IDLE):
        if (b - a) < params.frames(params.min_stall_s):
            continue
        if float(np.mean(quality[a:b])) < params.low_quality_threshold:
            continue  # no reliable body evidence: reported as low_quality instead of a pause
        start = max(0, a - W // 2)
        events.append(_event("idle", start, b, fps, {},
                             f"Little upper-body movement from {format_time(start / fps)} to {format_time(b / fps)}. "
                             f"Pauses are common in physical tasks and are not treated as a problem.",
                             conf_of(start, b)))

    for a, b in runs(quality < params.low_quality_threshold):
        if (b - a) < params.frames(2.0):
            continue
        q = float(np.mean(quality[a:b]))
        events.append(_event("low_quality", a, b, fps, {"mean_quality": q},
                             f"Pose tracking was unreliable from {format_time(a / fps)} to {format_time(b / fps)} "
                             f"(about {q:.0%} of upper-body joints detected). Estimates here are less trustworthy.",
                             "low"))

    if progress_std is not None:
        for a, b in runs(progress_std > params.high_uncertainty):
            if (b - a) < params.frames(2.0):
                continue
            s = float(np.mean(progress_std[a:b]))
            events.append(_event("high_uncertainty", a, b, fps, {"mean_std": s},
                                 f"The model ensemble disagrees about progress from {format_time(a / fps)} to "
                                 f"{format_time(b / fps)} (spread ±{s * 100:.0f}%). Treat the estimate here with caution.",
                                 "low"))

    events.sort(key=lambda e: (e["start_s"], e["kind"]))
    counts = {k: int(sum(e["kind"] == k for e in events)) for k in
              ("possible_stall", "repetition", "recovery", "idle", "low_quality", "high_uncertainty")}
    summary = {
        "state_fraction": {STATE_NAMES[s]: float(np.mean(state == s)) for s in range(4)},
        "event_counts": counts,
        "final_progress": None if progress is None else float(progress[-1]),
        "mean_quality": float(np.mean(quality)) if T else 0.0,
        "mean_progress_std": None if progress_std is None else float(np.mean(progress_std)),
    }
    return {"states": state, "state_names": STATE_NAMES, "motion_window": E, "repetition_score": rep_score,
            "repetition_match": rep_match, "repeating": repeating, "events": events, "summary": summary,
            "params": params.to_dict()}
