from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
from threading import Barrier, Thread
from urllib.parse import unquote
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import create_engine, event, func, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.dependencies import get_email_provider
from app.core.security import hash_password, verify_password
from app.database import create_database_engine, get_db
from app.main import create_app
from app.models import PasswordResetToken, User, UserSession
from app.services.email_service import (
    EmailDeliveryError,
    EmailMessage,
    FileEmailProvider,
    get_email_provider as create_email_provider,
)
from app.services.password_reset_service import (
    InvalidPasswordResetToken,
    PasswordResetPersistenceError,
    confirm_password_reset,
    request_password_reset,
)

RESET_REQUEST_URL = "/api/v1/auth/password-reset/request"
RESET_CONFIRM_URL = "/api/v1/auth/password-reset/confirm"
LOGIN_URL = "/api/v1/auth/login"
REFRESH_URL = "/api/v1/auth/refresh"
ME_URL = "/api/v1/auth/me"
PASSWORD = "initial password phrase with Unicode π 🚀"
NEW_PASSWORD = "brand new password phrase with Unicode Ω 🔒"


class FakeEmailProvider:
    def __init__(self) -> None:
        self.messages: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.messages.append(message)


class FailingEmailProvider:
    def send(self, message: EmailMessage) -> None:
        del message
        raise EmailDeliveryError


