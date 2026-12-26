from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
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
