"""End-to-end inference: video -> pose -> features -> PAPNet ensemble -> events -> JSON-serializable result.

A local inference bundle contains:
  model_card.json        name, task vocabulary, fps, provenance (incl. whether training data was synthetic)
  seed_*.pt              PAPNet checkpoints (one per seed; together an ensemble)
  calibration.json       validation-tuned event thresholds
  motion_novelty.json    fitted non-neural descriptor (used for motion-only mode)

Without a valid bundle only motion-only analysis is available (pose, movement, repetition, pauses);
progress estimation is then disabled rather than replaced by anything synthetic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from stepsense.analysis.events import AnalysisParams, analyze
from stepsense.analysis.novelty import MotionNoveltyBaseline
from stepsense.config import Config
from stepsense.data.normalize import NormalizationError, make_features, motion_energy, normalize_pose
from stepsense.inference.pose_extractor import MediaPipePoseExtractor, PoseExtractionError, probe_video
from stepsense.utils import load_json


class AnalysisError(RuntimeError):
    """User-facing analysis failure with a clear message."""


@dataclass
class ModelBundle:
    path: Path
    card: dict
    models: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    calibration: dict = field(default_factory=dict)
    novelty: MotionNoveltyBaseline | None = None

    @property
    def task_vocab(self) -> list[str]:
        return list(self.meta["task_vocab"])

    @property
    def fps(self) -> float:
        return float(self.meta["fps"])


def load_bundle(path: str | Path) -> ModelBundle:
    from stepsense.analysis.progress import CheckpointError, load_checkpoint

    path = Path(path)
    card_path = path / "model_card.json"
    if not card_path.exists():
        raise CheckpointError(f"{path} has no model_card.json")
    card = load_json(card_path)
    if not isinstance(card, dict):
        raise CheckpointError(f"{card_path} must contain a JSON object")
    ckpts = sorted(path.glob("seed_*.pt"))
    if not ckpts:
        raise CheckpointError(f"{path} contains no seed_*.pt checkpoints")
    if "ensemble_size" in card and card["ensemble_size"] != len(ckpts):
        raise CheckpointError(f"{path} has {len(ckpts)} checkpoints, expected {card['ensemble_size']}")
    models, meta = [], None
    for c in ckpts:
        model, ckpt = load_checkpoint(c)
        if meta is None:
            meta = ckpt["meta"]
        elif any(ckpt["meta"][key] != meta[key] for key in ("task_vocab", "fps", "verbs", "max_interp_gap_s", "synthetic_data")):
            raise CheckpointError(f"{c} is incompatible with the other ensemble members")
        models.append(model)
    calib = load_json(path / "calibration.json") if (path / "calibration.json").exists() else {}
    novelty = MotionNoveltyBaseline.from_dict(load_json(path / "motion_novelty.json")) \
        if (path / "motion_novelty.json").exists() else None
    return ModelBundle(path, card, models, meta, calib, novelty)


def _to_list(x):
    return None if x is None else np.asarray(x).tolist()


class StepSenseAnalyzer:
    def __init__(self, cfg: Config, bundle: ModelBundle | None):
        self.cfg = cfg
        self.bundle = bundle

    @property
    def fps(self) -> float:
        return self.bundle.fps if self.bundle else float(self.cfg.inference.target_fps)

    def analyze_poses(self, raw: np.ndarray, frame_size: tuple[int, int], task: str | None,
                      times: np.ndarray | None = None) -> dict:
        """raw: (T, 9, 3) pixel x, y and confidence sampled at ``self.fps``; frame_size: (width, height)."""
        cfg, fps = self.cfg, self.fps
        warnings: list[str] = []
        raw = np.asarray(raw, np.float32)
        max_gap = int(round((self.bundle.meta["max_interp_gap_s"] if self.bundle else cfg.dataset.max_interp_gap_s) * fps))
        person = float(np.mean(np.isfinite(raw[:, :, 0]).any(axis=1)))
        if person < float(cfg.inference.min_person_fraction):
            raise AnalysisError("No person was detected in most of the video.")
        if person < float(cfg.inference.low_person_fraction):
            warnings.append(f"A person was detected in only {person:.0%} of sampled frames; results are less reliable.")
        try:
            norm = normalize_pose(raw, float(cfg.inference.conf_threshold), max_gap)
        except NormalizationError as exc:
            raise AnalysisError("The upper body (shoulders or hips) was not visible clearly enough to analyze. "
                                f"Film the whole upper body from the front or side. ({exc})") from exc
        feats = make_features(norm.coords, norm.mask, fps)
        motion = motion_energy(feats)
        mode, model_info, pred = "motion_only", None, None
        if self.bundle is not None and task is not None:
            from stepsense.analysis.progress import ensemble_predict

            if task not in self.bundle.task_vocab:
                raise AnalysisError(f"'{task}' is not one of the task types this model was trained on: "
                                    f"{', '.join(self.bundle.task_vocab)}.")
            pred = ensemble_predict(self.bundle.models, feats, self.bundle.task_vocab.index(task))
            if len(self.bundle.models) == 1:
                pred["progress_std"] = None
            mode = "model"
            model_info = {"name": self.bundle.card.get("name"), "ensemble_size": len(self.bundle.models),
                          "task": task, "synthetic_training_data": bool(self.bundle.meta.get("synthetic_data")),
                          "trained_with": self.bundle.card.get("config_file")}
            params = AnalysisParams.from_config(cfg, fps, self.bundle.calibration)
            embedding = pred["embedding"]
        else:
            if self.bundle is None:
                warnings.append("No trained model is installed, so procedural progress is not estimated.")
            else:
                warnings.append("Progress is only estimated for the task types the model was trained on.")
            novelty = self.bundle.novelty if (self.bundle and self.bundle.novelty) else MotionNoveltyBaseline(fps)
            embedding = novelty.descriptors(feats)
            params = AnalysisParams.from_config(cfg, fps, self.bundle.calibration if self.bundle else None)

        res = analyze(pred["progress"] if pred else None, pred.get("progress_std") if pred else None,
                      embedding, motion, norm.quality, params)
        if float(np.mean(norm.quality)) < float(cfg.analysis.low_quality_threshold):
            warnings.append("Pose tracking quality is low for much of the video; treat all estimates with caution.")
        status = "low_confidence" if warnings and mode == "model" else "ok"
        if mode == "motion_only":
            status = "motion_only"
        w, h = frame_size
        joints = raw.copy()
        joints[..., 0] /= max(1, w)
        joints[..., 1] /= max(1, h)
        joints = np.where(np.isfinite(joints), joints, -1.0)
        verbs = list(self.bundle.meta["verbs"]) if self.bundle else list(cfg.labels.verbs)
        verb_top = verb_conf = None
        if pred is not None and pred.get("verb_probs") is not None:
            verb_top = [verbs[i] for i in pred["verb_probs"].argmax(-1)]
            verb_conf = pred["verb_probs"].max(-1)
        T = len(motion)
        t = np.asarray(times, np.float32) if times is not None and len(times) == T else np.arange(T) / fps
        return {
            "status": status, "mode": mode, "warnings": warnings, "model": model_info, "analysis_fps": fps,
            "times": _to_list(t), "progress": _to_list(pred["progress"]) if pred else None,
            "progress_std": _to_list(pred.get("progress_std")) if pred else None,
            "motion": _to_list(motion), "motion_window": _to_list(res["motion_window"]),
            "quality": _to_list(norm.quality), "states": _to_list(res["states"]), "state_names": res["state_names"],
            "repetition_score": _to_list(res["repetition_score"]), "verb_top": verb_top,
            "verb_conf": _to_list(verb_conf), "joints": _to_list(np.round(joints, 4)), "events": res["events"],
            "summary": res["summary"], "params": res["params"], "person_fraction": person,
        }

    def analyze_video(self, path: str | Path, task: str | None,
                      progress: Callable[[str, float], None] | None = None, *, include_strip: bool = True) -> dict:
        cfg = self.cfg.inference
        info = probe_video(path, float(cfg.max_video_minutes))
        try:
            extractor = MediaPipePoseExtractor(int(cfg.model_complexity), float(cfg.min_detection_confidence))
        except PoseExtractionError as exc:
            raise AnalysisError(str(exc)) from exc
        poses = extractor.extract(info, self.fps, int(cfg.max_frame_side),
                                  float(cfg.strip_fps) if include_strip else 0, int(cfg.strip_width),
                                  (lambda f: progress("pose", f)) if progress else None)
        if progress:
            progress("analysis", 0.0)
        result = self.analyze_poses(poses["raw"], (info.width, info.height), task, poses["times"])
        result["video"] = {"fps": info.fps, "frames": info.frame_count, "width": info.width, "height": info.height,
                           "duration_s": info.duration_s}
        result["strip"] = poses["strip"]
        if progress:
            progress("analysis", 1.0)
        return result
