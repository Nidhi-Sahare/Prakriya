import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from prakriya.api.app import create_app
from prakriya.manual import ocr
from prakriya.manual.pipeline import DocumentProcessor
from tests.product.projects.conftest import image_bytes, new_project, upload


def test_upload_order_images_pdf_content_cache_cross_project_and_cleanup(client, cfg, pdf_bytes, monkeypatch):
    url = new_project(client)
    mixed = upload(client, url, ("guide.PDF", pdf_bytes, "application/pdf"),
                   ("labels.png", image_bytes(), "image/png"), ("diagram.jpeg", image_bytes("JPEG"), "image/jpeg"))
    assert mixed.status_code == 201, mixed.text
    files = mixed.json()
    assert [f["position"] for f in files] == [1, 2, 3]
    assert [f["filename"] for f in files] == ["guide.PDF", "labels.png", "diagram.jpeg"]
    assert client.get(url + "/files").json() == files
    downloaded = client.get(url + "/files/" + files[0]["id"] + "/download")
    assert downloaded.content == pdf_bytes and downloaded.headers["content-disposition"].startswith("attachment;")
    other = new_project(client)
    assert client.get(other + "/files/" + files[0]["id"]).status_code == 404

    result = client.post(url + "/process")
    assert result.status_code == 200, result.text
    result = result.json()
    assert result["analysis"]["status"] == "not_configured" and result["plan"]["plan"] is None
    pages = result["documents"][0]["pages"]
    assert [page["page"] for page in pages] == [1, 2]
    assert "Step 1: Attach" in pages[0]["pdf_text"]
    assert pages[0]["ocr_status"] == "not_needed"
    assert pages[1]["pdf_text"] == "" and pages[1]["ocr_status"] == "unavailable"
    assert result["documents"][1]["pages"][0]["ocr_status"] == "unavailable"
    diagrams = [d["id"] for d in pages[0]["diagrams"]]
    assert [d["kind"] for d in pages[0]["diagrams"]] == ["page_render", "embedded_image"]
    assert client.get(url + "/diagrams/" + diagrams[1]).content.startswith(b"\xff\xd8")
    assert client.get(other + "/diagrams/" + diagrams[1]).status_code == 404

    def unexpected(*args, **kwargs):
        raise AssertionError("Cached documents should not be parsed again")

    monkeypatch.setattr(DocumentProcessor, "process", unexpected)
    with TestClient(create_app(cfg)) as reopened:
        cached = reopened.post(url + "/process", json={"generate_plan": False}).json()
        assert cached["documents"] == result["documents"]
        assert reopened.get(url + "/content").json()["documents"] == result["documents"]
        assert reopened.delete(url + "/files/" + files[0]["id"]).status_code == 204
        assert reopened.get(url + "/diagrams/" + diagrams[1]).status_code == 404
        assert [f["position"] for f in reopened.get(url + "/files").json()] == [2, 3]
        assert len(list(Path(cfg["storage"]["project_files"]).rglob("*.blob"))) == 4


@pytest.mark.parametrize(("filename", "data", "content_type", "status"), [
    ("guide.exe", b"file", "application/octet-stream", 415),
    ("mismatch.pdf", b"%PDF-1.7", "image/png", 415),
    ("bad.pdf", b"%PDF-INVALID", "application/pdf", 422),
    ("fake.png", b"bad", "image/png", 415),
    ("bad.png", b"\x89PNG\r\n\x1a\ninvalid", "image/png", 422),
    ("../bad.pdf", b"%PDF-INVALID", "application/pdf", 422),
    ("folder\\bad.pdf", b"%PDF-INVALID", "application/pdf", 422),
    ("..／bad.pdf", b"%PDF-INVALID", "application/pdf", 422),
])
def test_upload_rejects_invalid_corrupt_and_unsafe_files(client, filename, data, content_type, status):
    url = new_project(client)
    response = upload(client, url, (filename, data, content_type))
    assert response.status_code == status, response.text
    if "bad.pdf" in filename and filename != "bad.pdf":
        assert response.json()["detail"]["code"] == "unsafe_filename"
    assert client.get(url + "/files").json() == []


def test_limits_and_multipart_errors(cfg):
    cfg["manual"].update(max_file_bytes=512, max_request_bytes=4096, max_project_files=1)
    with TestClient(create_app(cfg)) as client:
        url = new_project(client)
        response = upload(client, url, ("large.png", b"x" * 800, "image/png"))
        assert response.status_code == 413 and response.json()["detail"]["code"] == "upload_too_large"
        body = b"--x\r\nContent-Disposition: form-data; name=files; filename=bad.pdf\r\n\r\n%PDF-1.4"
        response = client.post(url + "/files", content=body, headers={"content-type": "multipart/form-data; boundary=x"})
        assert response.status_code == 400
        assert client.post(url + "/files", json={}).status_code == 415
        assert client.get(url + "/files").json() == []
    cfg["manual"]["max_file_bytes"] = len(image_bytes())
    with TestClient(create_app(cfg)) as client:
        assert upload(client, url, ("small.png", image_bytes(), "image/png")).status_code == 201
        assert upload(client, url, ("next.png", image_bytes(), "image/png")).status_code == 413