def create_user(
    engine: Engine,
    *,
    email: str = "student@example.edu",
    password: str = PASSWORD,
    is_active: bool = True,
) -> User:
    user = User(
        email=email,
        password_hash=hash_password(password),
        display_name="Student",
        is_active=is_active,
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def token_from_message(message: EmailMessage) -> str:
    match = re.search(r"reset-password\?token=([A-Za-z0-9_%\-]+)", message.body)
    assert match is not None
    return unquote(match.group(1))


@pytest.fixture
def email_outbox(auth_client: TestClient) -> Generator[FakeEmailProvider, None, None]:
    provider = FakeEmailProvider()
    auth_client.app.dependency_overrides[get_email_provider] = lambda: provider
    try:
        yield provider
    finally:
        auth_client.app.dependency_overrides.pop(get_email_provider, None)


def request_reset(
    client: TestClient,
    email: str,
    provider: FakeEmailProvider | None = None,
) -> tuple[str, int]:
    before = len(provider.messages) if provider is not None else 0
    response = client.post(RESET_REQUEST_URL, json={"email": email})
    token = ""
    if provider is not None and len(provider.messages) > before:
        token = token_from_message(provider.messages[-1])
    return token, response.status_code


def confirm_reset(
    client: TestClient,
    token: str,
    new_password: str = NEW_PASSWORD,
):
    return client.post(
        RESET_CONFIRM_URL,
        json={"token": token, "new_password": new_password},
    )


def login(client: TestClient, email: str, password: str):
    return client.post(LOGIN_URL, json={"email": email, "password": password})


# ----------------------------------------------------------------------
# Recovery request behaviour


def test_recovery_request_for_existing_account_sends_email(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="known@example.edu")

    token, status = request_reset(auth_client, "known@example.edu", email_outbox)

    assert status == 202
    assert len(email_outbox.messages) == 1
    message = email_outbox.messages[0]
    assert message.recipient == "known@example.edu"
    assert token
    assert token not in message.body.split("reset-password?token=", 1)[0]
    assert token in message.body
    with Session(auth_engine) as db:
        rows = list(db.scalars(select(PasswordResetToken)))
    assert len(rows) == 1
    assert rows[0].token_hash != token
    assert len(rows[0].token_hash) == 64
    assert rows[0].used_at is None
    assert rows[0].revoked_at is None
    assert rows[0].expires_at > rows[0].created_at


def test_unknown_inactive_and_existing_accounts_get_identical_responses(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="known@example.edu")
    create_user(auth_engine, email="inactive@example.edu", is_active=False)

    existing = auth_client.post(
        RESET_REQUEST_URL, json={"email": "known@example.edu"}
    )
    unknown = auth_client.post(
        RESET_REQUEST_URL, json={"email": "unknown@example.edu"}
    )
    inactive = auth_client.post(
        RESET_REQUEST_URL, json={"email": "inactive@example.edu"}
    )

    assert existing.status_code == unknown.status_code == inactive.status_code == 202
    assert existing.json() == unknown.json() == inactive.json()
    assert len(email_outbox.messages) == 1
    assert email_outbox.messages[0].recipient == "known@example.edu"
    for response in (existing, unknown, inactive):
        assert "token" not in response.text.lower()
        assert "reset-password" not in response.text
        assert "known@example.edu" not in response.text
        assert "unknown@example.edu" not in response.text
    with Session(auth_engine) as db:
        assert db.scalar(select(func.count()).select_from(PasswordResetToken)) == 1


def test_new_request_revokes_previous_unused_token(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="repeat@example.edu")

    first_token, first_status = request_reset(
        auth_client, "repeat@example.edu", email_outbox
    )
    second_token, second_status = request_reset(
        auth_client, "repeat@example.edu", email_outbox
    )

    assert first_status == second_status == 202
    assert first_token != second_token
    with Session(auth_engine) as db:
        rows = list(
            db.scalars(select(PasswordResetToken).order_by(PasswordResetToken.created_at))
        )
    assert len(rows) == 2
    assert rows[0].revoked_at is not None
    assert rows[1].revoked_at is None
    assert rows[1].used_at is None

    rejected = confirm_reset(auth_client, first_token)
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "invalid_or_expired_reset_token"
    accepted = confirm_reset(auth_client, second_token)
    assert accepted.status_code == 200


# ----------------------------------------------------------------------
# Token validation, expiry, single use and reset effects


def test_successful_reset_changes_password_revokes_sessions_and_blocks_replay(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    user = create_user(auth_engine, email="reset@example.edu")
    login_response = login(auth_client, "reset@example.edu", PASSWORD)
    assert login_response.status_code == 200
    csrf_token = login_response.json()["data"]["csrf_token"]

    token, status = request_reset(auth_client, "reset@example.edu", email_outbox)
    assert status == 202
    confirmed = confirm_reset(auth_client, token)
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["message"].startswith("Your password has been reset")
    assert confirmed.json()["data"] == {
        "message": "Your password has been reset. Sign in again with your new password."
    }
    assert token not in confirmed.text
    assert NEW_PASSWORD not in confirmed.text
    cleared_cookies = " ".join(confirmed.headers.get_list("set-cookie")).lower()
    assert "max-age=0" in cleared_cookies

    with Session(auth_engine) as db:
        updated = db.get(User, user.id)
        assert updated is not None
        assert verify_password(NEW_PASSWORD, updated.password_hash)
        assert not verify_password(PASSWORD, updated.password_hash)
        reset_row = db.scalar(select(PasswordResetToken))
        assert reset_row is not None and reset_row.used_at is not None
        sessions = list(db.scalars(select(UserSession)))
        assert sessions and all(row.revoked_at is not None for row in sessions)

    refresh_attempt = auth_client.post(
        REFRESH_URL, headers={"X-CSRF-Token": csrf_token}
    )
    assert refresh_attempt.status_code == 401
    assert refresh_attempt.json()["error"]["code"] == "invalid_refresh_session"

    reused = confirm_reset(auth_client, token, "another new password phrase 12345")
    assert reused.status_code == 400
    assert reused.json()["error"]["code"] == "invalid_or_expired_reset_token"
    with Session(auth_engine) as db:
        unchanged = db.get(User, user.id)
        assert unchanged is not None
        assert verify_password(NEW_PASSWORD, unchanged.password_hash)

    assert login(auth_client, "reset@example.edu", PASSWORD).status_code == 401
    assert login(auth_client, "reset@example.edu", NEW_PASSWORD).status_code == 200


def test_expired_invalid_and_reused_tokens_return_same_safe_error(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="expiry@example.edu")
    token, _ = request_reset(auth_client, "expiry@example.edu", email_outbox)

    expired = confirm_reset(auth_client, token)
    assert expired.status_code == 200

    second_token, _ = request_reset(auth_client, "expiry@example.edu", email_outbox)
    now = datetime.now(timezone.utc)
    with Session(auth_engine) as db:
        db.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.used_at.is_(None))
            .values(
                created_at=now - timedelta(hours=2),
                expires_at=now - timedelta(hours=1),
            )
        )
        db.commit()

    expired_response = confirm_reset(auth_client, second_token)
    invalid_response = confirm_reset(auth_client, "not-a-real-token-" + "x" * 40)
    reused_response = confirm_reset(auth_client, token)

    for response in (expired_response, invalid_response, reused_response):
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_or_expired_reset_token"
        assert response.json()["error"]["message"] == (
            "The password reset token is invalid or expired."
        )
        assert second_token not in response.text
        assert token not in response.text
    assert (
        expired_response.json()["error"]["message"]
        == invalid_response.json()["error"]["message"]
        == reused_response.json()["error"]["message"]
    )


