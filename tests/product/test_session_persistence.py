import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.api.sessions import SessionNotFound, SessionStore
from prakriya.assembly.config import EngineConfig
from prakriya.assembly.engine import AssemblyEngine
from prakriya.assembly.snapshot import encode
from prakriya.schemas import Observation
from prakriya.settings import load_settings
from tests.product.helpers import basic_plan, ea, plan, step


@pytest.fixture
def database(tmp_path):
    return tmp_path / "nested" / "sessions.sqlite3"


def app_for(database):
    cfg = load_settings()
    cfg["storage"]["session_db"] = str(database)
    return create_app(cfg)


def observation(t, verb, **extra):
    return Observation(t=t, verb=verb, confidence=0.9, **extra)


def send_observations(client, url, *frames):
    return client.post(url + "/observations", json={"observations": [f.model_dump() for f in frames]})


def create_session(client, assembly_plan=None, **overrides):
    response = client.post("/api/assembly/sessions", json={
        "plan": (assembly_plan or basic_plan()).model_dump(mode="json"), "config": overrides,
    })
    assert response.status_code == 201, response.text
    return "/api/assembly/sessions/" + response.json()["state"]["session_id"]


def test_create_reopen_and_preserve_session_configuration(database):
    store = SessionStore(database, EngineConfig(max_batch=8))
    engine = store.create(basic_plan(), {"min_confidence": 0.8, "undo_depth": 3})
    reopened = SessionStore(database, EngineConfig(max_batch=2))
    assert reopened.ids() == [engine.session_id]
    assert encode(reopened.get(engine.session_id)) == encode(engine)


def test_fresh_process_recovers_partial_repeated_run_and_continues(database):
    assembly_plan = plan(step(1, ea("attach", min_occurrences=2)), step(2, "flip", prerequisites=[1]))
    with TestClient(app_for(database)) as client:
        url = create_session(client, assembly_plan, min_run_observations=2)
        client.post(url + "/start")
        response = send_observations(client, url, observation(0.0, "attach"), observation(0.1, "attach"),
                                     observation(0.2, "none"), observation(0.3, "attach"))
        state = response.json()["state"]
        history = client.get(url + "/events").json()
        assert state["current_step"]["expected_actions"][0]["observed"] == 1

    result = subprocess.run([sys.executable, "-c", """
import json
import sys
from fastapi.testclient import TestClient
from tests.product.test_session_persistence import app_for, observation, send_observations

with TestClient(app_for(sys.argv[1])) as client:
    url = sys.argv[2]
    state = client.get(url)
    history = client.get(url + "/events")
    continued = send_observations(client, url, observation(0.4, "attach"))
    assert state.status_code == history.status_code == continued.status_code == 200
    print(json.dumps([state.json(), history.json(), continued.json()]))
""", str(database), url], check=True, text=True, capture_output=True, timeout=20)
    recovered, recovered_history, continued = json.loads(result.stdout)
    assert recovered == state
    assert recovered_history == history
    assert continued["results"][0]["credited"]
    assert continued["state"]["confirmation"]["required"]
    assert continued["state"]["current_step"]["expected_actions"][0]["observed"] == 2

    with TestClient(app_for(database)) as client:
        undone = client.post(url + "/undo").json()
        assert undone["state"]["current_step"]["expected_actions"][0]["observed"] == 1
        assert undone["events"][0]["detail"]["undone"] == "credit"
        still_same_run = send_observations(client, url, observation(0.5, "attach")).json()
        assert not still_same_run["results"][0]["credited"]
        new_run = send_observations(client, url, observation(0.6, "none"),
                                    observation(0.7, "attach"), observation(0.8, "attach")).json()
        assert new_run["state"]["confirmation"]["required"]
        assert client.post(url + "/confirm").json()["state"]["current_step"]["step_id"] == 2


def test_full_engine_snapshot_preserves_timers_misfit_and_bounded_observations(database):
    overrides = {"min_run_observations": 2, "correction_min_run_observations": 4, "max_logged_observations": 3}
    store = SessionStore(database)
    engine = store.create(basic_plan(), overrides)
    reference = AssemblyEngine(engine.plan, engine.cfg, engine.session_id)
    frames = [observation(0, "pick up"), observation(0.1, "pick up"), observation(0.2, "attach"),
              observation(0.3, "attach"), observation(0.4, "attach", runner_up_verb="push", runner_up_confidence=0.85),
              observation(0.5, "attach", tracking_quality=0.2)]
    reference.start()
    reference.observe_many(frames)
    with store.edit(engine.session_id) as working:
        working.start()
        working.observe_many(frames)

    reopened = SessionStore(database)
    with reopened.edit(engine.session_id) as restored:
        assert restored.core == reference.core
        assert restored.core.misfit == {"kind": "later", "verb": "attach", "later": 2}
        assert restored.core.low_tracking_since_t == 0.5
        assert restored.core.unclear_since_t == 0.4
        assert restored.core.last_emitted == {"encouragement": 0.1}
        assert restored.observations.total == 6
        assert [row.observation for row in restored.observations.records()] == frames[-3:]
        assert restored.undo_stack.entries() == reference.undo_stack.entries()
        continued = [observation(0.6, "attach"), observation(0.7, "attach")]
        outcomes = restored.observe_many(continued)
        assert outcomes == reference.observe_many(continued)
        assert outcomes[-1].decision == "correction_later"
    assert encode(store.get(engine.session_id)) == encode(reference)


