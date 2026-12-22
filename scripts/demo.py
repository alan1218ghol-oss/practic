"""Сквозная проверка по HTTP на тестовых файлах из репозитория."""

import argparse
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx
from PIL import Image
from pypdf import PdfReader

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def run(base_url: str, out: Path) -> None:
    out.mkdir(exist_ok=True, parents=True)
    records = []
    with httpx.Client(base_url=base_url, timeout=90, trust_env=False) as client:

        def request(endpoint, paths, target, save_as):
            key = "file" if endpoint == "convert" else "files"
            form = {"format": target} if target else {}
            files = [(key, (path.name, path.read_bytes())) for path in paths]
            r = client.post("/api/" + endpoint, files=files, data=form)
            data = r.json()
            info = {
                "operation": "POST /api/" + endpoint,
                "files": [p.name for p in paths],
                **form,
                "status": r.status_code,
                "response": data,
            }
            records.append(info)
            print(info["operation"], info["files"], "->", r.status_code)
            if not save_as:
                assert r.status_code == 415 and data["code"] == "unsupported_input"
                return
            assert r.status_code == 201, data
            result = client.get(data["download_url"])
            assert (
                result.status_code == 200 and len(result.content) == data["size_bytes"]
            )
            info["download_status"] = result.status_code
            info["media_type"] = result.headers["content-type"]
            info["saved_as"] = save_as
            (out / save_as).write_bytes(result.content)

        request("convert", [EXAMPLES / "route.docx"], "pdf", "route.pdf")
        request("convert", [EXAMPLES / "lake.png"], "jpeg", "lake.jpeg")
        request("convert", [out / "lake.jpeg"], "png", "restored.png")
        request(
            "batch", [EXAMPLES / "lake.png", EXAMPLES / "lake.jpg"], "webp", "batch.zip"
        )
        request(
            "merge", [out / "route.pdf", EXAMPLES / "checklist.pdf"], None, "merged.pdf"
        )
        request("convert", [EXAMPLES / "unsupported.txt"], "pdf", None)

    pdf = PdfReader(out / "route.pdf")
    assert len(pdf.pages) == 1 and "Байкала" in pdf.pages[0].extract_text()
    merged = PdfReader(out / "merged.pdf")
    assert (
        len(merged.pages) == 2
        and "Что взять на прогулку" in merged.pages[1].extract_text()
    )
    for name, fmt in [("lake.jpeg", "JPEG"), ("restored.png", "PNG")]:
        with Image.open(out / name) as im:
            im.load()
            assert im.size == (1440, 640) and im.format == fmt
    with ZipFile(out / "batch.zip") as archive:
        assert archive.namelist() == ["01-lake.webp", "02-lake.webp"]
        for item in archive.namelist():
            with Image.open(BytesIO(archive.read(item))) as im:
                im.load()
                assert im.format == "WEBP"
    (out / "responses.json").write_text(
        json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print("Проверка пройдена. Результаты в", out.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3001")
    parser.add_argument("--out", type=Path, default=Path("demo-output"))
    args = parser.parse_args()
    run(args.url, args.out)