def test_concurrent_reset_attempts_allow_only_one_success(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'recovery.sqlite').as_posix()}",
        audio_upload_dir=tmp_path / "audio-uploads",
        jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        jwt_issuer="classsathi-test",
        jwt_audience="classsathi-test-api",
    )
    engine = create_database_engine(settings)
    from app.database import Base

    Base.metadata.create_all(engine)
    try:
        user = create_user(engine, email="race@example.edu")
        provider = FakeEmailProvider()
        application = create_app(settings)

        def override_get_db() -> Generator[Session, None, None]:
            with Session(engine) as db:
                yield db

        application.dependency_overrides[get_db] = override_get_db
        application.dependency_overrides[get_settings] = lambda: settings
        application.dependency_overrides[get_email_provider] = lambda: provider
        with TestClient(application) as client:
            login_response = client.post(
                LOGIN_URL,
                json={"email": "race@example.edu", "password": PASSWORD},
            )
            assert login_response.status_code == 200
            token, status = request_reset(client, "race@example.edu", provider)
            assert status == 202

        barrier = Barrier(3)
        outcomes: list[object] = []
        passwords = ["concurrent password one 111", "concurrent password two 222", "concurrent password three 33"]

        def attempt(password: str) -> None:
            try:
                with Session(engine) as db:
                    barrier.wait(timeout=5)
                    confirm_password_reset(
                        db,
                        token=token,
                        new_password=password,
                        settings=settings,
                    )
                outcomes.append(password)
            except BaseException as error:  # pragma: no cover - asserted below
                outcomes.append(error)

        threads = [Thread(target=attempt, args=(pw,)) for pw in passwords]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads)

        successes = [item for item in outcomes if isinstance(item, str)]
        failures = [item for item in outcomes if isinstance(item, InvalidPasswordResetToken)]
        assert len(successes) == 1
        assert len(failures) == 2

        with Session(engine) as db:
            updated = db.get(User, user.id)
            assert updated is not None
            assert verify_password(successes[0], updated.password_hash)
            reset_row = db.scalar(select(PasswordResetToken))
            assert reset_row is not None and reset_row.used_at is not None
            sessions = list(db.scalars(select(UserSession)))
            assert sessions and all(row.revoked_at is not None for row in sessions)
    finally:
        engine.dispose()


# ----------------------------------------------------------------------
# Rate limiting, delivery failures, logging and privacy


def make_client(
    tmp_path: Path,
    **overrides: object,
) -> tuple[TestClient, Engine, FakeEmailProvider]:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "database_url": "sqlite+pysqlite:///:memory:",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": "auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
    }
    values.update(overrides)
    settings = Settings(**values)
    engine = create_database_engine(settings)
    from app.database import Base

    Base.metadata.create_all(engine)
    provider = FakeEmailProvider()
    application = create_app(settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: settings
    application.dependency_overrides[get_email_provider] = lambda: provider
    client = TestClient(application)
    return client, engine, provider


def test_recovery_endpoints_are_rate_limited(tmp_path: Path) -> None:
    client, engine, provider = make_client(
        tmp_path,
        rate_limit_password_reset_request_limit=10,
        rate_limit_password_reset_account_limit=1,
        rate_limit_password_reset_confirm_limit=2,
    )
    try:
        create_user(engine, email="limited@example.edu")
        with client:
            first = client.post(RESET_REQUEST_URL, json={"email": "limited@example.edu"})
            assert first.status_code == 202
            second = client.post(RESET_REQUEST_URL, json={"email": "limited@example.edu"})
            assert second.status_code == 429
            assert second.json()["error"]["code"] == "rate_limited"
            unknown = client.post(RESET_REQUEST_URL, json={"email": "other@example.edu"})
            assert unknown.status_code == 202
            assert len(provider.messages) == 1

            bad_token = "invalid-token-value-1234567890"
            for _ in range(2):
                response = client.post(
                    RESET_CONFIRM_URL,
                    json={"token": bad_token, "new_password": NEW_PASSWORD},
                )
                assert response.status_code == 400
            limited = client.post(
                RESET_CONFIRM_URL,
                json={"token": bad_token, "new_password": NEW_PASSWORD},
            )
            assert limited.status_code == 429
            assert limited.json()["error"]["code"] == "rate_limited"
    finally:
        with Session(engine) as db:
            pass
        engine.dispose()


def test_unconfigured_email_delivery_returns_503_without_revealing_account(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="known@example.edu")
    auth_client.app.dependency_overrides[get_email_provider] = lambda: None

    existing = auth_client.post(
        RESET_REQUEST_URL, json={"email": "known@example.edu"}
    )
    unknown = auth_client.post(
        RESET_REQUEST_URL, json={"email": "unknown@example.edu"}
    )

    assert existing.status_code == unknown.status_code == 503
    assert existing.json()["error"]["code"] == "email_delivery_unavailable"
    assert unknown.json()["error"]["code"] == "email_delivery_unavailable"
    assert existing.json()["error"]["message"] == unknown.json()["error"]["message"]
    assert len(email_outbox.messages) == 0
    with Session(auth_engine) as db:
        assert db.scalar(select(func.count()).select_from(PasswordResetToken)) == 0


def test_delivery_runs_after_commit_without_open_transaction(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'ordering.sqlite').as_posix()}",
        audio_upload_dir=tmp_path / "audio-uploads",
        jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        jwt_issuer="classsathi-test",
        jwt_audience="classsathi-test-api",
    )
    engine = create_database_engine(settings)
    from app.database import Base

    Base.metadata.create_all(engine)
    try:
        create_user(engine, email="ordering@example.edu")
        observed: list[tuple[bool, int]] = []

        class InspectingProvider:
            def send(self, message: EmailMessage) -> None:
                del message
                with Session(engine) as other:
                    committed = other.scalar(
                        select(func.count()).select_from(PasswordResetToken)
                    )
                observed.append((db.in_transaction(), int(committed or 0)))

        with Session(engine) as db:
            request_password_reset(
                db,
                email="ordering@example.edu",
                settings=settings,
                email_provider=InspectingProvider(),
            )
        assert observed == [(False, 1)]
    finally:
        engine.dispose()


