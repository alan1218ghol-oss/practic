from pathlib import Path

from fastapi import UploadFile
from PIL import Image, ImageOps

from .common import Failure

MAX_PIXELS = 20_000_000


def convert_image(upload: UploadFile, source: str, target: str, dest: Path) -> None:
    try:
        with Image.open(upload.file, formats=("JPEG", "PNG", "WEBP")) as original:
            if original.format != source.upper():
                raise Failure(
                    415,
                    "format_mismatch",
                    "Содержимое файла не соответствует расширению.",
                )
            if original.width * original.height > MAX_PIXELS:
                raise Image.DecompressionBombError
            if getattr(original, "is_animated", False):
                raise Failure(
                    415, "animated_image", "Допускаются только статичные изображения."
                )
            original.verify()
        upload.file.seek(0)
        with Image.open(upload.file, formats=("JPEG", "PNG", "WEBP")) as original:
            original.load()
            image = ImageOps.exif_transpose(original)
            transparent = "A" in image.getbands() or "transparency" in image.info
            if target == "jpeg" and transparent:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = image.convert("RGBA" if transparent else "RGB")
            image.info.clear()
    except Image.DecompressionBombError:
        raise Failure(
            413, "image_too_large", "Изображение содержит больше 20 млн пикселей."
        ) from None
    except (OSError, SyntaxError, ValueError, EOFError, OverflowError, IndexError):
        raise Failure(
            422, "invalid_image", "Не удалось прочитать изображение. Проверьте файл."
        ) from None

    options = {"quality": 92} if target in {"jpeg", "webp"} else {}
    try:
        image.save(dest, format=target.upper(), **options)
    except (ValueError, OSError) as exc:
        if isinstance(exc, OSError) and exc.errno:
            raise
        raise Failure(
            422,
            "encoding_failed",
            "Не удалось сохранить изображение в выбранном формате.",
        ) from exc
