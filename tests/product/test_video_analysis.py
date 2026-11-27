"""HTTP integration through StepSense's real MediaPipe and optional PAPNet runtimes."""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.settings import load_settings, resolve
from prakriya.vocab import MODEL_VERBS


CLIP = Path(__file__).resolve().parents[2] / "frontend/public/media/carpentry.mp4"


def settings(tmp_path):
    cfg = load_settings()
    cfg["storage"].update(session_db=tmp_path / "main.sqlite3", project_files=tmp_path / "files")
    return cfg


def post_clip(client, endpoint="/api/vision/analyze"):
    return client.post(endpoint, files={"files": ("carpentry.mp4", CLIP.read_bytes(), "video/mp4")})


def video_runtime():
    pytest.importorskip("cv2")
    mp = pytest.importorskip("mediapipe")
    if not hasattr(mp, "solutions"):
        pytest.skip("The optional MediaPipe Pose solution is required")


def test_disabled_runtime_and_invalid_extension(tmp_path):
    cfg = settings(tmp_path)
    cfg["vision"]["enabled"] = False
    with TestClient(create_app(cfg)) as client:
        assert client.get("/api/vision/status").json()["available"] is False
        assert post_clip(client).status_code == 503
        invalid = client.post("/api/vision/analyze", files={"files": ("other.txt", b"hello", "text/plain")})
        assert invalid.status_code == 415


def test_real_video_uses_persistent_content_cache(tmp_path):
    video_runtime()
    cfg = settings(tmp_path)
    cfg["vision"]["model_bundle"] = None
    with TestClient(create_app(cfg)) as client:
        assert client.get("/api/vision/status").json() == {"available": True, "tasks": [], "model_warning": None}
        first = post_clip(client)
        assert first.status_code == 200, first.text[:200]
        result = first.json()
        assert result["cache_hit"] is False and result["mode"] == "motion_only"
        assert result["progress"] is None and result["verb_top"] is None
        assert 0 < result["person_fraction"] < 1
        assert len(result["times"]) == len(result["joints"]) > 50
        assert any(event["kind"] == "low_quality" for event in result["events"])
        assert not result["strip"]
        invalid = client.post("/api/vision/analyze", files={"files": ("invalid.mp4", b"invalid", "video/mp4")})
        assert invalid.status_code == 422
    with TestClient(create_app(cfg)) as client:
        assert post_clip(client).json() == {**result, "cache_hit": True}
        assert post_clip(client, "/api/vision/analyze?task=unsupported").status_code == 422
    with sqlite3.connect(tmp_path / "video-cache.sqlite3") as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT COUNT(*) FROM analysis_results").fetchone() == (1,)


def test_papnet_export_is_loaded_only_for_a_selected_task(tmp_path):
    video_runtime()
    torch = pytest.importorskip("torch")
    from stepsense.models.papnet import PAPNet

    cfg = settings(tmp_path)
    bundle = tmp_path / "synthetic-fixture"
    bundle.mkdir()
    cfg["vision"]["model_bundle"] = str(bundle)
    (bundle / "model_card.json").write_text(json.dumps({"name": "synthetic fixture"}))
    kwargs = {"num_tasks": 1, "num_verbs": 2, "hidden": 8, "gcn_channels": [8], "tcn_layers": 1}
    model = PAPNet(**kwargs)
    torch.save({
        "model_name": "papnet", "model_kwargs": kwargs, "state_dict": model.state_dict(),
        "meta": {"task_vocab": ["fixture"], "fps": 6.25, "max_interp_gap_s": 0.5,
                 "verbs": ["none", "align"], "synthetic_data": True},
    }, bundle / "seed_0.pt")
    with TestClient(create_app(cfg)) as client:
        assert client.get("/api/vision/status").json()["tasks"] == ["fixture"]
        response = post_clip(client, "/api/vision/analyze?task=fixture")
        assert response.status_code == 200, response.text[:200]
        result = response.json()
        assert result["mode"] == "model" and result["model"]["synthetic_training_data"] is True
        assert len(result["progress"]) == len(result["times"])
        assert all(a <= b for a, b in zip(result["progress"], result["progress"][1:]))
        assert post_clip(client, "/api/vision/analyze?task=fixture").json()["cache_hit"] is True


def transferred_bundle():
    path = resolve("models/stepsense_v1")
    if not any(path.glob("seed_*.pt")):
        pytest.skip("Install the local PAPNet checkpoints to run this integration test")
    return path


def test_transferred_bundle_loads_all_five_seeds():
    path = transferred_bundle()
    video_runtime()
    pytest.importorskip("torch")
    from stepsense.inference.pipeline import load_bundle

    bundle = load_bundle(path)
    assert len(bundle.models) == bundle.card["ensemble_size"] == 5
    assert bundle.fps == 6.25
    assert tuple(bundle.meta["verbs"]) == MODEL_VERBS
    assert bundle.meta["synthetic_data"] is False
    assert bundle.card["task_vocab"] == bundle.task_vocab
    assert bundle.card["test_progress_mae_vs_proxy"]["n"] == 117


def test_bundle_rejects_an_incomplete_declared_ensemble(tmp_path):
    video_runtime()
    pytest.importorskip("torch")
    from stepsense.analysis.progress import CheckpointError
    from stepsense.inference.pipeline import load_bundle

    (tmp_path / "model_card.json").write_text(json.dumps({"ensemble_size": 5}), encoding="utf-8")
    (tmp_path / "seed_0.pt").touch()
    with pytest.raises(CheckpointError, match="has 1 checkpoints, expected 5"):
        load_bundle(tmp_path)


def test_transferred_ensemble_runs_video_analysis_and_reuses_cache(tmp_path):
    bundle_path = transferred_bundle()
    video_runtime()
    pytest.importorskip("torch")
    cfg = settings(tmp_path)
    assert resolve(cfg["vision"]["model_bundle"]) == bundle_path
    card = json.loads((bundle_path / "model_card.json").read_text(encoding="utf-8"))
    task = "Lack_Side_Table"
    endpoint = "/api/vision/analyze?task=" + task
    plan = {"plan_id": "manual-check", "steps": [{"step_id": 1, "instruction": "Place the tabletop."}]}

    with TestClient(create_app(cfg)) as client:
        status = client.get("/api/vision/status").json()
        assert status == {"available": True, "tasks": card["task_vocab"], "model_warning": None}
        verified = next(item for item in client.get("/api/models?verify=true").json()["bundles"]
                        if item["name"] == bundle_path.name)
        assert verified["verified"] is True and verified["error"] is None
        session = client.post("/api/assembly/sessions", json={"plan": plan}).json()["state"]
        response = post_clip(client, endpoint)
        assert response.status_code == 200, response.text[:250]
        result = response.json()
        assert result["cache_hit"] is False and result["mode"] == "model"
        assert result["model"]["ensemble_size"] == 5 and result["model"]["task"] == task
        assert result["model"]["synthetic_training_data"] is False
        assert 1 < len(result["times"]) == len(result["verb_top"]) == len(result["progress"])
        assert all(0 <= value <= 1 for value in result["progress"])
        assert any(value > 0 for value in result["progress_std"])
        assert set(result["verb_top"]) <= set(MODEL_VERBS)
        assert client.get("/api/assembly/sessions/" + session["session_id"]).json() == session

    with TestClient(create_app(cfg)) as client:
        assert post_clip(client, endpoint).json() == {**result, "cache_hit": True}