def test_commit_failure_does_not_send_reset_email(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'commit-failure.sqlite').as_posix()}",
        audio_upload_dir=tmp_path / "audio-uploads",
        jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        jwt_issuer="classsathi-test",
        jwt_audience="classsathi-test-api",
    )
    engine = create_database_engine(settings)
    from app.database import Base

    Base.metadata.create_all(engine)
    try:
        create_user(engine, email="commitfail@example.edu")
        provider = FakeEmailProvider()

        def fail_commit(session: Session) -> None:
            del session
            raise OperationalError("commit failed", {}, Exception("forced"))

        with Session(engine) as db:
            event.listen(db, "before_commit", fail_commit)
            try:
                with pytest.raises(PasswordResetPersistenceError):
                    request_password_reset(
                        db,
                        email="commitfail@example.edu",
                        settings=settings,
                        email_provider=provider,
                    )
            finally:
                event.remove(db, "before_commit", fail_commit)

        assert provider.messages == []
        with Session(engine) as db:
            assert (
                db.scalar(select(func.count()).select_from(PasswordResetToken))
                == 0
            )
    finally:
        engine.dispose()


def test_delivery_failure_is_indistinguishable_and_revokes_new_token(
    auth_client: TestClient,
    auth_engine: Engine,
) -> None:
    create_user(auth_engine, email="delivery@example.edu")
    create_user(auth_engine, email="inactive@example.edu", is_active=False)
    failing = FailingEmailProvider()
    auth_client.app.dependency_overrides[get_email_provider] = lambda: failing

    existing = auth_client.post(
        RESET_REQUEST_URL, json={"email": "delivery@example.edu"}
    )
    unknown = auth_client.post(
        RESET_REQUEST_URL, json={"email": "unknown@example.edu"}
    )
    inactive = auth_client.post(
        RESET_REQUEST_URL, json={"email": "inactive@example.edu"}
    )

    assert existing.status_code == unknown.status_code == inactive.status_code == 202
    assert existing.json() == unknown.json() == inactive.json()
    for response in (existing, unknown, inactive):
        assert "token" not in response.text.lower()
        assert "delivery@example.edu" not in response.text
        assert "unknown@example.edu" not in response.text
        assert "inactive@example.edu" not in response.text
    with Session(auth_engine) as db:
        rows = list(db.scalars(select(PasswordResetToken)))
    assert len(rows) == 1
    assert rows[0].revoked_at is not None
    assert rows[0].used_at is None


