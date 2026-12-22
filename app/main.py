"""REST API конвертера."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException

from .common import MIME, ErrorBody, Failure
from .documents import office_binary
from .limit import TOO_LARGE, BodyLimit
from .storage import Result, Storage

STATIC = Path(__file__).parent / "static"
ERRORS = {
    status: {"model": ErrorBody, "description": description}
    for status, description in {
        400: "Проверьте поля формы и сочетание форматов",
        413: "Превышено ограничение размера или количества файлов",
        415: "Неподдерживаемый тип файла",
        422: "Файл повреждён или защищён",
        503: "Конвертер временно недоступен",
        504: "Время конвертации истекло",
    }.items()
}
OutputFormat = Annotated[str, Form(description="pdf, png, jpeg (или jpg), webp")]
ManyFiles = Annotated[
    list[UploadFile], File(description="Повторите поле files для каждого файла")
]


async def cleaner(store: Storage) -> None:
    while True:
        await asyncio.sleep(min(60, store.ttl))
        await asyncio.to_thread(store.cleanup)


def create_app(root: Path | None = None, ttl: int | None = None) -> FastAPI:
    store = Storage(
        root or Path(os.getenv("DATA_DIR", "data")),
        ttl if ttl is not None else int(os.getenv("FILE_TTL_SECONDS", "3600")),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store.root.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(store.cleanup)
        task = asyncio.create_task(cleaner(store))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    api = FastAPI(
        title="Конвертер файлов",
        version="1.0.0",
        description="Отправьте multipart/form-data. Получите JSON со ссылкой download_url и скачайте результат методом GET. До 20 МиБ на файл и 50 МиБ на запрос.",
        lifespan=lifespan,
        redoc_url=None,
        docs_url=None,
    )
    api.state.store = store
    api.add_middleware(BodyLimit)
    api.mount("/static", StaticFiles(directory=STATIC), name="static")
    api.mount(
        "/examples",
        StaticFiles(directory=STATIC.parents[1] / "examples"),
        name="examples",
    )

    @api.exception_handler(Failure)
    async def known_error(request: Request, exc: Failure):
        return JSONResponse(exc.error.model_dump(), status_code=exc.status)

    @api.exception_handler(RequestValidationError)
    async def invalid_form(request: Request, exc: RequestValidationError):
        fields = ", ".join(dict.fromkeys(str(e["loc"][-1]) for e in exc.errors()))
        return JSONResponse(
            {
                "code": "invalid_form",
                "message": f"Заполните поля формы ({fields}). Используйте multipart/form-data.",
            },
            400,
        )

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if request.scope.get("too_large"):
            return JSONResponse(TOO_LARGE, 413)
        messages = {
            400: "Некорректное тело запроса.",
            404: "Адрес не найден.",
            405: "Метод не поддерживается.",
        }
        return JSONResponse(
            {
                "code": "http_error",
                "message": messages.get(exc.status_code, "Ошибка запроса."),
            },
            exc.status_code,
            headers=exc.headers,
        )

    @api.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logging.getLogger(__name__).exception("Ошибка конвертера")
        return JSONResponse(
            {"code": "internal_error", "message": "Внутренняя ошибка сервиса."}, 500
        )

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @api.get("/docs", include_in_schema=False)
    def swagger_ui():
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title="Документация API",
            swagger_js_url="/static/swagger/swagger-ui-bundle.js",
            swagger_css_url="/static/swagger/swagger-ui.css",
            swagger_favicon_url="/static/logo.svg",
            swagger_ui_parameters={
                "defaultModelsExpandDepth": -1,
                "validatorUrl": None,
            },
        )

    @api.get("/api/health", summary="Проверить доступность сервиса")
    def health():
        return {
            "status": "ok",
            "docx_available": bool(office_binary()),
            "ttl_seconds": store.ttl,
        }

    @api.post(
        "/api/convert",
        status_code=201,
        responses=ERRORS,
        summary="Преобразовать один файл",
    )
    def convert_file(
        response: Response, file: UploadFile, format: OutputFormat
    ) -> Result:
        """DOCX → PDF или конвертация между PNG, JPEG и WebP."""
        result = store.process("convert", [file], format)
        response.headers["Location"] = result.download_url
        return result

    @api.post(
        "/api/batch",
        status_code=201,
        responses=ERRORS,
        summary="Преобразовать пакет в ZIP",
    )
    def convert_batch(
        response: Response, files: ManyFiles, format: OutputFormat
    ) -> Result:
        """От 1 до 10 файлов, один выходной формат. При любой ошибке архив не создаётся."""
        result = store.process("batch", files, format)
        response.headers["Location"] = result.download_url
        return result

    @api.post("/api/merge", status_code=201, responses=ERRORS, summary="Объединить PDF")
    def merge_files(response: Response, files: ManyFiles) -> Result:
        """От 2 до 10 PDF. Страницы добавляются в порядке отправки."""
        result = store.process("merge", files)
        response.headers["Location"] = result.download_url
        return result

    @api.get(
        "/api/files/{file_id}",
        summary="Скачать готовый файл",
        response_class=StreamingResponse,
        responses={
            200: {
                "description": "Байты результата",
                "content": {
                    m: {"schema": {"type": "string", "format": "binary"}}
                    for m in MIME.values()
                },
            },
            404: {
                "model": ErrorBody,
                "description": "Файл не найден или срок хранения истёк",
            },
        },
    )
    def download(file_id: str):
        stream = store.open_result(file_id)
        path = Path(stream.name)
        headers = {
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(path.name)}",
            "Content-Length": str(os.fstat(stream.fileno()).st_size),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        return StreamingResponse(
            iter(lambda: stream.read(65536), b""),
            media_type=MIME[path.suffix[1:]],
            headers=headers,
            background=BackgroundTask(stream.close),
        )

    return api


app = create_app()
