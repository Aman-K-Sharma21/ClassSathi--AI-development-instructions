from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from hmac import compare_digest
import secrets
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.rate_limit import (
    enforce_login_account_limit,
    get_client_ip,
)
from app.core.security import (
    TokenValidationError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import User, UserSession


class EmailAlreadyRegistered(Exception):
    pass


class InvalidCredentials(Exception):
    pass


class InvalidRefreshSession(Exception):
    pass


class RegistrationPersistenceError(Exception):
    pass


@dataclass(frozen=True)
class IssuedSession:
    user: User
    session_id: UUID
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    access_expires_in: int
    refresh_expires_at: datetime


def get_active_user(db: Session, user_id: UUID) -> User | None:
    user = db.get(User, user_id)
    return user if user is not None and user.is_active else None


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return hash_password(secrets.token_urlsafe(32))


def register_user(
    db: Session,
    *,
    email: str,
    password: str,
    display_name: str,
    user_timezone: str,
    settings: Settings,
) -> IssuedSession:
    normalized_email = email.strip().lower()
    password_hash = hash_password(password)
    user = User(
        email=normalized_email,
        password_hash=password_hash,
        display_name=display_name,
        timezone=user_timezone,
    )

    try:
        db.add(user)
        db.flush()
        issued = _issue_session(db, user, settings)
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(User.id).where(User.email == normalized_email)):
            raise EmailAlreadyRegistered from None
        raise RegistrationPersistenceError from None
    return issued


def authenticate_user(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
) -> IssuedSession:
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    candidate_hash = (
        user.password_hash if user is not None else _dummy_password_hash()
    )
    password_matches = verify_password(password, candidate_hash)
    if user is None or not password_matches or not user.is_active:
        raise InvalidCredentials
    issued = _issue_session(db, user, settings)
    db.commit()
    return issued


def rotate_refresh_session(
    db: Session,
    refresh_token: str,
    settings: Settings,
) -> IssuedSession:
    try:
        claims = decode_token(refresh_token, "refresh", settings)
        user_id = UUID(str(claims["sub"]))
        jti = str(claims["jti"])
    except TokenValidationError:
        raise InvalidRefreshSession from None

    now = datetime.now(timezone.utc)
    presented_hash = hash_refresh_token(refresh_token)
    replay_detected = False
    account_inactive = False
    issued: IssuedSession | None = None

    with db.begin():
        current = db.scalar(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.jti == jti)
            .with_for_update()
        )
        if current is None or not compare_digest(
            current.refresh_token_hash,
            presented_hash,
        ):
            raise InvalidRefreshSession

        if current.revoked_at is not None or current.replaced_by_session_id is not None:
            current.last_used_at = now
            _revoke_session_family(db, user_id, current.family_id, now)
            replay_detected = True
        elif current.expires_at <= now:
            raise InvalidRefreshSession
        else:
            user = db.get(User, user_id)
            if user is None or not user.is_active:
                _revoke_session_family(db, user_id, current.family_id, now)
                account_inactive = True
            else:
                issued = _issue_session(
                    db,
                    user,
                    settings,
                    family_id=current.family_id,
                    expires_at=current.expires_at,
                )
                current.last_used_at = now
                current.revoked_at = now
                current.replaced_by_session_id = issued.session_id

    if replay_detected or account_inactive or issued is None:
        raise InvalidRefreshSession
    return issued


def reject_duplicate_refresh_tokens(
    db: Session,
    tokens: list[str],
    settings: Settings,
) -> None:
    """Reject ambiguous duplicate refresh cookies and revoke their families.

    Browsers normally send one refresh cookie per request. If a request
    carries more than one distinct value (cookie tossing or a stale cookie),
    the session families referenced by those values are revoked so a replayed
    token cannot be used.
    """
    now = datetime.now(timezone.utc)
    for token in tokens:
        try:
            claims = decode_token(token, "refresh", settings)
            user_id = UUID(str(claims["sub"]))
            jti = str(claims["jti"])
        except TokenValidationError:
            continue
        with db.begin():
            current = db.scalar(
                select(UserSession)
                .where(UserSession.user_id == user_id, UserSession.jti == jti)
                .with_for_update()
            )
            if current is not None:
                _revoke_session_family(db, user_id, current.family_id, now)
    raise InvalidRefreshSession


def revoke_refresh_session(
    db: Session,
    refresh_token: str,
    settings: Settings,
) -> bool:
    try:
        claims = decode_token(refresh_token, "refresh", settings)
        user_id = UUID(str(claims["sub"]))
        jti = str(claims["jti"])
    except TokenValidationError:
        return False

    now = datetime.now(timezone.utc)
    presented_hash = hash_refresh_token(refresh_token)
    with db.begin():
        current = db.scalar(
            select(UserSession)
            .where(UserSession.user_id == user_id, UserSession.jti == jti)
            .with_for_update()
        )
        if (
            current is None
            or not compare_digest(current.refresh_token_hash, presented_hash)
            or current.revoked_at is not None
        ):
            return False
        current.revoked_at = now
        current.last_used_at = now
    return True


def _issue_session(
    db: Session,
    user: User,
    settings: Settings,
    *,
    family_id: UUID | None = None,
    expires_at: datetime | None = None,
) -> IssuedSession:
    now = datetime.now(timezone.utc)
    session_id = uuid4()
    token_jti = uuid4().hex
    refresh_token = create_refresh_token(
        user.id,
        settings,
        jti=token_jti,
        now=now,
        expires_at=expires_at,
    )
    claims = decode_token(refresh_token, "refresh", settings)
    refresh_expires_at = datetime.fromtimestamp(int(claims["exp"]), timezone.utc)
    user_session = UserSession(
        id=session_id,
        user_id=user.id,
        family_id=family_id if family_id is not None else uuid4(),
        jti=token_jti,
        refresh_token_hash=hash_refresh_token(refresh_token),
        expires_at=refresh_expires_at,
        created_at=now,
    )
    db.add(user_session)
    db.flush()

    return IssuedSession(
        user=user,
        session_id=session_id,
        access_token=create_access_token(user.id, settings, now=now),
        refresh_token=refresh_token,
        access_expires_in=settings.access_token_expire_minutes * 60,
        refresh_expires_at=refresh_expires_at,
    )


def _revoke_session_family(
    db: Session,
    user_id: UUID,
    family_id: UUID,
    revoked_at: datetime,
) -> None:
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.family_id == family_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
    )
