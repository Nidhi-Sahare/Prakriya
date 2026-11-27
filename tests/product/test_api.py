import json

from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.settings import load_settings


def client(tmp_path):
    cfg = load_settings()
    cfg["storage"]["session_db"] = str(tmp_path / "sessions.sqlite3")
    return TestClient(create_app(cfg))


def test_health_and_vocab(tmp_path):
    c = client(tmp_path)
    assert c.get("/api/health").json()["status"] == "ok"
    assert len(c.get("/api/vocab").json()["model_verbs"]) == 14


def test_validate_endpoint(tmp_path):
    c = client(tmp_path)
    plan = {"plan_id": "p", "steps": [{"step_id": 1, "instruction": "Attach A", "parts": ["A"]}]}
    r = c.post("/api/plans/validate", json=plan)
    assert r.status_code == 200 and any(i["code"] == "unknown_part" for i in r.json())
    bad = {"plan_id": "p", "steps": [{"step_id": 1, "instruction": "x", "prerequisites": [3]}]}
    assert c.post("/api/plans/validate", json=bad).status_code == 422


def test_model_route_lists_only_local_metadata(tmp_path):
    cfg = load_settings()
    cfg["storage"]["session_db"] = str(tmp_path / "sessions.sqlite3")
    models_dir = tmp_path / "models"
    cfg["model"] = {"models_dir": str(models_dir)}
    with TestClient(create_app(cfg)) as c:
        assert c.get("/api/models?verify=true").json() == {"models_dir": str(models_dir), "bundles": []}
        bundle = models_dir / "demo"
        bundle.mkdir(parents=True)
        (bundle / "model_card.json").write_text(json.dumps({
            "task_vocab": ["A"], "ensemble_size": 5, "synthetic_training_data": False,
        }), encoding="utf-8")
        result = c.get("/api/models").json()["bundles"]
        assert result == [{"name": "demo", "path": str(bundle), "task_vocab": ["A"], "ensemble_size": 5,
                           "synthetic_training_data": False, "verified": None, "error": None}]
        verification = c.get("/api/models?verify=true").json()["bundles"][0]
        assert verification["verified"] is False
        assert "unavailable" in verification["error"]

        (bundle / "model_card.json").write_text('{"ensemble_size":1e309}', encoding="utf-8")
        invalid = c.get("/api/models").json()["bundles"][0]
        assert invalid["ensemble_size"] is None and invalid["error"]


def test_plan_lookup_keeps_unit1_placeholder(tmp_path):
    response = client(tmp_path).get("/api/plans/example")
    assert response.status_code == 501
    assert response.json()["detail"] == "Plan storage arrives with manual upload (Phase 4)."
