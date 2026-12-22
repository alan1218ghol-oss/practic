import os
import time
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

from app import common, documents, images, limit
from app.main import create_app

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture()
def api(tmp_path):
    with TestClient(create_app(tmp_path, ttl=3600)) as client:
        yield client


def upload(api, name, target, content=None):
    if content is None:
        content = (EXAMPLES / name).read_bytes()
    return api.post(
        "/api/convert", files={"file": (name, content)}, data={"format": target}
    )


def download(api, response):
    assert response.status_code == 201, response.text
    info = response.json()
    assert len(info["id"]) == 32
    assert (
        info["download_url"]
        == f"/api/files/{info['id']}"
        == response.headers["location"]
    )
    result = api.get(info["download_url"])
    assert result.status_code == 200
    assert result.headers["content-type"] == common.MIME[info["format"]]
    assert result.headers["content-disposition"].startswith("attachment")
    assert len(result.content) == info["size_bytes"] > 0
    return result.content


def test_health_and_schema(api):
    assert api.get("/api/health").json()["ttl_seconds"] == 3600
    assert "/static/swagger/swagger-ui-bundle.js" in api.get("/docs").text
    schema = api.get("/openapi.json").json()
    for endpoint in ["convert", "batch", "merge"]:
        op = schema["paths"][f"/api/{endpoint}"]["post"]
        assert "multipart/form-data" in op["requestBody"]["content"]
        assert "201" in op["responses"] and "415" in op["responses"]


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("lake.png", "jpeg"),
        ("lake.png", "JPG"),
        ("lake.jpg", "png"),
        ("lake.png", "webp"),
        ("lake.jpg", "webp"),
    ],
)
def test_image_dimensions(api, source, target):
    data = download(api, upload(api, source, target))
    with Image.open(BytesIO(data)) as im:
        im.load()
        assert im.size == (1440, 640)
        assert im.format == common.normalize(target).upper()


@pytest.mark.parametrize("target", ["jpeg", "png"])
def test_webp_input(api, target):
    data = download(api, upload(api, "lake.png", "webp"))
    result = download(api, upload(api, "фото.webp", target, data))
    with Image.open(BytesIO(result)) as im:
        assert im.format == target.upper()


def test_alpha_and_filename(api):
    image = BytesIO()
    Image.new("RGBA", (16, 16), (25, 25, 25, 0)).save(image, "PNG")
    r = upload(api, "../../CON.PNG", "jpeg", image.getvalue())
    assert r.json()["filename"] == "result.jpeg"
    with Image.open(BytesIO(download(api, r))) as im:
        assert im.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.skipif(not documents.office_binary(), reason="Нужен LibreOffice Writer")
def test_docx_to_pdf(api):
    data = download(api, upload(api, "route.docx", "pdf"))
    assert data.startswith(b"%PDF-")
    pdf = PdfReader(BytesIO(data))
    assert len(pdf.pages) == 1
    text = pdf.pages[0].extract_text()
    assert "Прогулка по берегу Байкала" in text and "13:00" in text
    assert len(pdf.pages[0].images) >= 1


@pytest.mark.parametrize(
    ("name", "target", "body", "status", "code"),
    [
        ("unsupported.txt", "pdf", None, 415, "unsupported_input"),
        ("test.png", "pdf", b"a", 400, "unsupported_conversion"),
        ("test.png", "png", b"a", 400, "same_format"),
        ("file.png", "tiff", b"a", 400, "unsupported_output"),
        ("bad.png", "jpeg", b"not an image", 422, "invalid_image"),
        ("bad.png", "jpeg", b"", 400, "empty_file"),
        ("test.docx", "pdf", b"not a docx", 422, "invalid_docx"),
        (
            "bad.jpg",
            "png",
            (EXAMPLES / "lake.png").read_bytes(),
            415,
            "format_mismatch",
        ),
    ],
)
def test_errors(api, tmp_path, name, target, body, status, code):
    r = upload(api, name, target, body)
    assert r.status_code == status
    assert r.json()["code"] == code and r.json()["message"]
    assert not list(tmp_path.iterdir())


def test_missing_fields_and_id(api):
    r = api.post("/api/convert", data={"format": "png"})
    assert r.status_code == 400 and "file" in r.json()["message"]
    for invalid in ("123", "a" * 32):
        assert api.get("/api/files/" + invalid).status_code == 404


def test_disabled_office(api, monkeypatch):
    monkeypatch.setattr(documents, "office_binary", lambda: None)
    r = upload(api, "route.docx", "pdf")
    assert r.status_code == 503 and r.json()["code"] == "office_unavailable"


