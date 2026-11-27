"""Local StepSense analysis and versioned, bounded result reuse."""
from __future__ import annotations

import hashlib
import importlib
import json
import logging
import sqlite3
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import time

from prakriya.database import json_text
from prakriya.projects.errors import ProjectError
from prakriya.settings import resolve

LOG = logging.getLogger(__name__)
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm"}
CACHE_VERSION = 1
CACHE_LIMIT = 50
CACHE_AGE = 30 * 86400


class VideoAnalysis:
    def __init__(self, cache: Path, settings: dict):
        self.cache = cache
        self.bundle_path = resolve(settings["model_bundle"]) if settings.get("model_bundle") else None
        self.enabled = settings.get("enabled", True)
        self.guard = Lock()
        self.loaded = None

    def _runtime(self):
        if not self.enabled:
            raise ProjectError(503, "vision_disabled", "Video analysis is disabled in the server settings.")
        try:
            importlib.import_module("cv2")
            mediapipe = importlib.import_module("mediapipe")
            if not hasattr(getattr(mediapipe, "solutions", None), "pose"):
                raise ImportError("MediaPipe Pose solution not found")
            from stepsense.config import load_config
            from stepsense.inference import pipeline
        except (ImportError, OSError, AttributeError) as exc:
            LOG.info("StepSense video runtime unavailable: %s", exc)
            raise ProjectError(503, "vision_unavailable",
                               "Install requirements-vision.txt to enable local video analysis.") from exc
        return pipeline, load_config()

    def _bundle(self, pipeline):
        if self.bundle_path is None:
            return None, ()
        try:
            inputs = sorted([*self.bundle_path.glob("seed_*.pt"), *self.bundle_path.glob("*.json")])
            fingerprint = tuple((path.name, path.stat().st_size, path.stat().st_mtime_ns) for path in inputs)
            if self.loaded is None or self.loaded[0] != fingerprint:
                self.loaded = fingerprint, pipeline.load_bundle(self.bundle_path)
            return self.loaded[1], fingerprint
        except Exception as exc:
            LOG.warning("Configured StepSense bundle could not load: %s", exc)
            raise ProjectError(503, "vision_model_unavailable",
                               "The configured StepSense model could not load. Check the local bundle and PyTorch setup.") from exc

    def status(self) -> dict:
        try:
            with self.guard:
                pipeline, _ = self._runtime()
                try:
                    bundle, _ = self._bundle(pipeline)
                except ProjectError as exc:
                    return {"available": True, "tasks": [], "model_warning": str(exc)}
        except ProjectError as exc:
            return {"available": False, "tasks": [], "reason": str(exc)}
        return {"available": True, "tasks": bundle.task_vocab if bundle else [], "model_warning": None}

    def _connect(self):
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.cache, timeout=10)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS analysis_results (
                cache_key TEXT PRIMARY KEY, inserted REAL NOT NULL, result TEXT NOT NULL CHECK(json_valid(result))
            )""")
        except BaseException:
            db.close()
            raise
        return db

    def _cached(self, key: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT result FROM analysis_results WHERE cache_key = ? AND inserted >= ?",
                             (key, time() - CACHE_AGE)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self, key: str, result: dict) -> None:
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO analysis_results VALUES (?, ?, ?)", (key, time(), json_text(result)))
            db.execute("DELETE FROM analysis_results WHERE inserted < ? OR cache_key IN "
                       "(SELECT cache_key FROM analysis_results ORDER BY inserted DESC LIMIT -1 OFFSET ?)",
                       (time() - CACHE_AGE, CACHE_LIMIT))

    def _key(self, suffix, data, task, config, fingerprint) -> str:
        packages = {}
        packages_to_check = ("mediapipe", "opencv-contrib-python", "numpy")
        if task:
            packages_to_check += ("torch",)
        for name in packages_to_check:
            try:
                packages[name] = version(name)
            except PackageNotFoundError:
                pass
        descriptor = json_text([CACHE_VERSION, suffix, task, config, fingerprint, packages])
        digest = hashlib.sha256(descriptor.encode())
        digest.update(data)
        return digest.hexdigest()

    def analyze(self, filename: str, data: bytes, task: str | None) -> dict:
        suffix = Path(filename).suffix.lower()
        if suffix not in VIDEO_EXTENSIONS:
            raise ProjectError(415, "unsupported_video", "Choose an MP4, MOV, or WebM video.")
        if not data:
            raise ProjectError(422, "invalid_video", "The uploaded video is empty.")
        with self.guard:
            pipeline, config = self._runtime()
            bundle, fingerprint = self._bundle(pipeline) if task else (None, ())
            if task and (bundle is None or task not in bundle.task_vocab):
                raise ProjectError(422, "unknown_task", "The selected task requires a matching local StepSense model.")
            # Keep the portable product workflow bounded independently of research defaults.
            config["inference"]["max_video_minutes"] = min(float(config.inference.max_video_minutes), 3)
            key = self._key(suffix, data, task, config, fingerprint)
            cached = self._cached(key)
            if cached is not None:
                return {"cache_hit": True, **cached}
            from stepsense.inference.pose_extractor import UnsupportedVideoError

            try:
                with TemporaryDirectory(prefix="prakriya-video-") as directory:
                    video = Path(directory) / ("input" + suffix)
                    video.write_bytes(data)
                    result = pipeline.StepSenseAnalyzer(config, bundle).analyze_video(video, task, include_strip=False)
            except (UnsupportedVideoError, pipeline.AnalysisError) as exc:
                raise ProjectError(422, "video_analysis_failed", str(exc)) from exc
            except RuntimeError as exc:
                LOG.exception("StepSense analysis failed")
                raise ProjectError(500, "video_runtime_error", "The video runtime could not complete analysis.") from exc
            self._save(key, result)
            return {"cache_hit": False, **result}
