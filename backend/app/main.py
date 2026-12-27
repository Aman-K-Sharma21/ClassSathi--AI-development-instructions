from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.core.exceptions import APIError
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


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    application = FastAPI(
        title=settings.app_name,
        description="ClassSathi backend API.",
        version="0.1.0",
        debug=settings.debug,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            settings.csrf_header_name,
            "Idempotency-Key",
        ],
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