def test_limits(api, monkeypatch):
    monkeypatch.setattr(images, "MAX_PIXELS", 200)
    assert upload(api, "lake.png", "jpeg").status_code == 413
    monkeypatch.setattr(common, "FILE_LIMIT", 20)
    assert upload(api, "lake.png", "jpeg").json()["code"] == "file_too_large"
    monkeypatch.setattr(limit, "REQUEST_LIMIT", 100)
    assert upload(api, "lake.png", "jpeg").json()["code"] == "request_too_large"
    r = api.post(
        "/api/convert",
        headers={"Content-Type": "multipart/form-data; boundary=abc"},
        content=iter(
            [
                b'--abc\r\nContent-Disposition: form-data; name="file"; filename="x.png"\r\n\r\n',
                b"x" * 110,
                b"\r\n--abc--\r\n",
            ]
        ),
    )
    assert r.status_code == 413


def test_batch(api):
    files = [("files", ("x.png", (EXAMPLES / "lake.png").read_bytes()))] * 2
    r = api.post("/api/batch", files=files, data={"format": "webp"})
    with ZipFile(BytesIO(download(api, r))) as z:
        assert z.namelist() == ["01-x.webp", "02-x.webp"]
        for name in z.namelist():
            with Image.open(BytesIO(z.read(name))) as im:
                assert im.format == "WEBP"


def test_batch_atomic(api, tmp_path):
    files = [
        ("files", ("x.png", (EXAMPLES / "lake.png").read_bytes())),
        ("files", ("bad.png", b"!")),
    ]
    r = api.post("/api/batch", files=files, data={"format": "jpeg"})
    assert r.status_code == 422 and "№2" in r.json()["message"]
    assert not list(tmp_path.iterdir())
    r = api.post("/api/batch", files=files * 6, data={"format": "jpeg"})
    assert r.status_code == 413 and r.json()["code"] == "too_many_files"


def test_merge_and_order(api):
    files = [
        ("files", ("first.pdf", (EXAMPLES / "checklist.pdf").read_bytes())),
        ("files", ("second.pdf", (EXAMPLES / "results/route.pdf").read_bytes())),
    ]
    r = api.post("/api/merge", files=files)
    reader = PdfReader(BytesIO(download(api, r)))
    assert len(reader.pages) == 2
    assert "Что взять на прогулку" in reader.pages[0].extract_text()
    assert "Прогулка по берегу" in reader.pages[1].extract_text()


def test_merge_invalid(api):
    pdf = ("files", ("a.pdf", (EXAMPLES / "checklist.pdf").read_bytes()))
    assert api.post("/api/merge", files=[pdf]).status_code == 400
    assert (
        api.post("/api/merge", files=[pdf, ("files", ("bad.pdf", b"bad"))]).status_code
        == 422
    )
    assert (
        api.post("/api/merge", files=[pdf, ("files", ("bad.txt", b"bad"))]).status_code
        == 415
    )
    out = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt("example")
    writer.write(out)
    r = api.post(
        "/api/merge", files=[pdf, ("files", ("protected.pdf", out.getvalue()))]
    )
    assert r.json()["code"] == "encrypted_pdf"


def test_expiration_and_cleanup(api, tmp_path):
    info = upload(api, "lake.png", "jpeg").json()
    result = tmp_path / ("result-" + info["id"]) / info["filename"]
    unrelated = tmp_path / "keep.txt"
    unrelated.write_text("keep")
    os.utime(result, (time.time() - 3601,) * 2)
    assert api.get(info["download_url"]).status_code == 404
    api.app.state.store.cleanup()
    assert not result.parent.exists()
    assert unrelated.exists()


def test_background_cleanup(tmp_path):
    with TestClient(create_app(tmp_path, ttl=1)) as client:
        info = upload(client, "lake.png", "jpeg").json()
        assert client.get(info["download_url"]).status_code == 200
        deadline = time.monotonic() + 4
        while any(tmp_path.iterdir()) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not list(tmp_path.iterdir())
        assert client.get(info["download_url"]).status_code == 404


def test_duplicate_names_have_different_links(api):
    one = upload(api, "lake.png", "webp")
    two = upload(api, "lake.png", "webp")
    assert one.json()["download_url"] != two.json()["download_url"]
    assert download(api, one) == download(api, two)


def test_examples_are_accessible(api):
    assert "Конвертер файлов" in api.get("/").text
    for path in [
        "lake.png",
        "lake.jpg",
        "route.docx",
        "results/route.pdf",
        "checklist.pdf",
    ]:
        r = api.get("/examples/" + path)
        assert r.content == (EXAMPLES / path).read_bytes()
