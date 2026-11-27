"""Video reading and MediaPipe pose extraction (pretrained pose estimator used ONLY for keypoints)."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from stepsense.skeleton import map_to_stepsense


class UnsupportedVideoError(ValueError):
    """The file cannot be decoded as a video, or violates input limits."""


class PoseExtractionError(RuntimeError):
    """Pose estimation could not run or found no person."""


@dataclass
class VideoInfo:
    path: str
    fps: float
    frame_count: int
    width: int
    height: int

    @property
    def duration_s(self) -> float:
        return self.frame_count / self.fps if self.fps > 0 else 0.0


def probe_video(path: str | Path, max_minutes: float | None = None) -> VideoInfo:
    path = str(path)
    if not Path(path).exists():
        raise UnsupportedVideoError(f"file not found: {path}")
    cap = cv2.VideoCapture(path)
    try:
        if not cap.isOpened():
            raise UnsupportedVideoError("this file could not be opened as a video. Use MP4 (H.264), MOV, WebM or AVI.")
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        ok, frame = cap.read()
        if not ok or frame is None:
            raise UnsupportedVideoError("the video contains no decodable frames.")
        if width <= 0 or height <= 0:
            height, width = frame.shape[:2]
    finally:
        cap.release()
    if not np.isfinite(fps) or fps <= 1.0 or fps > 240:
        raise UnsupportedVideoError(f"unsupported frame rate ({fps:.1f} fps).")
    if count <= 0:
        raise UnsupportedVideoError("the video reports no frames.")
    if not (1 <= width <= 4096 and 1 <= height <= 4096):
        raise UnsupportedVideoError("video dimensions must be 4096 pixels or less on each side.")
    info = VideoInfo(path, fps, count, width, height)
    if max_minutes is not None and info.duration_s > max_minutes * 60:
        raise UnsupportedVideoError(f"the video is {info.duration_s / 60:.1f} min long; the limit is {max_minutes:.0f} min.")
    if info.duration_s < 5:
        raise UnsupportedVideoError("the video is shorter than 5 seconds; there is too little movement to analyze.")
    return info


def _resize(frame: np.ndarray, max_side: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = min(1.0, float(max_side) / max(h, w))
    if scale >= 1.0:
        return frame
    return cv2.resize(frame, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)


def _jpeg_b64(frame: np.ndarray, width: int) -> str:
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (width, max(1, int(round(h * width / w)))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else ""


class MediaPipePoseExtractor:
    def __init__(self, model_complexity: int = 1, min_detection_confidence: float = 0.5,
                 min_tracking_confidence: float = 0.5):
        try:
            import mediapipe as mp
        except ImportError as exc:
            raise PoseExtractionError("MediaPipe is not installed. Run: pip install --no-deps mediapipe==0.10.14") from exc
        if not hasattr(mp, "solutions") or not hasattr(mp.solutions, "pose"):
            raise PoseExtractionError(f"MediaPipe {getattr(mp, '__version__', '?')} lacks the Pose solution API; "
                                      "install the pinned version: pip install --no-deps mediapipe==0.10.14")
        self._mp = mp
        self.kwargs = dict(static_image_mode=False, model_complexity=int(model_complexity), smooth_landmarks=True,
                           enable_segmentation=False, min_detection_confidence=float(min_detection_confidence),
                           min_tracking_confidence=float(min_tracking_confidence))

    def extract(self, info: VideoInfo, target_fps: float, max_side: int = 960, strip_fps: float = 2.0,
                strip_width: int = 360, progress: Callable[[float], None] | None = None) -> dict:
        """Return raw (T, 9, 3) pixel poses with visibility, sample times, and a JPEG playback strip."""
        cap = cv2.VideoCapture(info.path)
        if not cap.isOpened():
            raise UnsupportedVideoError("the video could not be reopened for pose extraction.")
        times, poses, strip = [], [], []
        next_t, next_strip = 0.0, 0.0
        step = 1.0 / float(target_fps)
        strip_step = 1.0 / float(strip_fps) if strip_fps else None
        idx = 0
        try:
            with self._mp.solutions.pose.Pose(**self.kwargs) as pose:
                while idx < info.frame_count:
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        break
                    t = idx / info.fps
                    idx += 1
                    if strip_step is not None and t + 1e-9 >= next_strip:
                        strip.append({"t": round(t, 3), "jpg": _jpeg_b64(frame, strip_width)})
                        next_strip += strip_step
                    if t + 1e-9 < next_t:
                        continue
                    next_t += step
                    rgb = cv2.cvtColor(_resize(frame, max_side), cv2.COLOR_BGR2RGB)
                    res = pose.process(rgb)
                    if res.pose_landmarks is None:
                        poses.append(np.full((33, 3), np.nan, np.float32))
                    else:
                        lm = res.pose_landmarks.landmark
                        poses.append(np.array([[p.x * info.width, p.y * info.height, p.visibility] for p in lm],
                                              np.float32))
                    times.append(t)
                    if progress is not None and info.frame_count:
                        progress(min(1.0, idx / info.frame_count))
        finally:
            cap.release()
        if not poses:
            raise UnsupportedVideoError("no frames could be decoded from the video.")
        raw33 = np.stack(poses)
        raw9 = map_to_stepsense(raw33, "mediapipe33")
        person = float(np.mean(np.isfinite(raw33[:, 0, 0])))
        return {"raw": raw9, "times": np.asarray(times, np.float32), "person_fraction": person, "strip": strip}
