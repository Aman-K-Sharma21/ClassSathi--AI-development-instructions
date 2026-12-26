import asyncio

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.main import create_app


def test_health_endpoint_returns_documented_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_NAME", "ClassSathi API")
    monkeypatch.setenv("ENVIRONMENT", "test")
    get_settings.cache_clear()

    try:
        async def request_health() -> httpx.Response:
            transport = httpx.ASGITransport(app=create_app())
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.get("/api/v1/health")

        response = asyncio.run(request_health())
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.json() == {
        "data": {
            "status": "ok",
            "service": "ClassSathi API",
            "environment": "test",
        }
    }


def test_settings_reject_wildcard_cors_origin() -> None:
    with pytest.raises(ValidationError):
        Settings(cors_allow_origins=["*"])


def test_settings_accept_comma_separated_cors_origins() -> None:
    settings = Settings(
        cors_allow_origins="http://localhost:5173,http://127.0.0.1:5173"
    )

    assert settings.cors_allow_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


def test_cors_preflight_allows_configured_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CORS_ALLOW_ORIGINS",
        '["https://frontend.example"]',
    )
    get_settings.cache_clear()

    try:
        async def send_preflight() -> httpx.Response:
            transport = httpx.ASGITransport(app=create_app())
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                return await client.options(
                    "/api/v1/health",
                    headers={
                        "Origin": "https://frontend.example",
                        "Access-Control-Request-Method": "GET",
                    },
                )

        response = asyncio.run(send_preflight())
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "https://frontend.example"
    )
    assert response.headers["access-control-allow-credentials"] == "true"