"""Проверка OOXML, запуск LibreOffice и объединение страниц PDF."""

import os
import shutil
import signal
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from fastapi import UploadFile
from pypdf import PdfReader, PdfWriter

from .common import MIB, Failure, validate_upload

OFFICE_TIMEOUT = 60
MAX_PAGES = 300


def office_binary() -> str | None:
    for name in ("soffice", "libreoffice"):
        if binary := shutil.which(name):
            return binary
    for root in ("ProgramFiles", "ProgramFiles(x86)"):
        if location := os.getenv(root):
            candidate = Path(location) / "LibreOffice" / "program" / "soffice.com"
            if candidate.is_file():
                return str(candidate)
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return str(mac) if mac.is_file() else None


def check_docx(path: Path) -> None:
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 2000 or sum(e.file_size for e in entries) > 100 * MIB:
                raise Failure(
                    413, "docx_too_large", "Слишком большой объём данных внутри DOCX."
                )
            for entry in entries:
                name = entry.filename.replace("\\", "/")
                if (
                    name.startswith("/")
                    or ".." in name.split("/")
                    or entry.flag_bits & 1
                ):
                    raise ValueError
                if name.lower().endswith("vbaproject.bin"):
                    raise Failure(
                        415,
                        "unsafe_document",
                        "Документы с макросами не поддерживаются.",
                    )
                if name.endswith(".rels"):
                    for rel in fromstring(archive.read(entry)):
                        if rel.get("TargetMode") == "External" and not rel.get(
                            "Type", ""
                        ).endswith("/hyperlink"):
                            raise Failure(
                                415,
                                "unsafe_document",
                                "Вставьте внешние ресурсы в сам документ.",
                            )
            types = fromstring(archive.read("[Content_Types].xml"))
            if not any(
                t.get("ContentType", "").endswith("wordprocessingml.document.main+xml")
                for t in types
            ):
                raise ValueError
            document = fromstring(archive.read("word/document.xml"))
            if (
                not document.tag.endswith("}document")
                or document.find("{*}body") is None
            ):
                raise ValueError
            if archive.testzip():
                raise ValueError
    except (
        BadZipFile,
        KeyError,
        ParseError,
        DefusedXmlException,
        ValueError,
        RuntimeError,
        NotImplementedError,
        EOFError,
        ZlibError,
        OSError,
    ):
        raise Failure(
            422, "invalid_docx", "Файл повреждён или не является документом DOCX."
        ) from None


def convert_docx(upload: UploadFile, dest: Path) -> None:
    # Уникальный профиль исключает передачу запроса уже открытому экземпляру Writer.
    with TemporaryDirectory(dir=dest.parent) as folder:
        work = Path(folder).resolve()
        source = work / "input.docx"
        with source.open("wb") as output:
            shutil.copyfileobj(upload.file, output)
        check_docx(source)
        binary = office_binary()
        if not binary:
            raise Failure(
                503,
                "office_unavailable",
                "Для конвертации DOCX установите LibreOffice Writer.",
            )
        command = [
            binary,
            "--headless",
            "--norestore",
            "--nodefault",
            "--nologo",
            f"-env:UserInstallation={(work / 'profile').as_uri()}",
            "--convert-to",
            "pdf:writer_pdf_Export",
            "--outdir",
            str(work),
            str(source),
        ]
        proc = subprocess.Popen(
            command,
            cwd=work,
            start_new_session=os.name == "posix",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            proc.wait(timeout=OFFICE_TIMEOUT)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
            proc.wait()
            raise Failure(
                504, "office_timeout", "LibreOffice не завершил обработку за 60 секунд."
            ) from None
        pdf = source.with_suffix(".pdf")
        if proc.returncode or not pdf.is_file() or not pdf.stat().st_size:
            raise Failure(
                422,
                "conversion_failed",
                "LibreOffice не смог преобразовать документ в PDF.",
            )
        pdf.replace(dest)


def merge_pdf(files: list[UploadFile], dest: Path) -> None:
    if len(files) < 2:
        raise Failure(400, "too_few_files", "Для объединения выберите хотя бы два PDF.")
    with PdfWriter() as writer:
        for number, upload in enumerate(files, 1):
            if validate_upload(upload) != "pdf":
                raise Failure(
                    415, "pdf_required", f"Файл №{number} должен иметь расширение .pdf."
                )
            if upload.file.read(5) != b"%PDF-":
                raise Failure(422, "invalid_pdf", f"Файл №{number} не является PDF.")
            upload.file.seek(0)
            try:
                reader = PdfReader(upload.file)
                if reader.is_encrypted:
                    raise Failure(
                        422, "encrypted_pdf", f"Снимите защиту паролем с PDF №{number}."
                    )
                if not reader.pages:
                    raise Failure(422, "empty_pdf", f"В PDF №{number} нет страниц.")
                if len(reader.pages) + len(writer.pages) > MAX_PAGES:
                    raise Failure(
                        413,
                        "too_many_pages",
                        "В результате допускается до 300 страниц.",
                    )
                for page in reader.pages:
                    writer.add_page(page)
            except Failure:
                raise
            except Exception as exc:
                # Некорректные структуры PDF могут вызвать разные ошибки парсера.
                raise Failure(
                    422, "invalid_pdf", f"Не удалось прочитать PDF №{number}."
                ) from exc
        writer.write(str(dest))
