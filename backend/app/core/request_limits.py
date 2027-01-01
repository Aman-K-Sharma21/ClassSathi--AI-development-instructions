"""ASGI request-body size enforcement.

This middleware runs before FastAPI parses JSON or multipart bodies. It rejects
oversized declared Content-Length values before reading the body, and counts
streamed body bytes as they are received so chunked requests cannot bypass the
limit or keep spooling data after the limit is crossed.
"""

from collections.abc import Awaitable, Callable
import re
from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings

_UUID_PATH_VALUE = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_CONTENT_LENGTH_PATTERN = re.compile(r"^[0-9]+$")


class _RequestBodyTooLarge(BaseException):
    """Internal signal used to stop the downstream body consumer safely.

    It inherits BaseException so framework body parsers cannot convert it into
    a generic validation error before the middleware sends the 413 response.
    Multipart parsing still catches BaseException to close temporary files.
    """


class RequestBodyLimitMiddleware:
    """Apply audio-upload and ordinary API request-body limits."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self._audio_upload_path = re.compile(
            rf"^{re.escape(settings.api_v1_prefix)}/lectures/"
            rf"{_UUID_PATH_VALUE}/audio$"
        )

    def _limit_for(self, scope: Scope) -> tuple[int, str]:
        path = str(scope.get("path", ""))
        method = str(scope.get("method", "GET")).upper()
        if method == "POST" and self._audio_upload_path.fullmatch(path):
            return (
                self.settings.max_audio_upload_bytes
                + self.settings.audio_upload_body_overhead_bytes,
                "audio",
            )
        return self.settings.max_request_body_bytes, "api"

    @staticmethod
    def _error_message(kind: str) -> str:
        if kind == "audio":
            return "The audio file exceeds the configured size limit."
        return "The request body exceeds the configured size limit."

    @staticmethod
    def _parse_content_length(
        scope: Scope,
    ) -> tuple[int | None, bool]:
        values: list[int] = []
        for raw_name, raw_value in scope.get("headers", []):
            if raw_name.lower() != b"content-length":
                continue
            try:
                value = raw_value.decode("ascii").strip()
            except UnicodeDecodeError:
                return None, False
            if not _CONTENT_LENGTH_PATTERN.fullmatch(value):
                return None, False
            values.append(int(value))
        if not values:
            return None, True
        if len(values) != 1:
            return None, False
        return values[0], True

    @staticmethod
    async def _send_error(
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        status_code: int,
        code: str,
        message: str,
    ) -> None:
        state = scope.setdefault("state", {})
        request_id = state.get("request_id") or f"req_{uuid4().hex}"
        state["request_id"] = request_id
        response = JSONResponse(
            status_code=status_code,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "details": [],
                    "request_id": request_id,
                }
            },
        )
        try:
            await response(scope, receive, send)
        except OSError:
            # The client disconnected while the error response was being sent.
            return

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit, kind = self._limit_for(scope)
        declared_length, content_length_valid = self._parse_content_length(scope)
        if not content_length_valid:
            await self._send_error(
                scope,
                receive,
                send,
                status_code=400,
                code="invalid_content_length",
                message="The Content-Length header is invalid.",
            )
            return
        if declared_length is not None and declared_length > limit:
            await self._send_error(
                scope,
                receive,
                send,
                status_code=413,
                code="payload_too_large",
                message=self._error_message(kind),
            )
            return

        received_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                received_bytes += len(chunk)
                if received_bytes > limit or (
                    declared_length is not None
                    and received_bytes > declared_length
                ):
                    raise _RequestBodyTooLarge
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _RequestBodyTooLarge:
            if response_started:
                return
            await self._send_error(
                scope,
                receive,
                send,
                status_code=413,
                code="payload_too_large",
                message=self._error_message(kind),
            )
