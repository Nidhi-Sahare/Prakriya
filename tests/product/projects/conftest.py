from io import BytesIO

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from prakriya.api.app import create_app
from prakriya.settings import load_settings


@pytest.fixture
def cfg(tmp_path):
    settings = load_settings()
    settings["storage"].update(session_db=str(tmp_path / "sessions.sqlite3"),
                               project_files=str(tmp_path / "files"))
    settings["ocr"]["executable"] = "missing-test-tesseract"
    return settings


@pytest.fixture
def client(cfg):
    with TestClient(create_app(cfg)) as client:
        yield client


def new_project(client, **fields):
    response = client.post("/api/projects", json={"name": "Workshop shelf", "product": "Shelf", **fields})
    assert response.status_code == 201, response.text
    return "/api/projects/" + response.json()["id"]


def upload(client, url, *items):
    return client.post(url + "/files", files=[("files", item) for item in items])


def image_bytes(fmt="PNG"):
    image = Image.new("RGB", (480, 200), "white")
    ImageDraw.Draw(image).text((20, 30), "A17  4x  JOIN SIDE PANELS", fill="black")
    result = BytesIO()
    image.save(result, format=fmt)
    return result.getvalue()


@pytest.fixture
def pdf_bytes():
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 60), "Step 1: Attach the two side panels A.")
        page.insert_image(pymupdf.Rect(20, 90, 400, 250), stream=image_bytes())
        page = doc.new_page()
        page.insert_image(pymupdf.Rect(20, 90, 400, 250), stream=image_bytes())
        return doc.tobytes()
