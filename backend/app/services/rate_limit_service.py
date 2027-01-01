"""Database-backed, atomic, multi-process fixed-window rate limiting."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import math

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.rate_limit import RateLimitBucket
from app.models.types import utc_now

_BUCKETS = RateLimitBucket.__table__
_DEV_FALLBACK_SECRET = "classsathi-development-rate-limit-hmac-key-not-production"


class RateLimitStorageUnavailable(Exception):
    """Raised when the persistent rate-limit store cannot be used."""


@dataclass(frozen=True)
class LimitDecision:
    allowed: bool
    retry_after_seconds: int


def rate_limit_secret(settings: Settings) -> bytes:
    configured = settings.rate_limit_hmac_secret.get_secret_value().strip()
    if configured:
        return configured.encode("utf-8")
    if settings.environment.casefold() == "production":
        # Settings validation rejects this state; keep a hard failure here too.
        raise RateLimitStorageUnavailable("rate-limit HMAC secret is not configured")
    jwt_secret = settings.jwt_secret_key.get_secret_value().strip()
    if jwt_secret:
        return hashlib.sha256(
            ("classsathi-rate-limit:" + jwt_secret).encode("utf-8")
        ).digest()
    return _DEV_FALLBACK_SECRET.encode("utf-8")


def hash_identifier(settings: Settings, *parts: str) -> str:
    """Return a keyed, opaque identifier that never stores raw IPs or emails."""

    message = "\x1f".join(parts).encode("utf-8")
    return hmac.new(rate_limit_secret(settings), message, hashlib.sha256).hexdigest()


def _normalize_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except (ValueError, AttributeError):
        return None


def _is_trusted(address: ipaddress.IPv4Address | ipaddress.IPv6Address, networks) -> bool:
    for network in networks:
        try:
            if address in network:
                return True
        except TypeError:
            continue
    return False


def get_client_ip(request, settings: Settings) -> str:
    """Resolve the client IP, honoring X-Forwarded-For only from trusted proxies."""

    peer_raw = request.client.host if request.client is not None else None
    peer = _normalize_ip(peer_raw) if peer_raw else None
    if peer is None:
        return "unknown"

    if not settings.trusted_proxy_cidrs:
        return peer

    networks = [
        ipaddress.ip_network(cidr, strict=False)
        for cidr in settings.trusted_proxy_cidrs
    ]
    peer_address = ipaddress.ip_address(peer)
    if not _is_trusted(peer_address, networks):
        return peer

    forwarded = request.headers.get("x-forwarded-for", "")
    hops: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for raw_hop in forwarded.split(","):
        normalized = _normalize_ip(raw_hop)
        if normalized is not None:
            hops.append(ipaddress.ip_address(normalized))

    chain = hops + [peer_address]
    for address in reversed(chain):
        if not _is_trusted(address, networks):
            return str(address)
    if hops:
        return str(hops[0])
    return peer


@contextmanager
def _transaction(source: Session | Engine | Connection):
    """Open a short Core transaction isolated from any route ORM session."""

    bind: Engine | Connection | None
    if isinstance(source, Session):
        bind = source.get_bind()
    else:
        bind = source
    if bind is None:
        raise RateLimitStorageUnavailable("rate-limit database is not configured")
    if isinstance(bind, Engine):
        with bind.begin() as connection:
            yield connection
        return
    if isinstance(bind, Connection):
        if bind.in_transaction():
            yield bind
        else:
            with bind.begin() as connection:
                yield connection
        return
    raise RateLimitStorageUnavailable("rate-limit database is not configured")


def _dialect_name(source: Session | Engine | Connection) -> str:
    if isinstance(source, Session):
        bind = source.get_bind()
    else:
        bind = source
    return bind.dialect.name if bind is not None else ""


def consume_limit(
    source: Session | Engine,
    *,
    bucket_key: str,
    limit: int,
    window_seconds: int,
    now: datetime | None = None,
) -> LimitDecision:
    """Atomically increment a fixed-window counter and report if it is allowed."""

    now = now or utc_now()
    expires_at = now + timedelta(seconds=window_seconds)
    row = None

    try:
        dialect = _dialect_name(source)
        values = {
            "bucket_key": bucket_key,
            "hit_count": 1,
            "expires_at": expires_at,
            "updated_at": now,
        }
        if dialect == "sqlite":
            statement = sqlite_insert(_BUCKETS).values(**values)
            statement = statement.on_conflict_do_update(
                index_elements=[_BUCKETS.c.bucket_key],
                set_={
                    "hit_count": case(
                        (_BUCKETS.c.expires_at <= now, 1),
                        else_=_BUCKETS.c.hit_count + 1,
                    ),
                    "expires_at": case(
                        (_BUCKETS.c.expires_at <= now, expires_at),
                        else_=_BUCKETS.c.expires_at,
                    ),
                    "updated_at": now,
                },
            )
        elif dialect in {"mysql", "mariadb"}:
            statement = mysql_insert(_BUCKETS).values(**values)
            statement = statement.on_duplicate_key_update(
                hit_count=func.if_(
                    _BUCKETS.c.expires_at <= now,
                    1,
                    _BUCKETS.c.hit_count + 1,
                ),
                expires_at=func.if_(
                    _BUCKETS.c.expires_at <= now,
                    expires_at,
                    _BUCKETS.c.expires_at,
                ),
                updated_at=now,
            )
        else:
            raise RateLimitStorageUnavailable("unsupported rate-limit database")

        with _transaction(source) as connection:
            connection.execute(statement)
            row = connection.execute(
                select(_BUCKETS.c.hit_count, _BUCKETS.c.expires_at).where(
                    _BUCKETS.c.bucket_key == bucket_key
                )
            ).one()
    except RateLimitStorageUnavailable:
        raise
    except Exception:
        raise RateLimitStorageUnavailable() from None

    if row is None:  # pragma: no cover - defensive
        raise RateLimitStorageUnavailable()
    hit_count = int(row[0])
    stored_expiry = row[1]
    if isinstance(stored_expiry, datetime):
        if stored_expiry.tzinfo is None:
            stored_expiry = stored_expiry.replace(tzinfo=timezone.utc)
        remaining = math.ceil((stored_expiry - now).total_seconds())
    else:
        remaining = window_seconds
    retry_after = max(1, remaining)
    return LimitDecision(allowed=hit_count <= limit, retry_after_seconds=retry_after)


def reset_bucket(source: Session, bucket_key: str) -> None:
    """Delete one counter bucket, for example after a successful sign-in."""

    try:
        source.execute(delete(_BUCKETS).where(_BUCKETS.c.bucket_key == bucket_key))
        source.commit()
    except RateLimitStorageUnavailable:
        raise
    except Exception:
        raise RateLimitStorageUnavailable() from None


def cleanup_expired_buckets(
    source: Session | Engine,
    *,
    now: datetime | None = None,
    batch_size: int = 500,
    max_buckets: int = 100_000,
    max_batches: int = 20,
) -> int:
    """Remove expired buckets and trim the table to its configured bound."""

    now = now or utc_now()
    removed = 0
    try:
        with _transaction(source) as connection:
            for _ in range(max_batches):
                keys = connection.execute(
                    select(_BUCKETS.c.bucket_key)
                    .where(_BUCKETS.c.expires_at <= now)
                    .limit(batch_size)
                ).scalars().all()
                if not keys:
                    break
                connection.execute(delete(_BUCKETS).where(_BUCKETS.c.bucket_key.in_(keys)))
                removed += len(keys)
                if len(keys) < batch_size:
                    break

            overflow = int(
                connection.execute(select(func.count()).select_from(_BUCKETS)).scalar_one()
            )
            if overflow > max_buckets:
                excess = min(overflow - max_buckets, batch_size * max_batches)
                oldest_keys = connection.execute(
                    select(_BUCKETS.c.bucket_key)
                    .order_by(_BUCKETS.c.expires_at.asc())
                    .limit(excess)
                ).scalars().all()
                if oldest_keys:
                    connection.execute(
                        delete(_BUCKETS).where(_BUCKETS.c.bucket_key.in_(oldest_keys))
                    )
                    removed += len(oldest_keys)
    except RateLimitStorageUnavailable:
        raise
    except Exception:
        raise RateLimitStorageUnavailable() from None
    return removed
