"""Константы и ошибки, общие для HTTP и обработчиков файлов."""

import re
from pathlib import Path

from fastapi import UploadFile
from pydantic import BaseModel

MIB = 1024 * 1024
FILE_LIMIT = 20 * MIB
REQUEST_LIMIT = 50 * MIB
MAX_FILES = 10
MIME = {
    "pdf": "application/pdf",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "zip": "application/zip",
}
IMAGES = {"jpeg", "png", "webp"}


class ErrorBody(BaseModel):
    code: str
    message: str


class Failure(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.error = ErrorBody(code=code, message=message)
        super().__init__(message)


def normalize(value: str) -> str:
    value = value.strip().lower()
    return "jpeg" if value == "jpg" else value


def validate_upload(upload: UploadFile) -> str:
    if not upload.size:
        raise Failure(400, "empty_file", "Загружен пустой файл.")
    if upload.size > FILE_LIMIT:
        raise Failure(413, "file_too_large", "Размер файла превышает 20 МиБ.")
    return normalize(Path(upload.filename or "").suffix[1:])


def output_name(upload: UploadFile, target: str) -> str:
    # Имена из запроса не используются как пути. Заодно убираем имена устройств Windows.
    stem = Path((upload.filename or "").replace("\\", "/")).stem
    stem = re.sub(r"[^а-яА-ЯёЁa-zA-Z0-9 _-]", "_", stem)[:80].strip()
    if not stem or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)\d", stem, re.IGNORECASE):
        stem = "result"
    return f"{stem}.{target}"