def test_failed_delivery_revokes_previous_token_and_retry_succeeds(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
) -> None:
    create_user(auth_engine, email="retry@example.edu")
    first_token, first_status = request_reset(
        auth_client, "retry@example.edu", email_outbox
    )
    assert first_status == 202
    assert first_token

    failing = FailingEmailProvider()
    auth_client.app.dependency_overrides[get_email_provider] = lambda: failing
    failed = auth_client.post(
        RESET_REQUEST_URL, json={"email": "retry@example.edu"}
    )
    assert failed.status_code == 202
    assert first_token not in failed.text
    rejected = confirm_reset(auth_client, first_token)
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "invalid_or_expired_reset_token"
    with Session(auth_engine) as db:
        rows = list(db.scalars(select(PasswordResetToken)))
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)
    assert all(row.used_at is None for row in rows)

    auth_client.app.dependency_overrides[get_email_provider] = lambda: email_outbox
    retry_token, retry_status = request_reset(
        auth_client, "retry@example.edu", email_outbox
    )
    assert retry_status == 202
    assert retry_token and retry_token != first_token
    assert confirm_reset(auth_client, retry_token).status_code == 200
    with Session(auth_engine) as db:
        active = list(
            db.scalars(
                select(PasswordResetToken).where(
                    PasswordResetToken.used_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
            )
        )
    assert active == []


def test_passwords_tokens_and_emails_are_not_logged_or_echoed(
    auth_client: TestClient,
    auth_engine: Engine,
    email_outbox: FakeEmailProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    create_user(auth_engine, email="privacy@example.edu")
    with caplog.at_level("DEBUG"):
        token, status = request_reset(
            auth_client, "privacy@example.edu", email_outbox
        )
        assert status == 202

        short_password = "too-short"
        invalid = auth_client.post(
            RESET_CONFIRM_URL,
            json={"token": token, "new_password": short_password},
        )
        assert invalid.status_code == 422
        assert short_password not in invalid.text
        assert token not in invalid.text
        assert token not in caplog.text
        assert short_password not in caplog.text

        rejected = confirm_reset(auth_client, "bad-token-" + "z" * 40)
        assert rejected.status_code == 400
        assert "bad-token-" not in rejected.text

        success = confirm_reset(auth_client, token)
        assert success.status_code == 200
        assert NEW_PASSWORD not in success.text
        assert token not in success.text
    assert token not in caplog.text
    assert NEW_PASSWORD not in caplog.text
    assert PASSWORD not in caplog.text
    assert "privacy@example.edu" not in caplog.text

    with Session(auth_engine) as db:
        user = db.scalar(select(User).where(User.email == "privacy@example.edu"))
        assert user is not None
    assert user.password_hash not in caplog.text


# ----------------------------------------------------------------------
# Configuration and email backend


def test_recovery_and_email_configuration(tmp_path: Path) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.password_reset_token_expire_minutes == 30
    assert defaults.email_backend == "unconfigured"
    assert defaults.password_reset_url_base.startswith("https://")
    assert create_email_provider(defaults) is None

    for invalid in (4, 121):
        with pytest.raises(ValidationError):
            Settings(
                _env_file=None,
                password_reset_token_expire_minutes=invalid,
            )
    with pytest.raises(ValidationError, match="email_smtp_host"):
        Settings(_env_file=None, email_backend="smtp")
    with pytest.raises(ValidationError, match="configured email backend"):
        Settings(
            _env_file=None,
            environment="production",
            debug=False,
            cookie_secure=True,
            cors_allow_origins=["https://classsathi.example"],
            rate_limit_hmac_secret="k" * 48,
            audio_upload_dir=tmp_path / "private-audio",
            jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
            email_backend="file",
        )
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(
            _env_file=None,
            environment="production",
            debug=False,
            cookie_secure=True,
            cors_allow_origins=["https://classsathi.example"],
            rate_limit_hmac_secret="k" * 48,
            audio_upload_dir=tmp_path / "private-audio",
            jwt_secret_key="auth-test-secret-that-is-long-enough-and-not-a-placeholder",
            email_backend="smtp",
            email_smtp_host="smtp.example.com",
            email_smtp_starttls=True,
            email_from_address="no-reply@example.com",
            password_reset_url_base="http://classsathi.example/reset-password",
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            password_reset_url_base="http://localhost:5173/reset?token=preset",
        )


def test_file_email_backend_writes_private_outbox_file(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        email_backend="file",
        email_outbox_dir=tmp_path / "outbox",
    )
    provider = create_email_provider(settings)
    assert isinstance(provider, FileEmailProvider)
    provider.send(
        EmailMessage(
            recipient="dev@example.edu",
            subject="Reset your ClassSathi password",
            body="Use the single-use link.",
        )
    )
    files = list((tmp_path / "outbox").glob("*.eml"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert "To: dev@example.edu" in content
    assert "Use the single-use link." in content
    if os.name != "nt":
        assert (tmp_path / "outbox").stat().st_mode & 0o777 == 0o700
        assert files[0].stat().st_mode & 0o777 == 0o600
