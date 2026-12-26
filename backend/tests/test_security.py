from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.database import Base, create_database_engine
from app.models import User, UserSession

TEST_SECRET = "classsathi-unit-test-secret-with-enough-randomness"


@pytest.fixture
def session_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(_env_file=None, database_url="sqlite+pysqlite:///:memory:")
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def token_settings(secret: str = TEST_SECRET) -> Settings:
    return Settings(
        _env_file=None,
        jwt_secret_key=secret,
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        refresh_token_expire_days=30,
        jwt_issuer="classsathi-test",
        jwt_audience="classsathi-test-api",
    )


def test_jwt_settings_defaults_and_secret_representation() -> None:
    settings = token_settings()

    assert settings.jwt_algorithm == "HS256"
    assert settings.access_token_expire_minutes == 15
    assert settings.refresh_token_expire_days == 30
    assert settings.jwt_issuer == "classsathi-test"
    assert TEST_SECRET not in repr(settings)


def test_password_hashing_verification_and_salt() -> None:
    password = "correct-horse-battery-staple"
    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash.startswith("$argon2id$")
    assert first_hash != second_hash
    assert verify_password(password, first_hash)
    assert not verify_password("wrong-password", first_hash)
    assert not verify_password(password, "not-a-valid-hash")


def test_access_and_refresh_tokens_include_required_claims() -> None:
    settings = token_settings()
    user_id = uuid4()
    now = datetime.now(timezone.utc)

    access = create_access_token(user_id, settings, now=now)
    access_claims = decode_token(access, "access", settings)
    refresh = create_refresh_token(user_id, settings, jti="refresh-jti", now=now)
    refresh_claims = decode_token(refresh, "refresh", settings)

    assert access_claims["sub"] == str(user_id)
    assert access_claims["type"] == "access"
    assert access_claims["iss"] == settings.jwt_issuer
    assert access_claims["aud"] == settings.jwt_audience
    assert access_claims["exp"] - access_claims["iat"] == 15 * 60
    assert refresh_claims["type"] == "refresh"
    assert refresh_claims["jti"] == "refresh-jti"
    assert refresh_claims["exp"] - refresh_claims["iat"] == 30 * 24 * 60 * 60
    assert isinstance(UUID(str(access_claims["jti"])), UUID)


def test_expired_wrong_type_and_invalid_signature_tokens_are_rejected() -> None:
    settings = token_settings()
    user_id = uuid4()
    expired = create_access_token(
        user_id,
        settings,
        now=datetime.now(timezone.utc) - timedelta(minutes=20),
    )
    access = create_access_token(user_id, settings)
    refresh = create_refresh_token(user_id, settings)
    signed_with_other_key = create_access_token(
        user_id,
        token_settings("another-unit-test-secret-with-enough-randomness"),
    )

    with pytest.raises(TokenValidationError, match="Invalid or expired"):
        decode_token(expired, "access", settings)
    with pytest.raises(TokenValidationError, match="token type"):
        decode_token(access, "refresh", settings)
    with pytest.raises(TokenValidationError, match="token type"):
        decode_token(refresh, "access", settings)
    with pytest.raises(TokenValidationError, match="Invalid or expired"):
        decode_token(signed_with_other_key, "access", settings)


def test_token_issuance_requires_a_strong_signing_secret() -> None:
    settings = token_settings("CHANGE_ME_TO_A_LONG_RANDOM_SECRET")

    with pytest.raises(ValueError, match="strong, random"):
        create_access_token(uuid4(), settings)


def test_refresh_token_hash_does_not_store_raw_token() -> None:
    token = "opaque-refresh-token"
    token_hash = hash_refresh_token(token)

    assert token_hash != token
    assert len(token_hash) == 64
    assert hash_refresh_token(token) == token_hash


def test_user_session_rotation_relationship_and_utc_fields(
    session_engine: Engine,
) -> None:
    now = datetime.now(timezone.utc)
    raw_refresh_token = "never-store-this-token"
    with Session(session_engine) as session:
        user = User(
            email="session@example.com",
            password_hash="argon2-test-hash",
            display_name="Student",
        )
        old_session = UserSession(
            family_id=uuid4(),
            jti="old-jti",
            refresh_token_hash=hash_refresh_token(raw_refresh_token),
            expires_at=now + timedelta(days=30),
            last_used_at=now,
            revoked_at=now,
        )
        new_session = UserSession(
            family_id=old_session.family_id,
            jti="new-jti",
            refresh_token_hash=hash_refresh_token("new-refresh-token"),
            expires_at=now + timedelta(days=30),
        )
        old_session.replaced_by_session = new_session
        user.sessions.extend([old_session, new_session])
        session.add(user)
        session.commit()
        session.expire_all()

        saved_user = session.get(User, user.id)
        saved_old_session = session.get(UserSession, old_session.id)
        assert saved_user is not None
        assert saved_old_session is not None
        assert saved_old_session.user is saved_user
        assert saved_old_session.replaced_by_session is not None
        assert saved_old_session.replaced_by_session.jti == "new-jti"
        assert saved_old_session.revoked_at is not None
        assert saved_old_session.last_used_at is not None
        assert saved_old_session.expires_at.utcoffset() == timedelta(0)
        assert saved_old_session.refresh_token_hash != raw_refresh_token
        assert saved_old_session.refresh_token_hash == hash_refresh_token(
            raw_refresh_token
        )


def test_user_session_foreign_key_and_unique_constraints(
    session_engine: Engine,
) -> None:
    with Session(session_engine) as session:
        orphan = UserSession(
            user_id=uuid4(),
            family_id=uuid4(),
            jti="orphan-jti",
            refresh_token_hash=hash_refresh_token("orphan-token"),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        session.add(orphan)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        user = User(
            email="unique-session@example.com",
            password_hash="argon2-test-hash",
            display_name="Student",
        )
        session.add(user)
        session.flush()
        session.add_all(
            [
                UserSession(
                    user_id=user.id,
                    family_id=uuid4(),
                    jti="duplicate-jti",
                    refresh_token_hash=hash_refresh_token("first-token"),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
                UserSession(
                    user_id=user.id,
                    family_id=uuid4(),
                    jti="duplicate-jti",
                    refresh_token_hash=hash_refresh_token("second-token"),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
            ]
        )
        with pytest.raises(IntegrityError):
            session.flush()
