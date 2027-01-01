"""FastAPI dependency that enforces API and authentication rate limits."""

from dataclasses import dataclass
import math
import re
import time

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.exceptions import APIError
from app.database import get_db
from app.models.types import utc_now
from app.services.rate_limit_service import (
    RateLimitStorageUnavailable,
    cleanup_expired_buckets,
    consume_limit,
    get_client_ip,
    hash_identifier,
    reset_bucket,
)

_UUID = (
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_RESOURCE_INTENSIVE_PATTERNS = (
    re.compile(rf"^/lectures/{_UUID}/notes/generate$"),
    re.compile(rf"^/lectures/{_UUID}/flashcards/generate$"),
    re.compile(rf"^/lectures/{_UUID}/quizzes/generate$"),
    re.compile(rf"^/lectures/{_UUID}/processing/retry$"),
    re.compile(rf"^/tutor/conversations/{_UUID}/messages$"),
    re.compile(r"^/learning/gaps/detect$"),
    re.compile(r"^/revision/plans/generate$"),
)


@dataclass(frozen=True)
class _Policy:
    name: str
    limit: int
    window_seconds: int


def _policy_for(method: str, path: str, settings: Settings, prefix: str) -> _Policy | None:
    if method == "OPTIONS":
        return None
    if not path.startswith(prefix):
        return None
    relative = path[len(prefix):] or "/"

    if method == "POST" and relative == "/auth/login":
        return _Policy(
            "auth_login_ip",
            settings.rate_limit_login_ip_limit,
            settings.rate_limit_login_ip_window_seconds,
        )
    if method == "POST" and relative == "/auth/register":
        return _Policy(
            "auth_register",
            settings.rate_limit_register_limit,
            settings.rate_limit_register_window_seconds,
        )
    if method == "POST" and relative == "/auth/refresh":
        return _Policy(
            "auth_refresh",
            settings.rate_limit_refresh_limit,
            settings.rate_limit_refresh_window_seconds,
        )
    if method == "POST" and relative == "/auth/logout":
        return _Policy(
            "auth_logout",
            settings.rate_limit_logout_limit,
            settings.rate_limit_logout_window_seconds,
        )
    if method == "POST" and relative == "/auth/password-reset/request":
        return _Policy(
            "auth_password_reset_request",
            settings.rate_limit_password_reset_request_limit,
            settings.rate_limit_password_reset_request_window_seconds,
        )
    if method == "POST" and relative == "/auth/password-reset/confirm":
        return _Policy(
            "auth_password_reset_confirm",
            settings.rate_limit_password_reset_confirm_limit,
            settings.rate_limit_password_reset_confirm_window_seconds,
        )
    if method == "GET" and relative == "/auth/me":
        return _Policy(
            "auth_me",
            settings.rate_limit_auth_me_limit,
            settings.rate_limit_auth_me_window_seconds,
        )
    if method == "GET" and re.fullmatch(rf"/lectures/{_UUID}/processing", relative):
        return _Policy(
            "processing_poll",
            settings.rate_limit_processing_poll_limit,
            settings.rate_limit_processing_poll_window_seconds,
        )
    if method == "POST" and re.fullmatch(rf"/lectures/{_UUID}/audio", relative):
        return _Policy(
            "audio_upload",
            settings.rate_limit_audio_upload_limit,
            settings.rate_limit_audio_upload_window_seconds,
        )
    if method == "POST" and any(pattern.match(relative) for pattern in _RESOURCE_INTENSIVE_PATTERNS):
        return _Policy(
            "resource_intensive",
            settings.rate_limit_resource_limit,
            settings.rate_limit_resource_window_seconds,
        )
    return _Policy(
        "general_api",
        settings.rate_limit_general_limit,
        settings.rate_limit_general_window_seconds,
    )


def _rate_limited(retry_after_seconds: int, message: str = "Too many requests. Please try again later.") -> APIError:
    return APIError(
        429,
        "rate_limited",
        message,
        headers={"Retry-After": str(max(1, math.ceil(retry_after_seconds)))},
    )


def _storage_unavailable() -> APIError:
    return APIError(
        503,
        "rate_limit_unavailable",
        "Rate limiting is temporarily unavailable. Please try again shortly.",
        headers={"Retry-After": "5"},
    )


def _consume_and_check(
    db: Session,
    *,
    bucket_key: str,
    policy: _Policy,
    message: str | None = None,
) -> None:
    try:
        decision = consume_limit(
            db,
            bucket_key=bucket_key,
            limit=policy.limit,
            window_seconds=policy.window_seconds,
        )
    except RateLimitStorageUnavailable:
        raise _storage_unavailable() from None
    if not decision.allowed:
        raise _rate_limited(decision.retry_after_seconds, message or "Too many requests. Please try again later.")


def _maybe_cleanup(request: Request, db: Session, settings: Settings) -> None:
    now_monotonic = time.monotonic()
    last = getattr(request.app.state, "rate_limit_last_cleanup", None)
    if last is not None and now_monotonic - last < settings.rate_limit_cleanup_interval_seconds:
        return
    request.app.state.rate_limit_last_cleanup = now_monotonic
    try:
        cleanup_expired_buckets(
            db,
            now=utc_now(),
            batch_size=settings.rate_limit_cleanup_batch_size,
            max_buckets=settings.rate_limit_max_buckets,
        )
    except RateLimitStorageUnavailable:
        # The counter write already succeeded; cleanup is best-effort.
        pass


def enforce_rate_limit(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    prefix = settings.api_v1_prefix.rstrip("/")
    policy = _policy_for(
        request.method.upper(),
        request.url.path,
        settings,
        prefix,
    )
    if policy is None:
        return

    client_ip = get_client_ip(request, settings)
    if policy.name == "auth_refresh":
        refresh_token = request.cookies.get(settings.cookie_name) or ""
        bucket_key = hash_identifier(settings, policy.name, client_ip, refresh_token)
    else:
        bucket_key = hash_identifier(settings, policy.name, client_ip)

    now = utc_now()
    _consume_and_check(db, bucket_key=bucket_key, policy=policy)
    _maybe_cleanup(request, db, settings)


def enforce_login_account_limit(
    request: Request,
    db: Session,
    settings: Settings,
    email: str,
) -> str:
    """Consume the per-IP + normalized-email failed-attempt bucket before auth.

    Returns the bucket key so the caller can reset it on success.
    """

    client_ip = get_client_ip(request, settings)
    normalized_email = email.strip().casefold()
    bucket_key = hash_identifier(settings, "auth_login_account", client_ip, normalized_email)
    policy = _Policy(
        "auth_login_account",
        settings.rate_limit_login_account_limit,
        settings.rate_limit_login_account_window_seconds,
    )
    _consume_and_check(
        db,
        bucket_key=bucket_key,
        policy=policy,
        message="Too many sign-in attempts. Please try again later.",
    )
    return bucket_key


def reset_login_account_limit(db: Session, bucket_key: str) -> None:
    try:
        reset_bucket(db, bucket_key)
    except Exception:
        pass


def enforce_password_reset_account_limit(
    request: Request,
    db: Session,
    settings: Settings,
    email: str,
) -> None:
    """Limit reset requests per normalized email independently of account existence."""
    client_ip = get_client_ip(request, settings)
    normalized_email = email.strip().casefold()
    bucket_key = hash_identifier(
        settings,
        "auth_password_reset_account",
        client_ip,
        normalized_email,
    )
    policy = _Policy(
        "auth_password_reset_account",
        settings.rate_limit_password_reset_account_limit,
        settings.rate_limit_password_reset_account_window_seconds,
    )
    _consume_and_check(
        db,
        bucket_key=bucket_key,
        policy=policy,
        message="Too many password reset requests. Please try again later.",
    )