def test_confirmation_skip_warning_acknowledgement_reset_and_delete_across_reopens(database):
    with TestClient(app_for(database)) as client:
        url = create_session(client, plan(step(1), step(2, "attach", prerequisites=[1]), step(3, "flip")),
                             min_run_observations=1)
        client.post(url + "/start")
        assert client.post(url + "/confirm").json()["state"]["steps"][0]["finished_via"] == "confirm"
        warning = client.post(url + "/skip").json()
        assert warning["requires_acknowledgement"] and not warning["applied"]

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == warning["state"]
        assert warning["events"][0]["kind"] == "skip_warning"
        skipped = client.post(url + "/skip", json={"acknowledge": True}).json()["state"]
        assert skipped["skipped_steps"] == [2]
        assert skipped["steps"][1]["finished_via"] == "skip"
        send_observations(client, url, observation(1, "flip"))
        completed = client.post(url + "/confirm").json()["state"]
        assert completed["status"] == "completed"
        history = client.get(url + "/events").json()

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == completed
        assert client.get(url + "/events").json() == history
        undone = client.post(url + "/undo").json()["state"]
        assert undone["steps"][2]["state"] == "appears_complete"
        reset = client.post(url + "/reset").json()["state"]
        assert reset["status"] == "idle" and reset["resets"] == 1 and not reset["can_undo"]
        assert reset["observations_received"] == 0 and reset["last_observation_t"] is None
        assert all(record["state"] == "pending" and record["finished_via"] is None for record in reset["steps"])

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == reset
        after_reset = client.get(url + "/events").json()
        assert after_reset["recent_observations"] == []
        assert after_reset["events"][:len(history["events"])] == history["events"]
        assert client.delete(url).status_code == 204

    with TestClient(app_for(database)) as client:
        assert client.get(url).status_code == 404
        assert client.get(url + "/events").status_code == 404
        assert client.post(url + "/start").status_code == 404
        assert client.delete(url).status_code == 404


def test_paused_lifecycle_and_ignored_observations_survive_restart(database):
    with TestClient(app_for(database)) as client:
        url = create_session(client)
        client.post(url + "/start")
        client.post(url + "/pause")
        frames = send_observations(client, url, observation(0.4, "pick up", tracking_quality=0.2)).json()
        assert frames["state"]["status"] == "paused"
        assert frames["results"][0]["decision"] == "ignored_paused"

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == frames["state"]
        assert client.post(url + "/resume").json()["state"]["status"] == "active"


def test_multiple_stores_serialize_concurrent_writes(database):
    stores = [SessionStore(database), SessionStore(database)]
    sid = stores[0].create(basic_plan()).session_id
    with stores[1].edit(sid) as engine:
        engine.start()

    barrier = Barrier(8, timeout=10)

    def repeat(index):
        barrier.wait()
        with stores[index % 2].edit(sid) as engine:
            engine.repeat()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(repeat, range(8)))

    events = stores[0].get(sid).events.all()
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert sum(e["kind"] == "repeat" for e in events) == 8
    stores[1].delete(sid)
    with pytest.raises(SessionNotFound):
        stores[0].get(sid)


def test_rolls_back_if_engine_fails_after_processing_observations(database, monkeypatch):
    with TestClient(app_for(database), raise_server_exceptions=False) as client:
        url = create_session(client, min_run_observations=1)
        client.post(url + "/start")
        state = client.get(url).json()
        history = client.get(url + "/events").json()
        observe = AssemblyEngine.observe

        def fail_on_second(engine, frame):
            if frame.t == 2:
                assert engine.observations.total == 1 and len(engine.undo_stack) == 1
                raise RuntimeError("injected during a batch")
            return observe(engine, frame)

        monkeypatch.setattr(AssemblyEngine, "observe", fail_on_second)
        response = send_observations(client, url, observation(1, "pick up"), observation(2, "align"))
        assert response.status_code == 500

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == state
        assert client.get(url + "/events").json() == history


