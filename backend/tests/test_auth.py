from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    hash_refresh_token,
)
from app.models import User, UserSession

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
REFRESH_URL = "/api/v1/auth/refresh"
LOGOUT_URL = "/api/v1/auth/logout"
ME_URL = "/api/v1/auth/me"
PASSWORD = "  password phrase with Unicode π 🚀 "


def registration_payload(
    email: str = "student@example.edu",
    password: str = PASSWORD,
) -> dict[str, str]:
    return {
        "email": email,
        "password": password,
        "display_name": "  Student  ",
        "timezone": "Asia/Kolkata",
    }


def set_csrf_header(client: TestClient, csrf_token: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf_token}


def read_cookie(response, name: str):
    for header in response.headers.get_list("set-cookie"):
        cookie = SimpleCookie()
        cookie.load(header)
        if name in cookie:
            return cookie[name]
    raise AssertionError(f"Set-Cookie header for {name} was not returned")


def create_auth_user(
    engine: Engine,
    *,
    email: str = "student@example.edu",
    password_hash: str,
    is_active: bool = True,
) -> User:
    user = User(
        email=email,
        password_hash=password_hash,
        display_name="Student",
        is_active=is_active,
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def test_registration_creates_account_and_safe_auth_response(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    response = auth_client.post(
        REGISTER_URL,
        json=registration_payload("  Student@Example.EDU  "),
    )

    assert response.status_code == 201
    body = response.json()["data"]
    assert body["user"]["email"] == "student@example.edu"
    assert body["user"]["display_name"] == "Student"
    assert body["user"]["timezone"] == "Asia/Kolkata"
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["csrf_token"] == auth_client.cookies.get(
        auth_settings.csrf_cookie_name
    )
    assert "refresh_token" not in body
    assert "password_hash" not in str(response.json())

    refresh_cookie = read_cookie(response, auth_settings.cookie_name)
    csrf_cookie = read_cookie(response, auth_settings.csrf_cookie_name)
    assert refresh_cookie.value
    assert refresh_cookie["httponly"]
    assert refresh_cookie["path"] == auth_settings.cookie_path
    assert refresh_cookie["samesite"] == "lax"
    assert not refresh_cookie["secure"]
    assert 0 < int(refresh_cookie["max-age"]) <= 30 * 24 * 60 * 60
    assert not csrf_cookie["httponly"]
    assert csrf_cookie.value == body["csrf_token"]
    assert csrf_cookie["path"] == "/"

    with Session(auth_engine) as db:
        user = db.scalar(select(User).where(User.email == "student@example.edu"))
        stored_session = db.scalar(select(UserSession).where(UserSession.user_id == user.id))
        assert user is not None
        assert user.password_hash != PASSWORD
        assert user.password_hash.startswith("$argon2id$")
        assert stored_session is not None
        assert stored_session.refresh_token_hash == hash_refresh_token(
            refresh_cookie.value
        )
        assert stored_session.refresh_token_hash != refresh_cookie.value


def test_registration_rejects_duplicate_email(
    auth_client: TestClient,
) -> None:
    assert auth_client.post(REGISTER_URL, json=registration_payload()).status_code == 201
    duplicate = auth_client.post(
        REGISTER_URL,
        json=registration_payload("STUDENT@example.edu"),
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_already_registered"


def test_registration_validation_and_errors_do_not_echo_password(
    auth_client: TestClient,
) -> None:
    invalid_email = auth_client.post(
        REGISTER_URL,
        json=registration_payload("not-an-email"),
    )
    weak_password = "short secret"
    invalid_password = auth_client.post(
        REGISTER_URL,
        json=registration_payload(password=weak_password),
    )

    assert invalid_email.status_code == 422
    assert invalid_password.status_code == 422
    assert invalid_password.json()["error"]["code"] == "validation_error"
    assert weak_password not in invalid_password.text


def test_registration_password_length_boundaries_preserve_unicode_and_spaces(
    auth_client: TestClient,
) -> None:
    fourteen = auth_client.post(
        REGISTER_URL,
        json=registration_payload("fourteen@example.edu", "x" * 14),
    )
    fifteen_character_password = " π" + ("x" * 12) + " "
    fifteen = auth_client.post(
        REGISTER_URL,
        json=registration_payload("fifteen@example.edu", fifteen_character_password),
    )
    one_hundred_twenty_eight = auth_client.post(
        REGISTER_URL,
        json=registration_payload("max@example.edu", "x" * 128),
    )
    one_hundred_twenty_nine = auth_client.post(
        REGISTER_URL,
        json=registration_payload("over-max@example.edu", "x" * 129),
    )

    assert fourteen.status_code == 422
    assert fifteen.status_code == 201
    assert one_hundred_twenty_eight.status_code == 201
    assert one_hundred_twenty_nine.status_code == 422


def test_cookie_settings_enforce_secure_cross_site_and_production_rules() -> None:
    with pytest.raises(ValidationError, match="SameSite=None"):
        Settings(_env_file=None, cookie_samesite="none", cookie_secure=False)
    with pytest.raises(ValidationError, match="secure authentication cookies"):
        Settings(
            _env_file=None,
            environment="production",
            cors_allow_origins=["https://frontend.example"],
            cookie_secure=False,
        )
    with pytest.raises(ValidationError, match="explicit CORS origins"):
        Settings(
            _env_file=None,
            environment="production",
            cookie_secure=True,
        )


def test_auth_preflight_allows_credentialed_csrf_header(
    auth_client: TestClient,
) -> None:
    response = auth_client.options(
        REFRESH_URL,
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "x-csrf-token" in response.headers["access-control-allow-headers"].lower()


def test_login_success_and_generic_invalid_credentials(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    create_auth_user(auth_engine, password_hash=hash_password(PASSWORD))

    success = auth_client.post(
        LOGIN_URL,
        json={"email": "STUDENT@example.edu", "password": PASSWORD},
    )
    wrong_password = auth_client.post(
        LOGIN_URL,
        json={"email": "student@example.edu", "password": "incorrect password"},
    )
    unknown_email = auth_client.post(
        LOGIN_URL,
        json={"email": "unknown@example.edu", "password": "incorrect password"},
    )

    assert success.status_code == 200
    assert success.json()["data"]["user"]["email"] == "student@example.edu"
    assert "refresh_token" not in success.json()["data"]
    assert read_cookie(success, auth_settings.cookie_name)["httponly"]
    assert (
        wrong_password.json()["error"]["code"]
        == unknown_email.json()["error"]["code"]
        == "invalid_credentials"
    )
    assert (
        wrong_password.json()["error"]["message"]
        == unknown_email.json()["error"]["message"]
    )


def test_login_rejects_inactive_account_generically(
    auth_client: TestClient,
    auth_engine: Engine,
) -> None:
    create_auth_user(
        auth_engine,
        password_hash=hash_password(PASSWORD),
        is_active=False,
    )

    response = auth_client.post(
        LOGIN_URL,
        json={"email": "student@example.edu", "password": PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_current_user_requires_valid_active_user_access_token(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_auth_user(auth_engine, password_hash=hash_password(PASSWORD))
    valid_access = create_access_token(user.id, auth_settings)

    valid = auth_client.get(ME_URL, headers={"Authorization": f"Bearer {valid_access}"})
    missing = auth_client.get(ME_URL)
    expired = create_access_token(
        user.id,
        auth_settings,
        now=datetime.now(timezone.utc) - timedelta(minutes=20),
    )
    expired_response = auth_client.get(
        ME_URL,
        headers={"Authorization": f"Bearer {expired}"},
    )
    refresh = create_refresh_token(user.id, auth_settings)
    wrong_type = auth_client.get(
        ME_URL,
        headers={"Authorization": f"Bearer {refresh}"},
    )
    invalid_signature_settings = Settings(
        _env_file=None,
        jwt_secret_key="another-test-key-with-sufficient-entropy-and-length",
        jwt_issuer=auth_settings.jwt_issuer,
        jwt_audience=auth_settings.jwt_audience,
    )
    invalid_signature = create_access_token(user.id, invalid_signature_settings)
    invalid_signature_response = auth_client.get(
        ME_URL,
        headers={"Authorization": f"Bearer {invalid_signature}"},
    )
    missing_user_token = create_access_token(uuid4(), auth_settings)
    missing_user = auth_client.get(
        ME_URL,
        headers={"Authorization": f"Bearer {missing_user_token}"},
    )

    assert valid.status_code == 200
    assert valid.json()["data"]["email"] == user.email
    assert valid.json()["data"]["id"] == str(user.id)
    assert "password_hash" not in valid.json()["data"]
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "authentication_required"
    for response in (
        expired_response,
        wrong_type,
        invalid_signature_response,
        missing_user,
    ):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_token"


def test_current_user_rejects_inactive_account(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user = create_auth_user(
        auth_engine,
        password_hash=hash_password(PASSWORD),
        is_active=False,
    )
    token = create_access_token(user.id, auth_settings)

    response = auth_client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_refresh_rotates_session_and_preserves_absolute_expiry(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    registration = auth_client.post(REGISTER_URL, json=registration_payload())
    old_token = auth_client.cookies.get(auth_settings.cookie_name)
    first_csrf = registration.json()["data"]["csrf_token"]
    old_session_hash = hash_refresh_token(old_token)

    first_refresh = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, first_csrf),
    )
    assert first_refresh.status_code == 200
    first_body = first_refresh.json()["data"]
    first_new_token = auth_client.cookies.get(auth_settings.cookie_name)
    second_csrf = first_body["csrf_token"]
    assert first_new_token != old_token
    assert first_body["csrf_token"] == auth_client.cookies.get(
        auth_settings.csrf_cookie_name
    )
    assert "refresh_token" not in first_body

    second_refresh = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, second_csrf),
    )
    assert second_refresh.status_code == 200
    assert auth_client.cookies.get(auth_settings.cookie_name) != first_new_token

    with Session(auth_engine) as db:
        sessions = list(db.scalars(select(UserSession)).all())
        old_session = next(row for row in sessions if row.refresh_token_hash == old_session_hash)
        first_new_session = db.get(UserSession, old_session.replaced_by_session_id)
        assert first_new_session is not None
        assert old_session.revoked_at is not None
        assert old_session.last_used_at is not None
        assert first_new_session.family_id == old_session.family_id
        assert first_new_session.expires_at == old_session.expires_at
        assert first_new_session.revoked_at is not None
        assert first_new_session.replaced_by_session_id is not None
        assert len({row.family_id for row in sessions}) == 1


def test_refresh_requires_cookie_and_csrf(
    auth_client: TestClient,
    auth_settings: Settings,
) -> None:
    missing_cookie = auth_client.post(REFRESH_URL)
    assert missing_cookie.status_code == 401
    assert missing_cookie.json()["error"]["code"] == "invalid_refresh_session"

    registration = auth_client.post(REGISTER_URL, json=registration_payload())
    missing_header = auth_client.post(REFRESH_URL)
    mismatched_header = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, "not-the-cookie-token"),
    )

    assert registration.status_code == 201
    assert missing_header.status_code == 403
    assert missing_header.json()["error"]["code"] == "csrf_failed"
    assert mismatched_header.status_code == 403
    assert mismatched_header.json()["error"]["code"] == "csrf_failed"


def test_refresh_rejects_expired_and_wrong_type_tokens(
    auth_client: TestClient,
    auth_settings: Settings,
) -> None:
    csrf = "csrf-test-token"
    auth_client.cookies.set(
        auth_settings.csrf_cookie_name,
        csrf,
        path=auth_settings.csrf_cookie_path,
    )
    expired_token = create_refresh_token(
        uuid4(),
        auth_settings,
        now=datetime.now(timezone.utc) - timedelta(days=31),
    )
    auth_client.cookies.set(
        auth_settings.cookie_name,
        expired_token,
        path=auth_settings.cookie_path,
    )
    expired_response = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, csrf),
    )
    access_token = create_access_token(uuid4(), auth_settings)
    auth_client.cookies.set(
        auth_settings.cookie_name,
        access_token,
        path=auth_settings.cookie_path,
    )
    wrong_type_response = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, csrf),
    )

    assert expired_response.status_code == 401
    assert wrong_type_response.status_code == 401
    assert expired_response.json()["error"]["code"] == "invalid_refresh_session"
    assert wrong_type_response.json()["error"]["code"] == "invalid_refresh_session"


