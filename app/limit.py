"""Контроль размера тела до и во время разбора multipart, в том числе без Content-Length."""

from starlette.datastructures import Headers
from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse

from .common import REQUEST_LIMIT

TOO_LARGE = {"code": "request_too_large", "message": "Размер запроса превышает 50 МиБ."}


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        length = Headers(scope=scope).get("content-length", "0")
        if length.isdigit() and int(length) > REQUEST_LIMIT:
            return await JSONResponse(TOO_LARGE, 413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > REQUEST_LIMIT:
                scope["too_large"] = True
                # Парсер multipart закроет уже открытые временные файлы.
                raise MultiPartException(TOO_LARGE["message"])
            return message

        await self.app(scope, limited_receive, send)
