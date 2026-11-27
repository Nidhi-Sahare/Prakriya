import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from tests.product.projects.conftest import new_project, upload


@pytest.fixture
def ollama_server():
    """Exercise HTTP transport without requiring a model download."""
    calls, responder = [], {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, payload))
            status, body = responder["call"](payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls, responder
        finally:
            server.shutdown()
            worker.join(timeout=5)


def answer(content):
    return 200, {"message": {"content": content}}


def first_source(payload):
    evidence = json.loads(payload["messages"][-1]["content"])
    page = evidence[0]
    return {"file_id": page["file_id"], "page": page["page"], "diagram_id": page["diagram_ids"][0]}


def test_vision_and_structured_extraction_keep_provenance(cfg, ollama_server, pdf_bytes):
    host, calls, server = ollama_server
    cfg["llm"].update(host=host, text_model="test-text", vision_model="test-vision", max_vision_pages=1)

    def respond(payload):
        if payload["model"] == "test-vision":
            assert payload["messages"][-1]["images"][0].startswith("/9j/")
            return answer("Diagram shows panel A, four fasteners H, and an upward arrow by the tab.")
        assert payload["format"]["title"] == "Extraction"
        evidence = json.loads(payload["messages"][-1]["content"])
        assert evidence[0]["pdf_text"].startswith("Step 1") and not evidence[0]["ocr_text"]
        assert "four fasteners H" in evidence[1]["visual_interpretation"]
        source = first_source(payload)
        return answer(json.dumps({
            "product": "Shelf", "source_refs": [source],
            "parts": [{"id": "A", "quantity": 2, "source_refs": [source]}],
            "hardware": [{"id": "H", "quantity": 4, "source_refs": [source]}],
            "tools": [{"name": "Hex key", "required": True, "source_refs": [source]}],
            "steps": [{"step_id": 1, "instruction": "Attach the side panels A", "source_refs": [source],
                       "orientation": "tab up", "actions_ordered": True, "expected_actions": [{"verb": "align"}, {"verb": "attach"}],
                       "user_verified": True,
                       "uncertainty": [{"field": "orientation", "reason": "The arrow could refer to another part."}]}],
        }))

    server["call"] = respond
    with TestClient(create_app(cfg)) as client:
        url = new_project(client)
        assert upload(client, url, ("guide.pdf", pdf_bytes, "application/pdf")).status_code == 201
        result = client.post(url + "/process")
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["analysis"]["status"] == "completed"
        assert result["analysis"]["visual_interpretations"][0]["page"] == 2
        assert result["analysis"]["warnings"]
        assert result["plan"]["status"] == "draft"
        plan = result["plan"]["plan"]
        assert plan["extractor"] == {"origin": "ollama", "model": "test-text", "vision_model": "test-vision"}
        step = plan["steps"][0]
        assert not step["user_verified"] and step["source_pages"] == [1] and step["source_refs"][0]["page"] == 1
        assert step["diagram_reference"] == step["source_refs"][0]["diagram_id"]
        assert "arrow" in step["uncertainty"][0]["reason"]
        assert plan["hardware"][0]["quantity"] == 4
        assert [path for path, _ in calls] == ["/api/chat", "/api/chat"]
        assert client.post(url + "/process").json()["analysis"]["status"] == "plan_exists"
        assert len(calls) == 2
        assert client.get(url + "/content").json()["analysis"] == result["analysis"]
        assert client.post(url + "/plan/review").status_code == 200
        assert client.post(url + "/plan/approve").status_code == 200
        assert client.post(url + "/sessions").status_code == 201


@pytest.mark.parametrize("mode", ["missing_model", "malformed", "invalid_verb", "foreign_source", "cycle", "empty"])
def test_extraction_failures_preserve_processed_text_without_fabricating_plan(cfg, ollama_server, pdf_bytes, mode):
    host, _, server = ollama_server
    cfg["llm"].update(host=host, text_model="test-text")

    def respond(payload):
        source = first_source(payload)
        step = {"step_id": 1, "instruction": "Attach the side panels", "source_refs": [source]}
        if mode == "missing_model":
            return 404, {"error": "model not found"}
        if mode == "malformed":
            return answer("I am not JSON")
        if mode == "invalid_verb":
            step["expected_actions"] = [{"verb": "glue"}]
        if mode == "foreign_source":
            step["source_refs"] = [{"file_id": "fabricated", "page": 999}]
        if mode == "cycle":
            step["prerequisites"] = [1]
        if mode == "empty":
            return answer("{}")
        return answer(json.dumps({"steps": [step]}))

    server["call"] = respond
    with TestClient(create_app(cfg)) as client:
        url = new_project(client)
        upload(client, url, ("guide.pdf", pdf_bytes, "application/pdf"))
        result = client.post(url + "/process").json()
        assert result["analysis"]["status"] == ("unavailable" if mode == "missing_model" else "invalid_output")
        assert result["analysis"]["message"]
        assert result["plan"]["plan"] is None and result["plan"]["status"] == "unprocessed"
        assert result["documents"][0]["pages"][0]["pdf_text"].startswith("Step 1")


def test_ollama_connection_failure_keeps_manual_editor_available(cfg, pdf_bytes):
    cfg["llm"].update(host="http://127.0.0.1:1", text_model="local-model", timeout_s=1)
    with TestClient(create_app(cfg)) as client:
        url = new_project(client)
        upload(client, url, ("guide.pdf", pdf_bytes, "application/pdf"))
        result = client.post(url + "/process").json()
        assert result["analysis"]["status"] == "unavailable"
        assert result["plan"]["plan"] is None
        manual_plan = {"plan_id": "manual", "steps": [{"step_id": 1, "instruction": "Attach the side panels"}]}
        response = client.put(url + "/plan", json=manual_plan)
        assert response.status_code == 200
        assert response.json()["plan"]["extractor"]["origin"] == "manual"
        assert client.post(url + "/process", json={"replace_plan": True}).json()["plan"] == response.json()


def test_unsourced_ai_fields_remain_blocking_uncertainties(cfg, ollama_server, pdf_bytes):
    host, _, server = ollama_server
    cfg["llm"].update(host=host, text_model="test-text")
    server["call"] = lambda _: answer(json.dumps({
        "steps": [{"step_id": 1, "instruction": "Check the side panels"}],
        "parts": [{"id": "A"}],
    }))
    with TestClient(create_app(cfg)) as client:
        url = new_project(client)
        upload(client, url, ("guide.pdf", pdf_bytes, "application/pdf"))
        view = client.post(url + "/process").json()["plan"]
        assert view["status"] == "draft"
        assert {issue["code"] for issue in view["issues"] if issue["severity"] == "blocking"} == {
            "step_uncertainty", "component_uncertainty"
        }
        assert client.post(url + "/plan/review").status_code == 200
        assert client.post(url + "/plan/approve").status_code == 422
