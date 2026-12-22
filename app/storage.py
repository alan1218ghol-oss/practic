"""Локальное хранение. Пока идёт конвертация, публичной ссылки нет."""

import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from typing import BinaryIO
from uuid import uuid4

from fastapi import UploadFile
from pydantic import BaseModel

from .common import MAX_FILES, MIME, Failure
from .documents import merge_pdf
from .jobs import batch, convert


class Result(BaseModel):
    id: str
    filename: str
    format: str
    size_bytes: int
    download_url: str
    expires_at: datetime


class Storage:
    def __init__(self, root: Path, ttl: int):
        if ttl < 1:
            raise ValueError("FILE_TTL_SECONDS должен быть положительным")
        self.root = root.resolve()
        self.ttl = ttl
        self.slots = BoundedSemaphore(2)

    def process(
        self, operation: str, files: list[UploadFile], target: str = ""
    ) -> Result:
        if len(files) > MAX_FILES:
            raise Failure(
                413, "too_many_files", "За один раз можно отправить до 10 файлов."
            )
        if not self.slots.acquire(blocking=False):
            raise Failure(503, "busy", "Сервис занят. Повторите запрос чуть позже.")
        try:
            with TemporaryDirectory(dir=self.root, prefix=".work-") as folder:
                out = Path(folder) / "output"
                out.mkdir()
                if operation == "merge":
                    result = out / "merged.pdf"
                    merge_pdf(files, result)
                elif operation == "batch":
                    result = batch(files, target, out)
                else:
                    result = convert(files[0], target, out)
                file_id = uuid4().hex
                os.utime(result)
                stat = result.stat()
                info = Result(
                    id=file_id,
                    filename=result.name,
                    format=result.suffix[1:],
                    size_bytes=stat.st_size,
                    download_url=f"/api/files/{file_id}",
                    expires_at=datetime.fromtimestamp(stat.st_mtime + self.ttl, UTC),
                )
                out.rename(self.root / f"result-{file_id}")
                return info
        finally:
            self.slots.release()

    def open_result(self, file_id: str) -> BinaryIO:
        missing = Failure(404, "not_found", "Файл не найден или срок хранения истёк.")
        if not re.fullmatch("[0-9a-f]{32}", file_id):
            raise missing
        folder = self.root / f"result-{file_id}"
        try:
            path = next(folder.iterdir())
            if path.suffix[1:] not in MIME or path.is_symlink() or folder.is_symlink():
                raise missing
            if path.stat().st_mtime + self.ttl <= time.time():
                raise missing
            return path.open("rb")
        except (FileNotFoundError, StopIteration):
            raise missing from None

    def cleanup(self) -> None:
        cutoff = time.time() - self.ttl
        for folder in self.root.glob("result-*"):
            if (
                not re.fullmatch(r"result-[0-9a-f]{32}", folder.name)
                or folder.is_symlink()
            ):
                continue
            try:
                for path in folder.iterdir():
                    if path.stat().st_mtime <= cutoff:
                        path.unlink()
                if not any(folder.iterdir()):
                    folder.rmdir()
            except FileNotFoundError:
                continue
            except OSError:
                logging.getLogger(__name__).warning(
                    "Не удалось очистить каталог результата. Повторим позже."
                )
