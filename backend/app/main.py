from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings, get_settings
from app.core.exceptions import APIError
from app.core.request_limits import RequestBodyLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.routes.analytics import router as analytics_router
from app.routes.auth import router as auth_router
from app.routes.flashcards import router as flashcards_router
from app.routes.health import router as health_router
from app.routes.learning import router as learning_router
from app.routes.lectures import router as lectures_router
from app.routes.notes import router as notes_router
from app.routes.quizzes import router as quizzes_router
from app.routes.revision import router as revision_router
from app.routes.subjects import router as subjects_router
from app.routes.tutor import router as tutor_router


class UnhandledErrorMiddleware:
    """Convert unhandled exceptions into a sanitized 500 JSON response.

    The middleware runs inside the CORS and security-header middleware so the
    sanitized error response still receives those headers. In debug mode the
    exception is re-raised and the framework's debug traceback is used.
    """

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_with_tracking(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_with_tracking)
        except Exception:
            if (
                self.settings.debug
                or self.settings.environment.casefold() != "production"
                or response_started
            ):
                raise
            state = scope.setdefault("state", {})
            request_id = state.get("request_id") or f"req_{uuid4().hex}"
            state["request_id"] = request_id
            response = JSONResponse(
                status_code=500,
                content={
                    "error": {
                        "code": "internal_error",
                        "message": "The server could not complete the request.",
                        "details": [],
                        "request_id": request_id,
                    }
                },
            )
            await response(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    docs_enabled = bool(settings.api_docs_enabled)
    application = FastAPI(
        title=settings.app_name,
        description="ClassSathi backend API.",
        version="0.1.0",
        debug=settings.debug,
        openapi_url="/openapi.json" if docs_enabled else None,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
    )
    application.add_middleware(
        RequestBodyLimitMiddleware,
        settings=settings,
    )
    application.add_middleware(
        UnhandledErrorMiddleware,
        settings=settings,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            settings.csrf_header_name,
            "Idempotency-Key",
        ],
    )
    application.add_middleware(
        SecurityHeadersMiddleware,
        settings=settings,
    )
    application.include_router(health_router, prefix=settings.api_v1_prefix)
    application.include_router(auth_router, prefix=settings.api_v1_prefix)
    application.include_router(subjects_router, prefix=settings.api_v1_prefix)
    application.include_router(lectures_router, prefix=settings.api_v1_prefix)
    application.include_router(notes_router, prefix=settings.api_v1_prefix)
    application.include_router(flashcards_router, prefix=settings.api_v1_prefix)
    application.include_router(quizzes_router, prefix=settings.api_v1_prefix)
    application.include_router(learning_router, prefix=settings.api_v1_prefix)
    application.include_router(revision_router, prefix=settings.api_v1_prefix)
    application.include_router(analytics_router, prefix=settings.api_v1_prefix)
    application.include_router(tutor_router, prefix=settings.api_v1_prefix)

    @application.exception_handler(APIError)
    async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or (
            f"req_{uuid4().hex}"
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "request_id": request_id,
                }
            },
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None) or (
            f"req_{uuid4().hex}"
        )
        details = [
            {
                "field": ".".join(str(part) for part in error["loc"][1:]) or "request",
                "message": error["msg"],
                "type": error["type"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "details": details,
                    "request_id": request_id,
                }
            },
        )

    return application


app = create_app()