from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.security_headers import PERMISSIONS_POLICY
from app.database import create_database_engine, get_db
from app.main import create_app
from app.services.rate_limit_service import get_client_ip

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"
RATE_LIMIT_SECRET = "k" * 48


def dev_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "cookie_secure": False,
        "cookie_samesite": "lax",
    }
    values.update(overrides)
    return Settings(**values)


def production_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "production",
        "cookie_secure": True,
        "cors_allow_origins": ["https://classsathi.example"],
        "rate_limit_hmac_secret": RATE_LIMIT_SECRET,
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "email_backend": "smtp",
        "email_smtp_host": "smtp.example.com",
        "email_smtp_starttls": True,
        "email_from_address": "no-reply@example.com",
        "password_reset_url_base": "https://classsathi.example/reset-password",
    }
    values.update(overrides)
    return Settings(**values)


def assert_security_headers(response, *, hsts: bool = False) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert (
        response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    )
    assert response.headers["permissions-policy"] == PERMISSIONS_POLICY
    if hsts:
        assert response.headers["strict-transport-security"].startswith(
            "max-age=31536000"
        )
    if not hsts:
        assert "strict-transport-security" not in response.headers


# ----------------------------------------------------------------------
# Production configuration validation
# ----------------------------------------------------------------------
def test_production_rejects_debug_mode(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="debug mode"):
        production_settings(tmp_path, debug=True)


def test_development_keeps_convenient_debug_and_http_defaults(
    tmp_path: Path,
) -> None:
    settings = dev_settings(tmp_path, debug=True)
    assert settings.debug is True
    assert settings.cookie_secure is False
    assert settings.security_hsts_enabled is False
    assert settings.docs_enabled is True


def test_production_requires_explicit_cors_origins_with_credentials(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValidationError, match="explicit CORS origins"):
        production_settings(tmp_path, cors_allow_origins=[])
    # Same-origin production API without credentialed cross-origin access.
    same_origin = production_settings(
        tmp_path,
        cors_allow_origins=[],
        cors_allow_credentials=False,
    )
    assert same_origin.cors_allow_credentials is False


def test_wildcard_cors_origins_are_rejected_with_credentials(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValidationError):
        production_settings(tmp_path, cors_allow_origins=["*"])
    with pytest.raises(ValidationError):
        dev_settings(tmp_path, cors_allow_origins=["https://*.example.com"])


def test_production_requires_secure_cookies(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="secure authentication cookies"):
        production_settings(tmp_path, cookie_secure=False)


def test_trusted_proxy_cidrs_are_parsed_and_validated_safely(
    tmp_path: Path,
) -> None:
    settings = dev_settings(
        tmp_path,
        trusted_proxy_cidrs="10.0.0.5/8, 2001:db8:1::/48",
    )
    assert settings.trusted_proxy_cidrs == ["10.0.0.0/8", "2001:db8:1::/48"]
    with pytest.raises(ValidationError, match="invalid trusted proxy CIDR"):
        dev_settings(tmp_path, trusted_proxy_cidrs=["not-a-cidr"])
    with pytest.raises(ValidationError, match="match every address"):
        dev_settings(tmp_path, trusted_proxy_cidrs=["0.0.0.0/0"])
    with pytest.raises(ValidationError, match="match every address"):
        dev_settings(tmp_path, trusted_proxy_cidrs=["::/0"])


def test_forwarded_headers_are_ignored_from_untrusted_peers(
    tmp_path: Path,
) -> None:
    from starlette.requests import Request

    def request_from(peer: str) -> Request:
        return Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/",
                "raw_path": b"/",
                "query_string": b"",
                "root_path": "",
                "headers": [(b"x-forwarded-for", b"198.51.100.9")],
                "client": (peer, 50000),
                "server": ("testserver", 80),
            }
        )

    untrusted = dev_settings(tmp_path, trusted_proxy_cidrs=["10.0.0.0/8"])
    trusted = dev_settings(
        tmp_path,
        trusted_proxy_cidrs=["10.0.0.0/8"],
    )
    assert get_client_ip(request_from("203.0.113.7"), untrusted) == "203.0.113.7"
    assert get_client_ip(request_from("10.0.0.5"), trusted) == "198.51.100.9"


