import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.assembly.engine import AssemblyEngine
from prakriya.assembly.snapshot import encode
from tests.product.helpers import basic_plan, plan, step
from tests.product.projects.conftest import image_bytes, new_project, upload


def save_plan(client, url, **params):
    return client.put(url + "/plan", params=params,
                      json=plan(step(1), step(2, "attach", prerequisites=[1])).model_dump(mode="json"))


def approve(client, url):
    response = client.post(url + "/plan/review")
    assert response.status_code == 200, response.text
    response = client.post(url + "/plan/approve", params={"revision": response.json()["revision"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_project_create_update_list_and_reopen(client, cfg):
    url = new_project(client, description="Before", settings={"units": "metric"})
    project = client.get(url).json()
    assert project["plan_status"] == "unprocessed" and project["status"] == "not_started"
    assert project["plan"]["plan"] is None and project["files"] == []
    changed = client.patch(url, json={"name": "Entryway shelf", "product": "Bookcase", "description": None})
    assert changed.status_code == 200
    assert changed.json()["updated_at"] > project["updated_at"]
    with TestClient(create_app(cfg)) as reopened:
        detail = reopened.get(url).json()
        assert (detail["name"], detail["product"], detail["description"]) == ("Entryway shelf", "Bookcase", None)
        assert detail["settings"] == {"units": "metric"}
        assert detail["created_at"] == project["created_at"]
        assert reopened.get("/api/projects").json() == [changed.json()]
        assert reopened.get(url + "/resume").json()["session_state"] is None
        assert reopened.patch(url, json={"name": None}).status_code == 422
        assert reopened.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_edit_reorder_add_delete_and_review_project_plan(client):
    url = new_project(client)
    first = save_plan(client, url).json()
    assert first["status"] == "draft" and first["plan"]["extractor"]["origin"] == "manual"
    assert client.post(url + "/sessions").status_code == 409
    assert client.post(url + "/plan/approve").status_code == 409
    data = first["plan"]
    data.update(parts=[{"id": "B-17", "quantity": 2}], hardware=[{"id": "H", "quantity": 4}],
                tools=[{"name": "Hex key"}], warnings=["Check diagram labels."], review_status="approved")
    data["steps"] = [
        {"step_id": 3, "instruction": "Align panel", "orientation": "tab upwards", "parts": ["B-17"],
         "hardware": ["H"], "tools": ["Hex key"], "expected_actions": [{"verb": "align"}, {"verb": "insert"}],
         "actions_ordered": False, "user_verified": True},
        {"step_id": 2, "instruction": "Secure panel", "prerequisites": [3], "expected_actions": [{"verb": "tighten"}]},
    ]
    edited = client.put(url + "/plan", json=data, params={"revision": first["revision"]})
    assert edited.status_code == 200, edited.text
    saved = edited.json()["plan"]
    assert [item["step_id"] for item in saved["steps"]] == [3, 2]
    assert saved["steps"][0]["orientation"] == "tab upwards" and saved["steps"][0]["user_verified"]
    assert saved["steps"][0]["actions_ordered"] is False
    assert saved["review_status"] == "draft"
    assert saved["hardware"][0]["quantity"] == 4 and saved["parts"][0]["quantity"] == 2
    assert client.put(url + "/plan", json=data, params={"revision": first["revision"]}).status_code == 409
    reviewed = approve(client, url)
    assert reviewed["plan"]["review_status"] == reviewed["status"] == "approved"
    assert client.get("/api/plans/" + reviewed["plan"]["plan_id"]).json() == reviewed["plan"]


def test_dependency_cycle_and_unresolved_issues_block_approval(client):
    url = new_project(client)
    data = plan(step(1), step(2)).model_dump(mode="json")
    data["steps"][0]["prerequisites"] = [2]
    data["steps"][1]["prerequisites"] = [1]
    assert client.put(url + "/plan", json=data).status_code == 422
    assert client.get(url + "/plan").json()["status"] == "unprocessed"
    data["steps"][1]["prerequisites"] = []
    data["steps"][1]["parts"] = ["missing"]
    data["steps"][1]["source_refs"] = [{"file_id": "foreign", "page": 1}]
    assert client.put(url + "/plan", json=data).status_code == 200
    assert client.post(url + "/plan/review").status_code == 200
    response = client.post(url + "/plan/approve")
    assert response.status_code == 422
    assert {"prerequisite_order", "unknown_part", "invalid_source_reference"} <= {
        issue["code"] for issue in response.json()["detail"]["issues"]
    }


def test_linked_session_is_resumable_and_project_delete_cascades(client, cfg):
    url = new_project(client)
    file = upload(client, url, ("manual.png", image_bytes(), "image/png")).json()[0]
    assert client.post(url + "/process", json={"generate_plan": False}).status_code == 200
    assert save_plan(client, url).status_code == 200
    draft = client.get(url + "/plan").json()["plan"]
    assert client.post("/api/assembly/sessions", json={"plan": draft}).status_code == 409
    approve(client, url)
    response = client.post(url + "/sessions", json={"config": {"min_run_observations": 2}})
    assert response.status_code == 201, response.text
    sid = response.json()["state"]["session_id"]
    session = "/api/assembly/sessions/" + sid
    assert client.post(session + "/start").status_code == 200
    assert client.post(session + "/confirm").status_code == 200
    with TestClient(create_app(cfg)) as reopened:
        resume = reopened.get(url + "/resume").json()
        assert resume["project"]["latest_session"]["confirmed_steps"] == 1
        assert resume["project"]["status"] == "in_progress"
        assert resume["session_state"] == reopened.get(session).json()
        assert reopened.get(url + "/sessions").json()[0]["session_id"] == sid
        assert reopened.get(url + "/files/" + file["id"]).status_code == 200
        assert reopened.delete(url).status_code == 204
        assert reopened.get(session).status_code == 404
    with closing(sqlite3.connect(cfg["storage"]["session_db"])) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT COUNT(*) FROM manual_files").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM manual_assets").fetchone() == (0,)
    assert not list(Path(cfg["storage"]["project_files"]).rglob("*.blob"))


def test_concurrent_edit_requires_current_revision(client, cfg):
    url = new_project(client)
    revision = client.get(url).json()["revision"]
    with TestClient(create_app(cfg)) as second, ThreadPoolExecutor(2) as pool:
        responses = [pool.submit(save_plan, worker, url, revision=revision) for worker in (client, second)]
        assert sorted(result.result().status_code for result in responses) == [200, 409]


def test_migration_keeps_previous_session_snapshots(cfg):
    engine = AssemblyEngine(basic_plan(), session_id="preexisting")
    engine.start()
    payload = json.loads(encode(engine))
    payload["plan"].pop("source_refs")
    for step_data in payload["plan"]["steps"]:
        step_data.pop("source_refs")
        step_data.pop("orientation")
    with closing(sqlite3.connect(cfg["storage"]["session_db"])) as db, db:
        db.execute("""CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY NOT NULL, snapshot_version INTEGER NOT NULL,
            snapshot TEXT NOT NULL CHECK(json_valid(snapshot))
        )""")
        db.execute("PRAGMA user_version = 1")
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", ("preexisting", 1, json.dumps(payload)))
    with TestClient(create_app(cfg)) as client:
        assert client.get("/api/assembly/sessions/preexisting").json() == engine.state()
        assert client.get("/api/projects").json() == []


def test_manual_changes_invalidate_approval_and_keep_past_sessions(client):
    url = new_project(client)
    assert save_plan(client, url).status_code == 200
    approve(client, url)
    session = client.post(url + "/sessions")
    assert session.status_code == 201, session.text
    sid = session.json()["state"]["session_id"]
    assert upload(client, url, ("new.png", image_bytes(), "image/png")).status_code == 201
    current = client.get(url + "/plan").json()
    assert current["status"] == current["plan"]["review_status"] == "draft"
    assert client.post(url + "/sessions").status_code == 409
    assert client.get("/api/assembly/sessions/" + sid).status_code == 200


def test_manual_guidance_sessions_keep_the_saved_plan_and_allow_user_confirmation(client):
    url = new_project(client)
    initial = save_plan(client, url)
    assert initial.status_code == 200
    approved = approve(client, url)["plan"]
    assert not approved["steps"][1]["expected_actions"][0]["optional"]
    created = client.post(url + "/sessions", json={"manual_only": True})
    assert created.status_code == 201
    sid = created.json()["state"]["session_id"]
    session = "/api/assembly/sessions/" + sid
    assert client.get(session + "/plan").json()["steps"][1]["expected_actions"][0]["optional"]
    assert client.get(url + "/plan").json()["plan"] == approved
    assert client.post(session + "/start").status_code == 200
    next_step = client.post(session + "/confirm").json()["state"]
    assert next_step["current_step"]["tracking"] == "manual" and next_step["confirmation"]["required"]
    assert client.post(session + "/confirm").json()["state"]["status"] == "completed"