def test_rolls_back_sqlite_failure_after_snapshot_update(database):
    with TestClient(app_for(database), raise_server_exceptions=False) as client:
        url = create_session(client)
        state = client.get(url).json()
        with closing(sqlite3.connect(database)) as db:
            original = db.execute("SELECT snapshot FROM sessions").fetchone()[0]
            db.execute("""
                CREATE TRIGGER reject_update AFTER UPDATE ON sessions
                BEGIN SELECT RAISE(FAIL, 'injected after update'); END
            """)
        assert client.post(url + "/start").status_code == 500
        with closing(sqlite3.connect(database)) as db:
            assert db.execute("SELECT snapshot FROM sessions").fetchone()[0] == original
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            db.execute("DROP TRIGGER reject_update")

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == state
        assert client.post(url + "/start").status_code == 200


def test_invalid_commands_and_batches_leave_database_unchanged(database):
    with TestClient(app_for(database)) as client:
        url = create_session(client, max_batch=2)
        assert client.post(url + "/start").status_code == 200
        assert send_observations(client, url, observation(1, "pick up")).status_code == 200
        with closing(sqlite3.connect(database)) as db:
            baseline = db.execute("SELECT snapshot FROM sessions").fetchone()[0]

        assert client.post(url + "/confirm").status_code == 409
        assert send_observations(client, url, observation(3, "pick up"), observation(2, "align")).status_code == 422
        too_large = send_observations(client, url, *(observation(t, "align") for t in (2, 3, 4)))
        assert too_large.json()["detail"]["code"] == "batch_too_large"
        overflow = client.post(url + "/observations", headers={"Content-Type": "application/json"},
                               content='{"observations":[{"t":1e309,"verb":"align","confidence":0.9}]}')
        assert overflow.status_code == 422
        with closing(sqlite3.connect(database)) as db:
            assert db.execute("SELECT snapshot FROM sessions").fetchone()[0] == baseline


def test_database_version_json_constraint_and_integrity(database):
    SessionStore(database).create(basic_plan())
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        with db, pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE sessions SET snapshot = ?", ("not JSON",))
        db.execute("PRAGMA user_version = 999")
    with pytest.raises(RuntimeError, match="Unsupported session database schema version 999"):
        SessionStore(database)


def test_unknown_snapshot_version_stops_startup(database):
    SessionStore(database).create(basic_plan())
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE sessions SET snapshot_version = 999")
    with pytest.raises(ValueError, match="unsupported session snapshot version 999"):
        with TestClient(app_for(database)):
            pytest.fail("startup should reject an unknown snapshot format")


def test_confirmation_reprompt_uses_saved_session_clock(database):
    with TestClient(app_for(database)) as client:
        url = create_session(client, plan(step(1, "attach")), min_run_observations=1, confirm_reprompt_s=2)
        client.post(url + "/start")
        waiting = send_observations(client, url, observation(5, "attach")).json()["state"]
        assert waiting["confirmation"]["required"]

    with TestClient(app_for(database)) as client:
        assert client.get(url).json() == waiting
        early = send_observations(client, url, observation(6.9, "none")).json()["results"][0]
        assert early["decision"] == "awaiting_confirmation"
        due = send_observations(client, url, observation(7, "none")).json()["results"][0]
        assert due["decision"] == "confirmation_reprompt"


def test_create_rejects_nonfinite_json_without_inserting(database):
    with TestClient(app_for(database)) as client:
        assembly_plan = basic_plan().model_dump(mode="json")
        assembly_plan["extractor"] = {"bad": float("inf")}
        response = client.post("/api/assembly/sessions", headers={"Content-Type": "application/json"},
                               content=json.dumps({"plan": assembly_plan}))
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "invalid_plan"

        response = client.post("/api/assembly/sessions", headers={"Content-Type": "application/json"},
                               content=json.dumps({"plan": basic_plan().model_dump(mode="json"),
                                                   "config": {"undo_depth": float("inf")}}))
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "invalid_config"
    assert SessionStore(database).ids() == []


def test_app_uses_data_directory_when_database_path_is_unset(tmp_path):
    cfg = load_settings()
    cfg["storage"]["data_dir"] = str(tmp_path)
    with TestClient(create_app(cfg)) as client:
        url = create_session(client)
    with TestClient(create_app(cfg)) as client:
        assert client.get(url).status_code == 200
    assert (tmp_path / "sessions.sqlite3").is_file()


def test_multiple_stores_can_initialize_new_databases_concurrently(tmp_path):
    with ThreadPoolExecutor(max_workers=8) as pool:
        for index in range(30):
            database = tmp_path / f"sessions-{index}.sqlite3"
            barrier = Barrier(8, timeout=10)

            def initialize(_):
                barrier.wait()
                return SessionStore(database).ids()

            assert list(pool.map(initialize, range(8))) == [[]] * 8
