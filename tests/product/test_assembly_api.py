import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.assembly.simulation import Timeline
from prakriya.settings import load_settings

EXAMPLE = json.loads((Path(__file__).parents[2] / "examples" / "side_table_plan.json").read_text())
SIMPLE = {"plan_id": "p", "steps": [
    {"step_id": 1, "instruction": "Attach A.", "expected_actions": [{"verb": "attach"}]},
    {"step_id": 2, "instruction": "Flip it.", "expected_actions": [{"verb": "flip"}], "prerequisites": [1]}]}


@pytest.fixture
def c(tmp_path):
    cfg = load_settings()
    cfg["storage"]["session_db"] = str(tmp_path / "sessions.sqlite3")
    with TestClient(create_app(cfg)) as client:
        yield client


def new(c, plan=SIMPLE, **kw):
    r = c.post("/api/assembly/sessions", json={"plan": plan, **kw})
    assert r.status_code == 201, r.text
    return r.json()["state"]["session_id"]


def url(sid, op=""):
    return f"/api/assembly/sessions/{sid}" + (f"/{op}" if op else "")


def obs(tl):
    return {"observations": [o.model_dump(exclude_none=True) for o in tl.drain()]}


def test_create_session_returns_idle_state(c):
    r = c.post("/api/assembly/sessions", json={"plan": SIMPLE}).json()
    s = r["state"]
    assert s["status"] == "idle" and s["plan"]["steps"] == 2 and s["current_step"] is None
    assert c.get(url(s["session_id"])).json() == s


def test_invalid_and_empty_plans_are_rejected_with_details(c):
    r = c.post("/api/assembly/sessions", json={"plan": {"plan_id": "x", "steps": []}})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_plan"
    assert r.json()["detail"]["issues"][0]["code"] == "no_steps"
    cyc = {"plan_id": "x", "steps": [{"step_id": 1, "instruction": "a", "prerequisites": [2]},
                                     {"step_id": 2, "instruction": "b", "prerequisites": [1]}]}
    assert c.post("/api/assembly/sessions", json={"plan": cyc}).status_code == 422
    assert c.post("/api/assembly/sessions", json={"plan": SIMPLE, "surprise": 1}).status_code == 422


def test_config_overrides_are_validated(c):
    assert c.post("/api/assembly/sessions", json={"plan": SIMPLE, "config": {"min_confidence": 0.9}}).status_code == 201
    bad = c.post("/api/assembly/sessions", json={"plan": SIMPLE, "config": {"nonsense": 1}})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "invalid_config"
    bad = c.post("/api/assembly/sessions", json={"plan": SIMPLE, "config": {"min_confidence": 7}})
    assert bad.status_code == 422


def test_unknown_session_is_404_everywhere(c):
    assert c.get(url("nope")).status_code == 404
    for op in ("start", "confirm", "observations"):
        r = c.post(url("nope", op), json=obs(Timeline().add("attach", 0.5)) if op == "observations" else None)
        assert r.status_code == 404 and r.json()["detail"]["code"] == "session_not_found"
    assert c.delete(url("nope")).status_code == 404


def test_start_then_observe_then_confirm_flow(c):
    sid = new(c)
    r = c.post(url(sid, "start")).json()
    assert r["applied"] and r["state"]["status"] == "active" and "Step 1" in r["guidance"]["message"]
    t = Timeline().add("attach", 1.0)
    r = c.post(url(sid, "observations"), json=obs(t)).json()
    assert any(x["credited"] for x in r["results"])
    assert r["state"]["current_step"]["state"] == "appears_complete" and r["state"]["confirmation"]["required"]
    assert all(x["reason"] and x["decision"] for x in r["results"])
    r = c.post(url(sid, "confirm")).json()
    assert r["state"]["current_step"]["step_id"] == 2 and r["guidance"]["kind"] == "step_advanced"


def test_invalid_transitions_are_409_with_a_code_and_change_nothing(c):
    sid = new(c)
    r = c.post(url(sid, "confirm"))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "confirm_not_allowed"
    c.post(url(sid, "start"))
    before = c.get(url(sid)).json()
    for op, code in (("confirm", "step_not_ready"), ("next", "step_not_ready"), ("undo", "nothing_to_undo"),
                     ("back", "nothing_to_go_back_to"), ("resume", "resume_not_allowed"),
                     ("start", "start_not_allowed")):
        r = c.post(url(sid, op))
        assert r.status_code == 409 and r.json()["detail"]["code"] == code, (op, r.text)
    assert c.get(url(sid)).json() == before


def test_observations_before_start_and_with_decreasing_time(c):
    sid = new(c)
    t = Timeline().add("attach", 1.0)
    assert c.post(url(sid, "observations"), json=obs(t)).status_code == 409
    c.post(url(sid, "start"))
    body = obs(Timeline().add("attach", 1.0))
    body["observations"].append(body["observations"][0])
    r = c.post(url(sid, "observations"), json=body)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "timestamp_decreased"
    assert c.get(url(sid)).json()["observations_received"] == 0


