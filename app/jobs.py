"""Диспетчер конвертаций. Пакет публикуется только после успеха всех операций."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from fastapi import UploadFile

from .common import IMAGES, MIB, Failure, normalize, output_name, validate_upload
from .documents import convert_docx
from .images import convert_image


def convert(upload: UploadFile, target: str, folder: Path) -> Path:
    source = validate_upload(upload)
    target = normalize(target)
    if source not in IMAGES | {"docx"}:
        raise Failure(
            415,
            "unsupported_input",
            "Формат не поддерживается. Выберите DOCX, PNG, JPEG или WebP.",
        )
    if target not in IMAGES | {"pdf"}:
        raise Failure(400, "unsupported_output", "Выберите PDF, PNG, JPEG или WebP.")
    if source == target:
        raise Failure(
            400, "same_format", "Выберите формат, который отличается от исходного."
        )
    dest = folder / output_name(upload, target)
    if source == "docx" and target == "pdf":
        convert_docx(upload, dest)
    elif source in IMAGES and target in IMAGES:
        convert_image(upload, source, target, dest)
    else:
        raise Failure(
            400,
            "unsupported_conversion",
            "DOCX можно перевести в PDF, изображения — в PNG, JPEG или WebP.",
        )
    return dest


def batch(files: list[UploadFile], target: str, folder: Path) -> Path:
    path = folder / "batch.zip"
    total = 0
    with ZipFile(path, "w") as archive:
        for number, upload in enumerate(files, 1):
            with TemporaryDirectory(dir=folder) as tmp:
                try:
                    result = convert(upload, target, Path(tmp))
                except Failure as exc:
                    raise Failure(
                        exc.status, exc.error.code, f"Файл №{number}. {exc}"
                    ) from exc
                total += result.stat().st_size
                if total > 100 * MIB:
                    raise Failure(
                        413, "batch_too_large", "Размер результатов превышает 100 МиБ."
                    )
                archive.write(result, f"{number:02d}-{result.name}")
    return path
