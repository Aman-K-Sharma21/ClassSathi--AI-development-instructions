"""HTTP security response headers for the ClassSathi API.

Headers are added to every HTTP response, including error responses and CORS
preflight responses. HSTS is added only when it is explicitly enabled for an
HTTPS deployment.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Scope, Send

from app.config import Settings

PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), "
    "magnetometer=(), microphone=(), payment=(), usb=()"
)


def security_header_items(settings: Settings) -> list[tuple[str, str]]:
    if not settings.security_headers_enabled:
        return []
    headers: list[tuple[str, str]] = [
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
        ("Permissions-Policy", PERMISSIONS_POLICY),
    ]
    if settings.security_hsts_enabled:
        headers.append(
            (
                "Strict-Transport-Security",
                f"max-age={settings.security_hsts_max_age_seconds}; includeSubDomains",
            )
        )
    return headers


def apply_security_headers(
    headers: MutableHeaders,
    settings: Settings,
    *,
    only_missing: bool = True,
) -> None:
    for name, value in security_header_items(settings):
        if only_missing and name in headers:
            continue
        headers[name] = value


class SecurityHeadersMiddleware:
    """ASGI middleware that adds security headers to every HTTP response."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self._items = security_header_items(settings)

    async def __call__(
        self,
        scope: Scope,
        receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http" or not self._items:
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                if response_started:
                    # Second response-start: forward without modifying headers.
                    # This avoids duplicate headers when the framework replays the
                    # response after an exception.
                    await send(message)
                    return
                response_started = True
                raw = message.get("headers", [])
                if not isinstance(raw, list):
                    raw = list(raw)
                headers = MutableHeaders(raw=raw)
                apply_security_headers(headers, self.settings)
                # Mutate the message in-place so any downstream middleware that
                # inspects message["headers"] (e.g. CORSMiddleware.send) sees the
                # security headers when it builds the final response.
                message["headers"] = headers.raw
            await send(message)

        await self.app(scope, receive, send_with_headers)


def allowed_cors_origin(
    origin: str | None,
    settings: Settings,
) -> str | None:
    if not origin or not settings.cors_allow_credentials:
        return None
    normalized = origin.strip().lower()
    for allowed in settings.cors_allow_origins:
        if normalized == allowed:
            return origin
    return None
