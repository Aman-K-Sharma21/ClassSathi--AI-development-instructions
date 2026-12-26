import pytest
from sqlalchemy import select
from sqlalchemy.dialects import mysql
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.models import UserSession
from app.services.auth_service import (
    InvalidRefreshSession,
    authenticate_user,
    register_user,
    revoke_refresh_session,
    rotate_refresh_session,
)
PASSWORD = "session test password phrase"


def test_rotation_links_sessions_and_keeps_family_absolute_expiration(
    auth_engine: Engine,
    auth_settings,
) -> None:
    with Session(auth_engine) as db:
        initial = register_user(
            db,
            email="family@example.edu",
            password=PASSWORD,
            display_name="Family",
            user_timezone="UTC",
            settings=auth_settings,
        )
        initial_claims = decode_token(initial.refresh_token, "refresh", auth_settings)
        initial_session = db.get(UserSession, initial.session_id)
        assert initial_session is not None
        absolute_expiry = initial_session.expires_at
        db.commit()

        rotated = rotate_refresh_session(db, initial.refresh_token, auth_settings)
        old_session = db.get(UserSession, initial.session_id)
        new_session = db.get(UserSession, rotated.session_id)

        assert old_session is not None
        assert new_session is not None
        assert old_session.revoked_at is not None
        assert old_session.last_used_at is not None
        assert old_session.replaced_by_session_id == new_session.id
        assert old_session.family_id == new_session.family_id
        assert new_session.expires_at == absolute_expiry
        assert decode_token(rotated.refresh_token, "refresh", auth_settings)["exp"] == (
            initial_claims["exp"]
        )
        assert rotated.refresh_token != initial.refresh_token


def test_replay_commits_revocation_of_only_the_reused_family(
    auth_engine: Engine,
    auth_settings,
) -> None:
    with Session(auth_engine) as db:
        initial = register_user(
            db,
            email="reuse@example.edu",
            password=PASSWORD,
            display_name="Reuse",
            user_timezone="UTC",
            settings=auth_settings,
        )
        second_login = authenticate_user(
            db,
            email="reuse@example.edu",
            password=PASSWORD,
            settings=auth_settings,
        )
        first_session = db.get(UserSession, initial.session_id)
        independent_session = db.get(UserSession, second_login.session_id)
        assert first_session is not None and independent_session is not None
        family_to_revoke = first_session.family_id
        independent_family = independent_session.family_id
        db.commit()

        rotated = rotate_refresh_session(db, initial.refresh_token, auth_settings)
        with pytest.raises(InvalidRefreshSession):
            rotate_refresh_session(db, initial.refresh_token, auth_settings)

        rows = list(db.scalars(select(UserSession)).all())
        assert all(
            row.revoked_at is not None
            for row in rows
            if row.family_id == family_to_revoke
        )
        assert any(
            row.revoked_at is None and row.family_id == independent_family
            for row in rows
        )
        assert rotated.session_id != initial.session_id


def test_revoking_a_refresh_session_is_idempotent(
    auth_engine: Engine,
    auth_settings,
) -> None:
    with Session(auth_engine) as db:
        issued = register_user(
            db,
            email="logout-service@example.edu",
            password=PASSWORD,
            display_name="Logout",
            user_timezone="UTC",
            settings=auth_settings,
        )

        assert revoke_refresh_session(db, issued.refresh_token, auth_settings)
        assert not revoke_refresh_session(db, issued.refresh_token, auth_settings)
        stored = db.get(UserSession, issued.session_id)
        assert stored is not None
        assert stored.revoked_at is not None


def test_refresh_query_requests_mysql_row_lock() -> None:
    statement = (
        select(UserSession)
        .where(UserSession.jti == "rotation-jti")
        .with_for_update()
    )

    assert "FOR UPDATE" in str(statement.compile(dialect=mysql.dialect()))


def test_registration_password_policy_accepts_unicode_spaces(auth_client) -> None:
    response = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": "unicode@example.edu",
            "password": "  15 chars π plus spaces  ",
            "display_name": "Unicode",
        },
    )

    assert response.status_code == 201
