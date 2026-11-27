"""Temporal self-similarity for repetition analysis (causal: only compares with the past)."""
from __future__ import annotations

import numpy as np


def window_descriptors(embedding: np.ndarray, window: int) -> np.ndarray:
    """Causal mean of per-frame embeddings over the last ``window`` frames, L2-normalized."""
    emb = np.asarray(embedding, dtype=np.float32)
    window = max(1, int(window))
    csum = np.cumsum(np.vstack([np.zeros((1, emb.shape[1]), np.float32), emb]), axis=0)
    idx = np.arange(1, len(emb) + 1)
    lo = np.maximum(idx - window, 0)
    mean = (csum[idx] - csum[lo]) / (idx - lo)[:, None]
    norm = np.linalg.norm(mean, axis=1, keepdims=True)
    return (mean / np.maximum(norm, 1e-8)).astype(np.float32)


def repetition_scores(desc: np.ndarray, history: int, min_gap: int, chunk: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """For each t, the best cosine similarity with a descriptor in [t - history, t - min_gap].

    Returns (score (T,), match_index (T,)); frames without any eligible past frame get score 0, index -1.
    """
    T = len(desc)
    score = np.zeros(T, dtype=np.float32)
    match = np.full(T, -1, dtype=np.int64)
    history, min_gap = max(1, int(history)), max(1, int(min_gap))
    for a in range(0, T, chunk):
        b = min(T, a + chunk)
        lo = max(0, a - history)
        hi = max(lo, b - min_gap)
        if hi <= lo:
            continue
        sims = desc[a:b] @ desc[lo:hi].T                       # (b-a, hi-lo)
        t = np.arange(a, b)[:, None]
        s = np.arange(lo, hi)[None, :]
        eligible = (s >= t - history) & (s <= t - min_gap)
        sims = np.where(eligible, sims, -np.inf)
        best = np.argmax(sims, axis=1)
        vals = sims[np.arange(b - a), best]
        ok = np.isfinite(vals)
        score[a:b][ok] = vals[ok]
        match[a:b][ok] = best[ok] + lo
    return score, match
