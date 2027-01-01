from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from app.config import Settings, get_settings

TokenType = Literal["access", "refresh"]

_password_hasher = PasswordHash.recommended()


class TokenValidationError(ValueError):
    """Raised when a JWT is invalid, expired, or used for the wrong purpose."""


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password, password_hash)
    except (HashVerificationError, UnknownHashError):
        return False


def hash_refresh_token(token: str) -> str:
    if not token:
        raise ValueError("refresh token must not be blank")
    return sha256(token.encode("utf-8")).hexdigest()


def hash_password_reset_token(token: str) -> str:
    if not token:
        raise ValueError("password reset token must not be blank")
    return sha256(token.encode("utf-8")).hexdigest()


def create_access_token(
    subject: UUID | str,
    settings: Settings | None = None,
    *,
    now: datetime | None = None,
) -> str:
    resolved_settings = settings or get_settings()
    return _create_token(
        subject,
        "access",
        timedelta(minutes=resolved_settings.access_token_expire_minutes),
        resolved_settings,
        now,
    )


def create_refresh_token(
    subject: UUID | str,
    settings: Settings | None = None,
    *,
    jti: str | None = None,
    now: datetime | None = None,
    expires_at: datetime | None = None,
) -> str:
    resolved_settings = settings or get_settings()
    return _create_token(
        subject,
        "refresh",
        timedelta(days=resolved_settings.refresh_token_expire_days),
        resolved_settings,
        now,
        jti=jti,
        expires_at=expires_at,
    )


def decode_token(
    token: str,
    expected_type: TokenType,
    settings: Settings | None = None,
) -> dict[str, object]:
    if expected_type not in {"access", "refresh"}:
        raise ValueError("expected_type must be access or refresh")
    if not isinstance(token, str) or not token:
        raise TokenValidationError("Invalid or expired token.")

    resolved_settings = settings or get_settings()
    secret = _signing_secret(resolved_settings)
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[resolved_settings.jwt_algorithm],
            issuer=resolved_settings.jwt_issuer,
            audience=resolved_settings.jwt_audience,
            options={
                "require": ["sub", "jti", "iat", "exp", "type", "iss", "aud"],
            },
        )
    except InvalidTokenError:
        raise TokenValidationError("Invalid or expired token.") from None

    if claims.get("type") != expected_type:
        raise TokenValidationError("Invalid token type.")
    try:
        UUID(str(claims["sub"]))
    except (KeyError, ValueError, TypeError):
        raise TokenValidationError("Invalid token subject.") from None
    if not isinstance(claims.get("jti"), str) or not claims["jti"]:
        raise TokenValidationError("Invalid token identifier.")
    return claims


def _create_token(
    subject: UUID | str,
    token_type: TokenType,
    lifetime: timedelta,
    settings: Settings,
    now: datetime | None,
    *,
    jti: str | None = None,
    expires_at: datetime | None = None,
) -> str:
    try:
        subject_id = str(subject if isinstance(subject, UUID) else UUID(subject))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("subject must be a valid user UUID") from None
    issued_at = now or datetime.now(timezone.utc)
    if issued_at.tzinfo is None or issued_at.utcoffset() is None:
        raise ValueError("token timestamps must be timezone-aware")
    issued_at = issued_at.astimezone(timezone.utc)
    if expires_at is None:
        expiration = issued_at + lifetime
    else:
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("token timestamps must be timezone-aware")
        expiration = expires_at.astimezone(timezone.utc)
        if expiration <= issued_at:
            raise ValueError("token expiration must be in the future")
    token_id = uuid4().hex if jti is None else jti
    if not token_id or len(token_id) > 128:
        raise ValueError("jti must contain between 1 and 128 characters")

    claims = {
        "sub": subject_id,
        "jti": token_id,
        "iat": int(issued_at.timestamp()),
        "exp": int(expiration.timestamp()),
        "type": token_type,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    return jwt.encode(
        claims,
        _signing_secret(settings),
        algorithm=settings.jwt_algorithm,
    )


def _signing_secret(settings: Settings) -> str:
    secret = settings.jwt_secret_key.get_secret_value()
    if (
        len(secret.encode("utf-8")) < 32
        or "CHANGE_ME" in secret.upper()
        or len(set(secret)) < 8
    ):
        raise ValueError("JWT signing secret must be a strong, random secret.")
    return secret