def test_observation_validation(c):
    sid = new(c)
    c.post(url(sid, "start"))
    good = {"t": 0, "verb": "attach", "confidence": 0.9}
    for bad in ({**good, "verb": "juggle"}, {**good, "confidence": 1.5}, {**good, "t": -1},
                {**good, "runner_up_verb": "flip"}):
        assert c.post(url(sid, "observations"), json={"observations": [bad]}).status_code == 422
    assert c.post(url(sid, "observations"), json={"observations": []}).status_code == 422


def test_batch_size_limit_comes_from_config(c):
    sid = new(c, config={"max_batch": 3})
    c.post(url(sid, "start"))
    r = c.post(url(sid, "observations"), json=obs(Timeline().add("attach", 1.0)))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "batch_too_large"


def test_skip_requires_acknowledgement(c):
    sid = new(c)
    c.post(url(sid, "start"))
    r = c.post(url(sid, "skip")).json()
    assert not r["applied"] and r["requires_acknowledgement"] and r["guidance"]["kind"] == "skip_warning"
    assert r["state"]["current_step"]["step_id"] == 1
    r = c.post(url(sid, "skip"), json={"acknowledge": False}).json()
    assert not r["applied"]
    r = c.post(url(sid, "skip"), json={"acknowledge": True}).json()
    assert r["applied"] and r["state"]["current_step"]["step_id"] == 2 and r["state"]["steps"][0]["state"] == "skipped"


def test_reject_pause_resume_repeat_back_undo_reset(c):
    sid = new(c)
    c.post(url(sid, "start"))
    t = Timeline().add("attach", 1.0)
    c.post(url(sid, "observations"), json=obs(t))
    r = c.post(url(sid, "reject")).json()
    assert r["state"]["current_step"]["state"] == "active" and r["guidance"]["kind"] == "completion_rejected"
    assert c.post(url(sid, "pause")).json()["state"]["status"] == "paused"
    r = c.post(url(sid, "observations"), json=obs(t.add("attach", 1.0))).json()
    assert not any(x["accepted"] for x in r["results"])
    assert "Step 1" in c.post(url(sid, "repeat")).json()["guidance"]["message"]
    assert c.post(url(sid, "resume")).json()["state"]["status"] == "active"
    c.post(url(sid, "observations"), json=obs(t.idle(0.6).add("attach", 1.0)))
    c.post(url(sid, "confirm"))
    assert c.post(url(sid, "back")).json()["state"]["current_step"]["step_id"] == 1
    assert c.post(url(sid, "undo")).json()["state"]["current_step"]["step_id"] == 2
    r = c.post(url(sid, "reset")).json()
    assert r["state"]["status"] == "idle" and r["state"]["observations_received"] == 0


def test_events_endpoint_and_delete(c):
    sid = new(c)
    c.post(url(sid, "start"))
    c.post(url(sid, "observations"), json=obs(Timeline().add("attach", 1.0)))
    ev = c.get(url(sid, "events")).json()
    assert {"start", "credit", "guidance"} <= {e["kind"] for e in ev["events"]}
    assert ev["recent_observations"][0]["decision"]
    assert c.delete(url(sid)).status_code == 204 and c.get(url(sid)).status_code == 404


def test_full_simulated_session_over_http(c):
    sid = new(c, EXAMPLE)
    c.post(url(sid, "start"))
    t = Timeline()
    script = [lambda: t.add("pick up", 1.0).idle(0.5).add("lay down", 1.0).idle(0.5),
              lambda: t.add("align", 1.2).idle(0.5),
              lambda: [t.add("spin", 1.2).idle(0.6) for _ in range(4)],
              lambda: t.add("flip", 1.2).idle(0.5)]
    for i, build in enumerate(script, 1):
        build()
        s = c.post(url(sid, "observations"), json=obs(t)).json()["state"]
        assert s["current_step"]["step_id"] == i and s["current_step"]["state"] == "appears_complete", (i, s)
        r = c.post(url(sid, "confirm")).json()
    assert r["state"]["status"] == "completed" and "can't verify the physical result" in r["guidance"]["message"]


def test_health_vocab_and_plan_validation_still_work(c):
    assert c.get("/api/health").json()["status"] == "ok"
    assert len(c.get("/api/vocab").json()["model_verbs"]) == 14
    assert c.post("/api/plans/validate", json=EXAMPLE).status_code == 200


def test_openapi_documents_the_assembly_endpoints(c):
    paths = c.get("/openapi.json").json()["paths"]
    for op in ("start", "pause", "resume", "repeat", "confirm", "reject", "next", "back", "skip", "undo", "reset",
               "observations", "events"):
        assert f"/api/assembly/sessions/{{session_id}}/{op}" in paths


def test_openapi_has_no_stray_parameters(c):
    spec = c.get("/openapi.json").json()
    for path, ops in spec["paths"].items():
        if "/assembly/" not in path:
            continue
        for method, op in ops.items():
            names = {p["name"] for p in op.get("parameters", [])}
            assert names <= {"session_id"}, (path, names)
