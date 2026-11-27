from fastapi.testclient import TestClient

from prakriya.api import production


def test_public_assets_and_private_workspaces_survive_restart(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<h1>Prakriya</h1>")
    origin = "https://prakriya.example.test"
    monkeypatch.setenv("PRAKRIYA_STATIC_DIR", str(dist))
    monkeypatch.setenv("PRAKRIYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PRAKRIYA_PUBLIC_ORIGIN", origin)
    monkeypatch.setenv("PRAKRIYA_COOKIE_SECRET", "test-secret-for-browser-isolation-only")
    # Runtime and actual five-seed inference have their own unmocked tests.
    monkeypatch.setattr(production.VideoAnalysis, "status", lambda self: {
        "available": True, "tasks": ["a", "b", "c", "d"], "model_warning": None,
    })

    with TestClient(production.create_production_app(), base_url=origin) as first:
        assert first.get("/api/health").is_success
        assert first.get("/api/projects").status_code == 401
        home = first.get("/")
        assert home.text == "<h1>Prakriya</h1>"
        assert "HttpOnly" in home.headers["set-cookie"] and "Secure" in home.headers["set-cookie"]
        signed = first.cookies["prakriya_workspace"]
        payload = {"name": "Private project", "product": "Shelf"}
        blocked = first.post("/api/projects", json=payload, headers={"Origin": "https://other.example"})
        assert blocked.status_code == 403
        project = first.post("/api/projects", json=payload, headers={"Origin": origin})
        assert project.status_code == 201
        project_path = "/api/projects/" + project.json()["id"]

    with TestClient(production.create_production_app(), base_url=origin) as second:
        second.get("/")
        response = second.get("/api/projects")
        assert response.json() == [] and response.headers["cache-control"] == "no-store"
        assert second.get(project_path).status_code == 404
        second.cookies.clear()
        second.cookies.set("prakriya_workspace", signed)
        assert second.get(project_path).json()["name"] == payload["name"]
        second.cookies.clear()
        second.cookies.set("prakriya_workspace", signed[:-1] + ("0" if signed[-1] != "0" else "1"))
        assert second.get(project_path).status_code == 401