def test_ocr_retains_text_and_provenance_and_refreshes_cache(cfg, pdf_bytes, monkeypatch):
    cfg["ocr"]["executable"] = "test-ocr"
    calls = []

    def run(cmd, *, input, **kwargs):
        calls.append(cmd)
        assert input.startswith(b"\xff\xd8")
        return type("Result", (), {"stdout": b"A17 4x JOIN SIDE PANELS"})()

    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/test/bin/tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", run)
    with TestClient(create_app(cfg)) as worker:
        url = new_project(worker)
        upload(worker, url, ("scan.pdf", pdf_bytes, "application/pdf"), ("parts.png", image_bytes(), "image/png"))
        body = worker.post(url + "/process", json={"generate_plan": False}).json()
        pdf, image = body["documents"]
        assert pdf["pages"][0]["ocr_text"] == ""
        assert pdf["pages"][1]["ocr_text"] == image["pages"][0]["ocr_text"] == "A17 4x JOIN SIDE PANELS"
        assert all(call[-2:] == ["-l", "eng"] for call in calls) and len(calls) == 2
        assert worker.post(url + "/process", json={"generate_plan": False}).status_code == 200
        assert len(calls) == 2
        refreshed = worker.post(url + "/process", json={"generate_plan": False, "refresh_documents": True}).json()
        assert len(calls) == 4 and refreshed["documents"] == body["documents"]


def test_upload_and_delete_roll_back_with_storage_cleanup(cfg):
    database = cfg["storage"]["session_db"]
    with TestClient(create_app(cfg), raise_server_exceptions=False) as client:
        url = new_project(client)
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TRIGGER upload_fail AFTER INSERT ON manual_files WHEN NEW.position = 2
                          BEGIN SELECT RAISE(FAIL, 'injected'); END""")
        response = upload(client, url, ("one.png", image_bytes(), "image/png"), ("two.png", image_bytes(), "image/png"))
        assert response.status_code == 500
        assert client.get(url + "/files").json() == []
        assert not list(Path(cfg["storage"]["project_files"]).rglob("*.blob"))
        assert upload(client, url, ("one.png", image_bytes(), "image/png")).status_code == 201
        before = list(Path(cfg["storage"]["project_files"]).rglob("*.blob"))
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TRIGGER delete_fail AFTER DELETE ON projects
                          BEGIN SELECT RAISE(FAIL, 'injected'); END""")
        assert client.delete(url).status_code == 500
        assert len(client.get(url + "/files").json()) == 1
        assert list(Path(cfg["storage"]["project_files"]).rglob("*.blob")) == before


def test_concurrent_processing_claim_and_corrupt_storage_recovery(client, cfg, monkeypatch):
    url = new_project(client)
    assert upload(client, url, ("diagram.png", image_bytes(), "image/png")).status_code == 201
    started, finish = Event(), Event()
    process = DocumentProcessor.process

    def slow(self, *args, **kw):
        started.set()
        assert finish.wait(timeout=5)
        return process(self, *args, **kw)

    monkeypatch.setattr(DocumentProcessor, "process", slow)
    with TestClient(create_app(cfg)) as other, ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.post, url + "/process")
        try:
            assert started.wait(timeout=5)
            assert other.get(url).json()["plan_status"] == "processing"
            assert other.post(url + "/process").status_code == 409
            assert other.delete(url).status_code == 409
        finally:
            finish.set()
        assert future.result(timeout=10).status_code == 200
    with closing(sqlite3.connect(cfg["storage"]["session_db"])) as db:
        source = db.execute("SELECT blob FROM manual_files").fetchone()[0]
    next(Path(cfg["storage"]["project_files"]).rglob(source)).write_bytes(b"corrupt")
    assert client.post(url + "/process", json={"refresh_documents": True}).status_code == 422
    assert client.get(url).json()["plan_status"] == "unprocessed"
    assert client.get(url + "/content").json()["documents"]


def test_tesseract_reads_image_when_installed():
    import shutil
    import subprocess
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    executable = shutil.which("tesseract")
    if not executable:
        pytest.skip("Tesseract executable is not installed")
    languages = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=5)
    if "eng" not in languages.stdout.splitlines():
        pytest.skip("Tesseract English language pack is not installed")
    image = Image.new("RGB", (850, 150), "white")
    ImageDraw.Draw(image).text((20, 30), "ASSEMBLY PANEL A17", fill="black", font=ImageFont.load_default(size=60))
    data = BytesIO()
    image.save(data, format="PNG")
    document, _ = DocumentProcessor(ocr.OCR()).process("0" * 32, "manual.png", "image/png", data.getvalue())
    page = document.pages[0]
    assert page.ocr_status == "extracted"
    assert "PANEL A17" in page.ocr_text


def test_expired_processing_claim_and_orphan_blob_recover_at_startup(client, cfg):
    url = new_project(client)
    assert upload(client, url, ("guide.png", image_bytes(), "image/png")).status_code == 201
    with closing(sqlite3.connect(cfg["storage"]["session_db"])) as db, db:
        db.execute("UPDATE projects SET processing_token = 'interrupted', processing_until = 1")
        namespace = db.execute("SELECT id FROM file_storage").fetchone()[0]
    folder = Path(cfg["storage"]["project_files"]) / namespace
    orphan = folder / ("0" * 32 + ".blob")
    orphan.write_bytes(b"orphan")
    unrelated = folder / "operator-note.txt"
    unrelated.write_text("do not delete")
    with TestClient(create_app(cfg)) as reopened:
        assert not orphan.exists() and unrelated.read_text() == "do not delete"
        assert reopened.get(url).json()["plan_status"] == "unprocessed"
        assert reopened.post(url + "/process", json={"generate_plan": False}).status_code == 200
        assert len(reopened.get(url + "/content").json()["documents"]) == 1


def test_openapi_describes_manual_upload_and_diagram_binary(client):
    paths = client.get("/openapi.json").json()["paths"]
    upload_schema = paths["/api/projects/{project_id}/files"]["post"]["requestBody"]["content"]
    assert upload_schema["multipart/form-data"]["schema"]["properties"]["files"]["items"]["format"] == "binary"
    response = paths["/api/projects/{project_id}/diagrams/{asset_id}"]["get"]["responses"]["200"]
    assert response["content"]["image/jpeg"]["schema"]["format"] == "binary"
