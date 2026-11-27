"""Skeleton cleaning and normalization.

Input: raw poses (T, 9, 3) holding pixel x, pixel y and a confidence in [0, 1]; NaN marks frames
without a detected person. Output: body-centred, body-scaled coordinates plus a joint mask.

* A joint is observed when confidence >= threshold and its coordinates are finite and non-zero.
* Gaps up to ``max_gap`` frames are linearly interpolated per joint (mask = 1, observed = 0).
* Centre c_t: shoulder midpoint, else hip midpoint, else nearest frame with a centre.
* Scale s: median shoulder width over the sequence (robust to per-frame crouching/leaning);
  falls back to median hip width, then to median shoulder-to-hip distance.
* Normalized joints p~ = (p - c_t) / s; invalid joints are zero with mask 0.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from stepsense.skeleton import L_HIP, L_SHOULDER, NUM_JOINTS, R_HIP, R_SHOULDER


class NormalizationError(ValueError):
    """The sequence contains too little body evidence to normalize."""


@dataclass
class NormalizedPose:
    coords: np.ndarray      # (T, J, 2) float32, zero where mask == 0
    mask: np.ndarray        # (T, J) float32, 1 = observed or interpolated
    observed: np.ndarray    # (T, J) bool, directly observed
    quality: np.ndarray     # (T,) float32, fraction of (non-dropped) joints directly observed
    center: np.ndarray      # (T, 2) pixel centre
    scale: float            # pixels per body unit
    scale_source: str


def observed_mask(raw: np.ndarray, conf_threshold: float) -> np.ndarray:
    xy = raw[..., :2]
    conf = raw[..., 2]
    finite = np.all(np.isfinite(xy), axis=-1) & np.isfinite(conf)
    nonzero = np.any(np.nan_to_num(xy) != 0, axis=-1)
    return finite & nonzero & (np.nan_to_num(conf, nan=0.0) >= conf_threshold)


def interpolate_gaps(xy: np.ndarray, valid: np.ndarray, max_gap: int) -> tuple[np.ndarray, np.ndarray]:
    """Linearly fill interior gaps of length <= max_gap for each joint. Returns (xy, filled_mask)."""
    xy = xy.copy()
    filled = valid.copy()
    T, J = valid.shape
    for j in range(J):
        idx = np.nonzero(valid[:, j])[0]
        if len(idx) < 2:
            continue
        gaps = np.nonzero(np.diff(idx) > 1)[0]
        for g in gaps:
            a, b = idx[g], idx[g + 1]
            if b - a - 1 > max_gap:
                continue
            w = (np.arange(a + 1, b) - a) / float(b - a)
            xy[a + 1:b, j] = (1 - w)[:, None] * xy[a, j] + w[:, None] * xy[b, j]
            filled[a + 1:b, j] = True
    return xy, filled


def _pair_mid(xy: np.ndarray, ok: np.ndarray, a: int, b: int) -> tuple[np.ndarray, np.ndarray]:
    both = ok[:, a] & ok[:, b]
    mid = np.where(both[:, None], 0.5 * (xy[:, a] + xy[:, b]), np.nan)
    return mid, both


def normalize_pose(raw: np.ndarray, conf_threshold: float, max_gap: int,
                   drop_joints: tuple[int, ...] = ()) -> NormalizedPose:
    raw = np.asarray(raw, dtype=np.float32)
    if raw.ndim != 3 or raw.shape[1] != NUM_JOINTS or raw.shape[2] != 3:
        raise NormalizationError(f"expected raw poses of shape (T, {NUM_JOINTS}, 3), got {raw.shape}")
    T = raw.shape[0]
    if T == 0:
        raise NormalizationError("empty pose sequence")
    obs = observed_mask(raw, conf_threshold)
    for j in drop_joints:
        obs[:, j] = False
    xy = np.where(obs[..., None], np.nan_to_num(raw[..., :2]), 0.0).astype(np.float64)
    xy, filled = interpolate_gaps(xy, obs, max_gap)

    sh_mid, sh_ok = _pair_mid(xy, filled, L_SHOULDER, R_SHOULDER)
    hip_mid, hip_ok = _pair_mid(xy, filled, L_HIP, R_HIP)
    center = np.where(sh_ok[:, None], sh_mid, hip_mid)
    has_c = np.all(np.isfinite(center), axis=1)
    if not has_c.any():
        raise NormalizationError("no frame has both shoulders or both hips visible; cannot centre the skeleton")
    idx = np.nonzero(has_c)[0]
    nearest = idx[np.clip(np.searchsorted(idx, np.arange(T)), 0, len(idx) - 1)]
    prev = idx[np.clip(np.searchsorted(idx, np.arange(T)) - 1, 0, len(idx) - 1)]
    pick = np.where(np.abs(prev - np.arange(T)) <= np.abs(nearest - np.arange(T)), prev, nearest)
    center = np.where(has_c[:, None], center, center[pick])

    sw = np.linalg.norm(xy[:, L_SHOULDER] - xy[:, R_SHOULDER], axis=1)[sh_ok]
    hw = np.linalg.norm(xy[:, L_HIP] - xy[:, R_HIP], axis=1)[hip_ok]
    both = sh_ok & hip_ok
    torso = np.linalg.norm(sh_mid[both] - hip_mid[both], axis=1) if both.any() else np.array([])
    scale, source = None, ""
    for values, name in ((sw, "shoulder_width"), (hw, "hip_width"), (torso, "torso_length")):
        values = values[values > 1e-6]
        if len(values) >= 3:
            scale, source = float(np.median(values)), name
            break
    if scale is None:
        raise NormalizationError("not enough frames with paired joints to estimate body scale")

    coords = (xy - center[:, None, :]) / scale
    coords = np.where(filled[..., None], coords, 0.0).astype(np.float32)
    keep = [j for j in range(NUM_JOINTS) if j not in set(drop_joints)]
    quality = obs[:, keep].mean(axis=1).astype(np.float32) if keep else np.zeros(T, np.float32)
    return NormalizedPose(coords, filled.astype(np.float32), obs, quality,
                          center.astype(np.float32), scale, source)


def velocities(coords: np.ndarray, mask: np.ndarray, fps: float) -> np.ndarray:
    """Per-second joint velocities; zero where either neighbouring frame is invalid."""
    vel = np.zeros_like(coords)
    if len(coords) > 1:
        both = (mask[1:] > 0) & (mask[:-1] > 0)
        vel[1:] = np.where(both[..., None], (coords[1:] - coords[:-1]) * fps, 0.0)
    return vel.astype(np.float32)


def make_features(coords: np.ndarray, mask: np.ndarray, fps: float) -> np.ndarray:
    """(T, J, 5) features: x, y, vx, vy, mask."""
    vel = velocities(coords, mask, fps)
    return np.concatenate([coords, vel, mask[..., None]], axis=-1).astype(np.float32)


def motion_energy(features: np.ndarray) -> np.ndarray:
    """(T,) mean joint speed (body units per second) over valid joints."""
    speed = np.linalg.norm(features[..., 2:4], axis=-1)
    valid = features[..., 4] > 0
    count = np.maximum(valid.sum(axis=1), 1)
    return (np.where(valid, speed, 0.0).sum(axis=1) / count).astype(np.float32)