def test_replayed_refresh_revokes_family_before_returning_error(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    registration = auth_client.post(REGISTER_URL, json=registration_payload())
    old_token = auth_client.cookies.get(auth_settings.cookie_name)
    first_refresh = auth_client.post(
        REFRESH_URL,
        headers=set_csrf_header(auth_client, registration.json()["data"]["csrf_token"]),
    )
    assert first_refresh.status_code == 200
    csrf = first_refresh.json()["data"]["csrf_token"]
    auth_client.cookies.set(
        auth_settings.cookie_name,
        old_token,
        path=auth_settings.cookie_path,
    )

    replay = auth_client.post(REFRESH_URL, headers=set_csrf_header(auth_client, csrf))

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "invalid_refresh_session"
    with Session(auth_engine) as db:
        sessions = list(db.scalars(select(UserSession)).all())
        assert len(sessions) == 2
        assert all(row.revoked_at is not None for row in sessions)


def test_logout_revokes_session_clears_cookies_and_is_idempotent(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    registration = auth_client.post(REGISTER_URL, json=registration_payload())
    logout = auth_client.post(
        LOGOUT_URL,
        headers=set_csrf_header(auth_client, registration.json()["data"]["csrf_token"]),
    )

    assert logout.status_code == 204
    assert logout.content == b""
    assert any(
        header.startswith(f"{auth_settings.cookie_name}=")
        and "Max-Age=0" in header
        for header in logout.headers.get_list("set-cookie")
    )
    repeated_logout = auth_client.post(LOGOUT_URL)
    assert repeated_logout.status_code == 204

    with Session(auth_engine) as db:
        stored = db.scalar(select(UserSession))
        assert stored is not None
        assert stored.revoked_at is not None


def test_logout_requires_csrf_when_refresh_cookie_is_present(
    auth_client: TestClient,
) -> None:
    auth_client.post(REGISTER_URL, json=registration_payload())

    response = auth_client.post(LOGOUT_URL)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"