# ----------------------------------------------------------------------
# Security headers and HSTS
# ----------------------------------------------------------------------
def test_security_headers_on_success_and_error_responses(tmp_path: Path) -> None:
    from app.database import Base

    settings = dev_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    application = create_app(settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(application) as client:
            health = client.get("/api/v1/health")
            unauthorized = client.get("/api/v1/auth/me")
            not_found = client.get("/api/v1/does-not-exist")
            validation = client.post(
                "/api/v1/auth/register",
                json={"email": "bad", "password": "short", "display_name": "x"},
            )
            preflight = client.options(
                "/api/v1/auth/login",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
    finally:
        application.dependency_overrides.clear()
        engine.dispose()
    assert health.status_code == 200
    assert unauthorized.status_code == 401
    assert not_found.status_code == 404
    assert validation.status_code == 422
    assert preflight.status_code == 200
    for response in (health, unauthorized, not_found, validation, preflight):
        assert_security_headers(response, hsts=False)
    # CORS behaviour is preserved with security headers enabled.
    assert preflight.headers["access-control-allow-origin"] == (
        "http://localhost:5173"
    )
    assert preflight.headers["access-control-allow-credentials"] == "true"


def test_security_headers_on_body_limit_and_storage_errors(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path, max_request_body_bytes=10)
    with TestClient(create_app(settings)) as client:
        too_large = client.post(
            "/api/v1/auth/login",
            content=b"x" * 100,
            headers={"Content-Type": "application/json"},
        )
    assert too_large.status_code == 413
    assert_security_headers(too_large, hsts=False)


def test_hsts_is_opt_in_only_for_explicit_https(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="HSTS requires HTTPS"):
        dev_settings(
            tmp_path,
            cookie_secure=False,
            security_hsts_enabled=True,
        )
    # Local HTTP development: no HSTS by default.
    with TestClient(create_app(dev_settings(tmp_path))) as client:
        local = client.get("/api/v1/health")
    assert_security_headers(local, hsts=False)

    # Explicit HTTPS configuration enables HSTS on success and error responses.
    https_settings = dev_settings(
        tmp_path,
        cookie_secure=True,
        security_hsts_enabled=True,
        security_hsts_max_age_seconds=86400,
    )
    with TestClient(create_app(https_settings)) as client:
        ok = client.get("/api/v1/health")
        missing = client.get("/api/v1/auth/me")
    for response in (ok, missing):
        assert response.headers["strict-transport-security"] == (
            "max-age=86400; includeSubDomains"
        )
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"


def test_security_headers_can_be_disabled_explicitly(tmp_path: Path) -> None:
    settings = dev_settings(tmp_path, security_headers_enabled=False)
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health")
    assert "x-content-type-options" not in response.headers
    assert "strict-transport-security" not in response.headers


# ----------------------------------------------------------------------
# API documentation exposure
# ----------------------------------------------------------------------
def test_api_docs_are_available_in_development_by_default(tmp_path: Path) -> None:
    with TestClient(create_app(dev_settings(tmp_path))) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_api_docs_are_disabled_in_production_by_default(tmp_path: Path) -> None:
    with TestClient(create_app(production_settings(tmp_path))) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_api_docs_can_be_configured_explicitly(tmp_path: Path) -> None:
    enabled_in_prod = production_settings(tmp_path, api_docs_enabled=True)
    with TestClient(create_app(enabled_in_prod)) as client:
        assert client.get("/docs").status_code == 200
    disabled_in_dev = dev_settings(tmp_path, api_docs_enabled=False)
    with TestClient(create_app(disabled_in_dev)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


# ----------------------------------------------------------------------
# Error and information exposure
# ----------------------------------------------------------------------
def test_unhandled_errors_are_sanitized_in_production_and_kept_in_debug(
    tmp_path: Path,
) -> None:
    class ExplodingError(RuntimeError):
        pass

    def add_route(application) -> None:
        @application.get("/api/v1/boom")
        def boom() -> None:
            raise ExplodingError(
                "secret=/srv/classsathi SELECT password FROM users CHANGE_ME"
            )

    production = create_app(production_settings(tmp_path))
    add_route(production)
    with TestClient(production, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/boom",
            headers={"Origin": "https://classsathi.example"},
        )
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "The server could not complete the request."
    assert body["error"]["details"] == []
    assert body["error"]["request_id"].startswith("req_")
    assert response.headers["access-control-allow-origin"] == (
        "https://classsathi.example"
    )
    assert response.headers["access-control-allow-credentials"] == "true"
    assert_security_headers(response, hsts=False)
    text = response.text
    assert "Traceback" not in text
    assert "/srv/classsathi" not in text
    assert "SELECT" not in text
    assert "CHANGE_ME" not in text
    assert "ExplodingError" not in text

    # Development debug mode still shows useful developer errors.
    development = create_app(dev_settings(tmp_path, debug=True))
    add_route(development)
    with TestClient(development, raise_server_exceptions=False) as client:
        debug_response = client.get("/api/v1/boom")
    assert debug_response.status_code == 500
    assert "ExplodingError" in debug_response.text


def test_production_refresh_cookie_is_secure(tmp_path: Path) -> None:
    settings = dev_settings(
        tmp_path,
        cookie_secure=True,
        database_url="sqlite+pysqlite:///:memory:",
    )
    engine: Engine = create_database_engine(settings)
    from app.database import Base

    Base.metadata.create_all(engine)
    application = create_app(settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(application, base_url="https://testserver") as client:
            response = client.post(
                "/api/v1/auth/register",
                json={
                    "email": "secure@example.edu",
                    "password": "correct horse battery staple",
                    "display_name": "Secure Student",
                    "timezone": "UTC",
                },
            )
        assert response.status_code == 201, response.text
        set_cookies = response.headers.get_list("set-cookie")
        refresh_headers = [
            header
            for header in set_cookies
            if header.startswith(f"{settings.cookie_name}=")
        ]
        assert refresh_headers
        assert "Secure" in refresh_headers[0]
        assert "HttpOnly" in refresh_headers[0]
        assert "SameSite=lax" in refresh_headers[0]
        assert_security_headers(response, hsts=False)
    finally:
        application.dependency_overrides.clear()
        engine.dispose()


def test_credentialed_cors_can_be_disabled_without_breaking_preflight(
    tmp_path: Path,
) -> None:
    settings = dev_settings(
        tmp_path,
        cors_allow_origins=["http://localhost:5173"],
        cors_allow_credentials=False,
    )
    with TestClient(create_app(settings)) as client:
        response = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "http://localhost:5173"
    )
    assert "access-control-allow-credentials" not in response.headers
