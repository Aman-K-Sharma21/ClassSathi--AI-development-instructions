from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.core.readiness import run_readiness_checks
from app.schemas.health import HealthData, HealthResponse

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check API process health",
)
def get_health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        data=HealthData(
            status="ok",
            service=settings.app_name,
            environment=settings.environment,
        )
    )


@router.get(
    "/ready",
    summary="Check API dependency readiness",
)
def get_readiness(
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    result = run_readiness_checks(settings)
    status_code = 200 if result["status"] == "ready" else 503
    result["provider_configuration"] = settings.groq_configuration_status()
    return JSONResponse(
        status_code=status_code,
        content={"data": result},
    )
