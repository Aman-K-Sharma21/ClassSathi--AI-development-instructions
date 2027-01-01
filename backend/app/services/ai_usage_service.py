"""Persistent, atomic AI text-generation usage accounting and quotas.

This ledger is separate from the transcription usage ledger. It stores only
accounting metadata (user id, operation, provider/model, token counts,
timestamps and safe error codes). It never stores prompts, transcripts,
questions, generated answers or provider credentials.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
from threading import Lock
import time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.ai_usage import AiUsageBucket, AiUsageReservation
from app.models.types import utc_now
from app.services.ai_service import (
    AIAuthenticationError,
    AIError,
    AIInvalidOutput,
    AIProviderRejected,
    AIRateLimited,
    AIResult,
    AITimeout,
    AIUsageLimitExceeded,
    AIUsageUnavailable,
)

_RESERVATIONS = AiUsageReservation.__table__
_BUCKETS = AiUsageBucket.__table__

GLOBAL_SCOPE = "application"
USAGE_KIND_REQUEST = "request"
USAGE_KIND_TOKEN = "token"
USAGE_KIND_CONCURRENCY = "concurrency"
_CONCURRENCY_DATE = date(9999, 12, 31)
_FAR_FUTURE = datetime(9999, 12, 31, tzinfo=timezone.utc)

# Conservative deterministic estimate: fewer characters per token than typical
# English, plus a fixed per-message overhead. Used when a provider does not
# report usage and for pre-call reservations.
CHARS_PER_TOKEN = 3
MESSAGE_OVERHEAD_TOKENS = 16

_OPERATION_SETTINGS: dict[str, tuple[str, str, str]] = {
    "notes": (
        "ai_usage_notes_daily_requests",
        "ai_usage_notes_max_input_tokens",
        "ai_usage_notes_max_output_tokens",
    ),
    "tutor": (
        "ai_usage_tutor_daily_requests",
        "ai_usage_tutor_max_input_tokens",
        "ai_usage_tutor_max_output_tokens",
    ),
    "quiz": (
        "ai_usage_quiz_daily_requests",
        "ai_usage_quiz_max_input_tokens",
        "ai_usage_quiz_max_output_tokens",
    ),
    "flashcards": (
        "ai_usage_flashcards_daily_requests",
        "ai_usage_flashcards_max_input_tokens",
        "ai_usage_flashcards_max_output_tokens",
    ),
}

_CLEANUP_LOCK = Lock()
_LAST_CLEANUP_MONOTONIC = 0.0

_PROVIDER_USAGE_KEYS = {
    "input": ("usage_prompt_tokens", "usage_input_tokens", "prompt_tokens"),
    "output": (
        "usage_completion_tokens",
        "usage_output_tokens",
        "completion_tokens",
    ),
}


@dataclass(frozen=True)
class OperationLimits:
    daily_requests: int
    max_input_tokens: int
    max_output_tokens: int


@dataclass(frozen=True)
class UsageReservation:
    id: UUID
    status: str
    user_id: UUID
    operation: str
    usage_date: date
    reserved_input_tokens: int
    reserved_output_tokens: int
    created: bool


@dataclass(frozen=True)
class AccountedCall:
    """Everything the shared accounting boundary needs for one provider call."""

    service: "AiUsageService"
    user_id: UUID
    operation: str
    idempotency_key: str | None
    estimated_input_tokens: int
    output_tokens: int | None = None


def estimate_text_tokens(text: str | None) -> int:
    """Deterministic conservative token estimate for one text message."""

    if not text:
        return 0
    return math.ceil(len(text) / CHARS_PER_TOKEN) + MESSAGE_OVERHEAD_TOKENS


def estimate_call_input_tokens(
    *,
    system_prompt: str | None,
    prompt: str,
) -> int:
    return max(1, estimate_text_tokens(system_prompt) + estimate_text_tokens(prompt))


def operation_limits(settings: Settings, operation: str) -> OperationLimits:
    keys = _OPERATION_SETTINGS.get(operation)
    if keys is None:
        raise ValueError("unsupported AI usage operation")
    request_key, input_key, output_key = keys
    return OperationLimits(
        daily_requests=min(
            int(getattr(settings, request_key)),
            settings.ai_usage_user_daily_requests,
        ),
        max_input_tokens=int(getattr(settings, input_key)),
        max_output_tokens=int(getattr(settings, output_key)),
    )


def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return utc_now()
    if now.tzinfo is None or now.utcoffset() is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _seconds_until_utc_midnight(now: datetime) -> int:
    next_day = datetime.combine(
        now.date() + timedelta(days=1),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    return max(1, math.ceil((next_day - now).total_seconds()))


def _user_scope(user_id: UUID) -> str:
    return f"user:{UUID(str(user_id)).hex}"


def _operation_scope(user_id: UUID, operation: str) -> str:
    return f"user:{UUID(str(user_id)).hex}:{operation}"


def _dialect_name(source: Session | Engine | Connection) -> str:
    bind: Engine | Connection | None
    if isinstance(source, Session):
        bind = source.get_bind()
    else:
        bind = source
    return bind.dialect.name if bind is not None else ""


@contextmanager
def _transaction(source: Session | Engine | Connection):
    """Open a short Core transaction isolated from any route ORM session."""

    bind: Engine | Connection | None
    if isinstance(source, Session):
        bind = source.get_bind()
    else:
        bind = source
    if bind is None:
        raise AIUsageUnavailable("AI usage database is not configured.")
    try:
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
    except AIError:
        raise
    except Exception:
        raise AIUsageUnavailable(
            "AI usage accounting is temporarily unavailable."
        ) from None
    raise AIUsageUnavailable("AI usage database is not configured.")


class AiUsageService:
    """Atomic, database-backed reservations and settlement for AI calls."""

    def __init__(self, source: Session | Engine | Connection, settings: Settings):
        self.source = source
        self.settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self.settings.ai_usage_accounting_enabled)

    # ------------------------------------------------------------------
    # Reservation
    # ------------------------------------------------------------------
    def reserve(
        self,
        user_id: UUID,
        operation: str,
        *,
        estimated_input_tokens: int,
        output_tokens: int | None = None,
        idempotency_key: str | None = None,
        provider: str = "pending",
        model: str = "unknown",
        now: datetime | None = None,
    ) -> UsageReservation:
        if not self.enabled:
            raise AIUsageUnavailable("AI usage accounting is disabled.")
        current_time = _utc_now(now)
        usage_date = current_time.date()
        limits = operation_limits(self.settings, operation)
        input_tokens = max(1, int(estimated_input_tokens))
        reserved_output = (
            limits.max_output_tokens if output_tokens is None else int(output_tokens)
        )
        reserved_output = max(1, reserved_output)
        daily_retry_after = _seconds_until_utc_midnight(current_time)
        if (
            input_tokens > limits.max_input_tokens
            or reserved_output > limits.max_output_tokens
        ):
            raise AIUsageLimitExceeded(
                "This AI request is too large for the allowed AI usage budget. "
                "Try again with a shorter lecture or question.",
                retry_after_seconds=daily_retry_after,
            )
        total_tokens = input_tokens + reserved_output
        key = (idempotency_key or uuid4().hex).strip()
        if not key or len(key) > 128:
            raise ValueError("idempotency_key must be 1-128 characters")
        lease_expires_at = current_time + timedelta(
            seconds=self.settings.ai_usage_lease_seconds
        )
        user_scope = _user_scope(user_id)
        op_scope = _operation_scope(user_id, operation)

        # Ordered checks: (scope_key, kind, usage_date, amount, limit, is_concurrency)
        checks: list[tuple[str, str, date, int, int, bool]] = [
            (
                user_scope,
                USAGE_KIND_REQUEST,
                usage_date,
                1,
                self.settings.ai_usage_user_daily_requests,
                False,
            ),
            (
                GLOBAL_SCOPE,
                USAGE_KIND_REQUEST,
                usage_date,
                1,
                self.settings.ai_usage_global_daily_requests,
                False,
            ),
            (
                op_scope,
                USAGE_KIND_REQUEST,
                usage_date,
                1,
                limits.daily_requests,
                False,
            ),
            (
                user_scope,
                USAGE_KIND_TOKEN,
                usage_date,
                total_tokens,
                self.settings.ai_usage_user_daily_tokens,
                False,
            ),
            (
                GLOBAL_SCOPE,
                USAGE_KIND_TOKEN,
                usage_date,
                total_tokens,
                self.settings.ai_usage_global_daily_tokens,
                False,
            ),
            (
                user_scope,
                USAGE_KIND_CONCURRENCY,
                _CONCURRENCY_DATE,
                1,
                self.settings.ai_usage_user_concurrency,
                True,
            ),
            (
                GLOBAL_SCOPE,
                USAGE_KIND_CONCURRENCY,
                _CONCURRENCY_DATE,
                1,
                self.settings.ai_usage_global_concurrency,
                True,
            ),
        ]

        try:
            dialect = _dialect_name(self.source)
            if dialect not in {"sqlite", "mysql", "mariadb"}:
                raise AIUsageUnavailable("Unsupported AI usage database.")
            with _transaction(self.source) as connection:
                self._recover_expired_in_connection(
                    connection,
                    current_time,
                    limit=5,
                )
                existing = (
                    connection.execute(
                        select(_RESERVATIONS).where(
                            _RESERVATIONS.c.user_id == user_id,
                            _RESERVATIONS.c.operation == operation,
                            _RESERVATIONS.c.idempotency_key == key,
                        )
                    )
                    .mappings()
                    .first()
                )
                if existing is not None:
                    return self._handle_from_row(existing, created=False)

                reservation_id = uuid4()
                connection.execute(
                    _RESERVATIONS.insert().values(
                        id=reservation_id,
                        user_id=user_id,
                        operation=operation,
                        idempotency_key=key,
                        provider=str(provider)[:32],
                        model=str(model)[:128],
                        usage_date=usage_date,
                        reserved_input_tokens=input_tokens,
                        reserved_output_tokens=reserved_output,
                        reserved_requests=1,
                        reserved_slots=1,
                        actual_input_tokens=0,
                        actual_output_tokens=0,
                        usage_source=None,
                        status="reserved",
                        safe_error_code=None,
                        lease_expires_at=lease_expires_at,
                        created_at=current_time,
                        submitted_at=None,
                        settled_at=None,
                        updated_at=current_time,
                    )
                )
                for (
                    scope_key,
                    usage_kind,
                    bucket_date,
                    amount,
                    limit,
                    is_concurrency,
                ) in checks:
                    allowed = self._try_reserve_bucket(
                        connection,
                        dialect=dialect,
                        scope_key=scope_key,
                        usage_kind=usage_kind,
                        usage_date=bucket_date,
                        amount=amount,
                        limit=limit,
                        user_id=user_id if scope_key != GLOBAL_SCOPE else None,
                        now=current_time,
                    )
                    if not allowed:
                        if is_concurrency:
                            raise AIUsageLimitExceeded(
                                "Too many AI requests are running at once. "
                                "Wait a moment and try again.",
                                retry_after_seconds=5,
                                concurrency=True,
                            )
                        raise AIUsageLimitExceeded(
                            "The AI usage limit was reached. Please try again later.",
                            retry_after_seconds=daily_retry_after,
                        )
                return UsageReservation(
                    id=reservation_id,
                    status="reserved",
                    user_id=user_id,
                    operation=operation,
                    usage_date=usage_date,
                    reserved_input_tokens=input_tokens,
                    reserved_output_tokens=reserved_output,
                    created=True,
                )
        except AIError:
            raise
        except IntegrityError:
            # A concurrent call created the same logical reservation first.
            try:
                with _transaction(self.source) as connection:
                    existing = (
                        connection.execute(
                            select(_RESERVATIONS).where(
                                _RESERVATIONS.c.user_id == user_id,
                                _RESERVATIONS.c.operation == operation,
                                _RESERVATIONS.c.idempotency_key == key,
                            )
                        )
                        .mappings()
                        .first()
                    )
            except AIError:
                raise
            except Exception:
                raise AIUsageUnavailable(
                    "AI usage accounting is temporarily unavailable."
                ) from None
            if existing is None:
                raise AIUsageUnavailable(
                    "AI usage accounting is temporarily unavailable."
                ) from None
            return self._handle_from_row(existing, created=False)
        except Exception:
            raise AIUsageUnavailable(
                "AI usage accounting is temporarily unavailable."
            ) from None

    # ------------------------------------------------------------------
    # Lifecycle transitions
    # ------------------------------------------------------------------
    def mark_submitted(
        self,
        reservation_id: UUID,
        *,
        provider: str | None = None,
        model: str | None = None,
        now: datetime | None = None,
    ) -> None:
        current_time = _utc_now(now)
        values: dict[str, Any] = {
            "status": "submitted",
            "submitted_at": current_time,
            "updated_at": current_time,
        }
        if provider:
            values["provider"] = str(provider)[:32]
        if model:
            values["model"] = str(model)[:128]
        try:
            with _transaction(self.source) as connection:
                connection.execute(
                    update(_RESERVATIONS)
                    .where(
                        _RESERVATIONS.c.id == reservation_id,
                        _RESERVATIONS.c.status == "reserved",
                    )
                    .values(**values)
                )
        except AIError:
            raise
        except Exception:
            raise AIUsageUnavailable(
                "AI usage accounting is temporarily unavailable."
            ) from None

    def settle(
        self,
        reservation_id: UUID,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        provider: str | None = None,
        model: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Settle a reservation once. Repeated calls are safe no-ops."""

        current_time = _utc_now(now)
        try:
            with _transaction(self.source) as connection:
                row = (
                    connection.execute(
                        select(_RESERVATIONS)
                        .where(_RESERVATIONS.c.id == reservation_id)
                        .with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if row is None:
                    raise AIUsageUnavailable(
                        "AI usage reservation was not found."
                    )
                if row["status"] not in {"reserved", "submitted"}:
                    return
                if (
                    isinstance(input_tokens, int)
                    and not isinstance(input_tokens, bool)
                    and input_tokens >= 0
                    and isinstance(output_tokens, int)
                    and not isinstance(output_tokens, bool)
                    and output_tokens >= 0
                ):
                    actual_input = input_tokens
                    actual_output = output_tokens
                    usage_source = "provider_reported"
                else:
                    actual_input = int(row["reserved_input_tokens"])
                    actual_output = int(row["reserved_output_tokens"])
                    usage_source = "conservative_estimate"
                self._settle_row(
                    connection,
                    row,
                    actual_input=actual_input,
                    actual_output=actual_output,
                    usage_source=usage_source,
                    status="settled",
                    safe_error_code=None,
                    provider=provider,
                    model=model,
                    now=current_time,
                )
        except AIError:
            raise
        except Exception:
            raise AIUsageUnavailable(
                "AI usage accounting is temporarily unavailable."
            ) from None

    def fail(
        self,
        reservation_id: UUID,
        *,
        error_code: str,
        uncertain: bool = False,
        now: datetime | None = None,
    ) -> None:
        """Release a pre-submission failure or charge an uncertain outcome."""

        current_time = _utc_now(now)
        safe_code = str(error_code or "ai_generation_failed")[:64]
        try:
            with _transaction(self.source) as connection:
                row = (
                    connection.execute(
                        select(_RESERVATIONS)
                        .where(_RESERVATIONS.c.id == reservation_id)
                        .with_for_update()
                    )
                    .mappings()
                    .first()
                )
                if row is None:
                    raise AIUsageUnavailable(
                        "AI usage reservation was not found."
                    )
                if row["status"] not in {"reserved", "submitted"}:
                    return
                if uncertain:
                    # Provider execution may have consumed tokens: charge the
                    # full reserved budget conservatively. Explicit provider
                    # rejections after submission are released safely.
                    self._settle_row(
                        connection,
                        row,
                        actual_input=int(row["reserved_input_tokens"]),
                        actual_output=int(row["reserved_output_tokens"]),
                        usage_source="conservative_uncertain",
                        status="settled",
                        safe_error_code=safe_code,
                        now=current_time,
                    )
                else:
                    self._release_row(
                        connection,
                        row,
                        status="released",
                        usage_source="released",
                        safe_error_code=safe_code,
                        now=current_time,
                    )
        except AIError:
            raise
        except Exception:
            raise AIUsageUnavailable(
                "AI usage accounting is temporarily unavailable."
            ) from None

    # ------------------------------------------------------------------
    # Cleanup and recovery
    # ------------------------------------------------------------------
    def cleanup(
        self,
        *,
        now: datetime | None = None,
        batch_size: int | None = None,
        retention_days: int | None = None,
        max_reservations: int | None = None,
        max_batches: int = 10,
    ) -> int:
        current_time = _utc_now(now)
        batch = batch_size or self.settings.ai_usage_cleanup_batch_size
        retention = retention_days or self.settings.ai_usage_retention_days
        table_bound = max_reservations or self.settings.ai_usage_max_reservations
        cutoff = current_time - timedelta(days=retention)
        touched = 0
        try:
            with _transaction(self.source) as connection:
                for _ in range(max_batches):
                    recovered = self._recover_expired_in_connection(
                        connection,
                        current_time,
                        limit=batch,
                    )
                    touched += recovered
                    if recovered < batch:
                        break
                for _ in range(max_batches):
                    old_ids = (
                        connection.execute(
                            select(_RESERVATIONS.c.id)
                            .where(
                                _RESERVATIONS.c.status.in_(
                                    ("settled", "released", "expired")
                                ),
                                _RESERVATIONS.c.updated_at < cutoff,
                            )
                            .limit(batch)
                        )
                        .scalars()
                        .all()
                    )
                    if not old_ids:
                        break
                    connection.execute(
                        delete(_RESERVATIONS).where(
                            _RESERVATIONS.c.id.in_(old_ids)
                        )
                    )
                    touched += len(old_ids)
                    if len(old_ids) < batch:
                        break
                total = int(
                    connection.execute(
                        select(func.count()).select_from(_RESERVATIONS)
                    ).scalar_one()
                )
                if total > table_bound:
                    excess = min(total - table_bound, batch * max_batches)
                    oldest_ids = (
                        connection.execute(
                            select(_RESERVATIONS.c.id)
                            .where(
                                _RESERVATIONS.c.status.in_(
                                    ("settled", "released", "expired")
                                )
                            )
                            .order_by(_RESERVATIONS.c.updated_at.asc())
                            .limit(excess)
                        )
                        .scalars()
                        .all()
                    )
                    if oldest_ids:
                        connection.execute(
                            delete(_RESERVATIONS).where(
                                _RESERVATIONS.c.id.in_(oldest_ids)
                            )
                        )
                        touched += len(oldest_ids)
        except AIError:
            raise
        except Exception:
            raise AIUsageUnavailable(
                "AI usage accounting is temporarily unavailable."
            ) from None
        return touched

    def maybe_cleanup(self, *, now: datetime | None = None) -> None:
        """Throttled, best-effort cleanup; never blocks a settled call."""

        global _LAST_CLEANUP_MONOTONIC
        now_monotonic = time.monotonic()
        with _CLEANUP_LOCK:
            if (
                now_monotonic - _LAST_CLEANUP_MONOTONIC
                < self.settings.ai_usage_cleanup_interval_seconds
            ):
                return
            _LAST_CLEANUP_MONOTONIC = now_monotonic
        try:
            self.cleanup(now=now)
        except AIError:
            pass

    # ------------------------------------------------------------------
    # Internal helpers (called inside an open transaction)
    # ------------------------------------------------------------------
    def _handle_from_row(
        self,
        row: Mapping[str, Any],
        *,
        created: bool,
    ) -> UsageReservation:
        return UsageReservation(
            id=row["id"],
            status=str(row["status"]),
            user_id=row["user_id"],
            operation=str(row["operation"]),
            usage_date=row["usage_date"],
            reserved_input_tokens=int(row["reserved_input_tokens"]),
            reserved_output_tokens=int(row["reserved_output_tokens"]),
            created=created,
        )

    def _try_reserve_bucket(
        self,
        connection: Connection,
        *,
        dialect: str,
        scope_key: str,
        usage_kind: str,
        usage_date: date,
        amount: int,
        limit: int,
        user_id: UUID | None,
        now: datetime,
    ) -> bool:
        values = {
            "id": uuid4(),
            "scope_key": scope_key,
            "user_id": user_id,
            "usage_kind": usage_kind,
            "usage_date": usage_date,
            "reserved": 0,
            "consumed": 0,
            "updated_at": now,
            "expires_at": _FAR_FUTURE,
        }
        if dialect == "sqlite":
            statement = sqlite_insert(_BUCKETS).values(**values)
            statement = statement.on_conflict_do_nothing(
                index_elements=["scope_key", "usage_kind", "usage_date"]
            )
        else:
            statement = mysql_insert(_BUCKETS).prefix_with("IGNORE").values(
                **values
            )
        connection.execute(statement)
        result = connection.execute(
            update(_BUCKETS)
            .where(
                _BUCKETS.c.scope_key == scope_key,
                _BUCKETS.c.usage_kind == usage_kind,
                _BUCKETS.c.usage_date == usage_date,
                _BUCKETS.c.consumed + _BUCKETS.c.reserved + amount <= limit,
            )
            .values(
                reserved=_BUCKETS.c.reserved + amount,
                updated_at=now,
            )
        )
        return result.rowcount == 1

    def _adjust_bucket(
        self,
        connection: Connection,
        *,
        scope_key: str,
        usage_kind: str,
        usage_date: date,
        delta_reserved: int,
        delta_consumed: int,
        now: datetime,
    ) -> None:
        reserved_expr = _BUCKETS.c.reserved + delta_reserved
        consumed_expr = _BUCKETS.c.consumed + delta_consumed
        connection.execute(
            update(_BUCKETS)
            .where(
                _BUCKETS.c.scope_key == scope_key,
                _BUCKETS.c.usage_kind == usage_kind,
                _BUCKETS.c.usage_date == usage_date,
            )
            .values(
                reserved=case((reserved_expr < 0, 0), else_=reserved_expr),
                consumed=case((consumed_expr < 0, 0), else_=consumed_expr),
                updated_at=now,
            )
        )

    def _release_row(
        self,
        connection: Connection,
        row: Mapping[str, Any],
        *,
        status: str,
        usage_source: str,
        safe_error_code: str | None,
        now: datetime,
    ) -> None:
        user_id = row["user_id"]
        usage_date = row["usage_date"]
        operation = str(row["operation"])
        reserved_total = int(row["reserved_input_tokens"]) + int(
            row["reserved_output_tokens"]
        )
        user_scope = _user_scope(user_id)
        op_scope = _operation_scope(user_id, operation)
        for scope_key in (user_scope, GLOBAL_SCOPE):
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_REQUEST,
                usage_date=usage_date,
                delta_reserved=-1,
                delta_consumed=0,
                now=now,
            )
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_TOKEN,
                usage_date=usage_date,
                delta_reserved=-reserved_total,
                delta_consumed=0,
                now=now,
            )
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_CONCURRENCY,
                usage_date=_CONCURRENCY_DATE,
                delta_reserved=-1,
                delta_consumed=0,
                now=now,
            )
        self._adjust_bucket(
            connection,
            scope_key=op_scope,
            usage_kind=USAGE_KIND_REQUEST,
            usage_date=usage_date,
            delta_reserved=-1,
            delta_consumed=0,
            now=now,
        )
        connection.execute(
            update(_RESERVATIONS)
            .where(_RESERVATIONS.c.id == row["id"])
            .values(
                status=status,
                usage_source=usage_source,
                safe_error_code=safe_error_code,
                settled_at=now,
                updated_at=now,
            )
        )

    def _settle_row(
        self,
        connection: Connection,
        row: Mapping[str, Any],
        *,
        actual_input: int,
        actual_output: int,
        usage_source: str,
        status: str,
        safe_error_code: str | None,
        now: datetime,
        provider: str | None = None,
        model: str | None = None,
    ) -> None:
        user_id = row["user_id"]
        usage_date = row["usage_date"]
        operation = str(row["operation"])
        reserved_total = int(row["reserved_input_tokens"]) + int(
            row["reserved_output_tokens"]
        )
        actual_total = max(0, actual_input) + max(0, actual_output)
        user_scope = _user_scope(user_id)
        op_scope = _operation_scope(user_id, operation)
        for scope_key in (user_scope, GLOBAL_SCOPE):
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_REQUEST,
                usage_date=usage_date,
                delta_reserved=-1,
                delta_consumed=1,
                now=now,
            )
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_TOKEN,
                usage_date=usage_date,
                delta_reserved=-reserved_total,
                delta_consumed=actual_total,
                now=now,
            )
            self._adjust_bucket(
                connection,
                scope_key=scope_key,
                usage_kind=USAGE_KIND_CONCURRENCY,
                usage_date=_CONCURRENCY_DATE,
                delta_reserved=-1,
                delta_consumed=0,
                now=now,
            )
        self._adjust_bucket(
            connection,
            scope_key=op_scope,
            usage_kind=USAGE_KIND_REQUEST,
            usage_date=usage_date,
            delta_reserved=-1,
            delta_consumed=1,
            now=now,
        )
        values: dict[str, Any] = {
            "status": status,
            "actual_input_tokens": max(0, actual_input),
            "actual_output_tokens": max(0, actual_output),
            "usage_source": usage_source,
            "safe_error_code": safe_error_code,
            "settled_at": now,
            "updated_at": now,
        }
        if provider:
            values["provider"] = str(provider)[:32]
        if model:
            values["model"] = str(model)[:128]
        connection.execute(
            update(_RESERVATIONS)
            .where(_RESERVATIONS.c.id == row["id"])
            .values(**values)
        )

    def _recover_expired_in_connection(
        self,
        connection: Connection,
        now: datetime,
        *,
        limit: int,
    ) -> int:
        rows = (
            connection.execute(
                select(_RESERVATIONS)
                .where(
                    _RESERVATIONS.c.status.in_(("reserved", "submitted")),
                    _RESERVATIONS.c.lease_expires_at <= now,
                )
                .order_by(_RESERVATIONS.c.lease_expires_at.asc())
                .limit(limit)
                .with_for_update()
            )
            .mappings()
            .all()
        )
        for row in rows:
            if row["status"] == "submitted":
                # The provider may already have executed this call.
                self._settle_row(
                    connection,
                    row,
                    actual_input=int(row["reserved_input_tokens"]),
                    actual_output=int(row["reserved_output_tokens"]),
                    usage_source="conservative_lease_expired",
                    status="expired",
                    safe_error_code="lease_expired",
                    now=now,
                )
            else:
                self._release_row(
                    connection,
                    row,
                    status="expired",
                    usage_source="released",
                    safe_error_code="lease_expired",
                    now=now,
                )
        return len(rows)


# ----------------------------------------------------------------------
# Shared accounting boundary for provider calls
# ----------------------------------------------------------------------
def make_accounted_call(
    service: AiUsageService | None,
    user_id: UUID | None,
    operation: str,
    idempotency_key: str | None,
    *,
    system_prompt: str | None,
    prompt: str,
    output_tokens: int | None = None,
) -> AccountedCall | None:
    if service is None or user_id is None or not service.enabled:
        return None
    return AccountedCall(
        service=service,
        user_id=user_id,
        operation=operation,
        idempotency_key=idempotency_key,
        estimated_input_tokens=estimate_call_input_tokens(
            system_prompt=system_prompt,
            prompt=prompt,
        ),
        output_tokens=output_tokens,
    )


def _usage_int(metadata: Mapping[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return None


def _is_uncertain_failure(exc: BaseException) -> bool:
    """Provider execution may have consumed tokens after submission."""

    if isinstance(
        exc,
        (
            AITimeout,
            AIInvalidOutput,
        ),
    ):
        return True
    if isinstance(
        exc,
        (
            AIProviderRejected,
            AIAuthenticationError,
            AIRateLimited,
        ),
    ):
        return False
    # Connection/unavailable errors after submission have uncertain execution.
    return True


async def execute_accounted_ai_call(
    accounting: AccountedCall | None,
    call: Callable[[Callable[[], None]], Awaitable[AIResult]],
) -> AIResult:
    """Reserve before a provider call, then settle or release it safely."""

    if accounting is None:
        return await call(lambda: None)
    service = accounting.service
    handle = service.reserve(
        accounting.user_id,
        accounting.operation,
        idempotency_key=accounting.idempotency_key,
        estimated_input_tokens=accounting.estimated_input_tokens,
        output_tokens=accounting.output_tokens,
    )
    if not handle.created and handle.status != "reserved":
        # Same logical attempt already submitted or finished: never call the
        # provider twice for one reservation.
        raise AIUsageUnavailable(
            "This AI request was already processed or is no longer active."
        )
    submitted = False

    def mark_submitted() -> None:
        nonlocal submitted
        if submitted:
            return
        service.mark_submitted(handle.id)
        submitted = True

    try:
        result = await call(mark_submitted)
    except AIError as exc:
        if isinstance(exc, (AIUsageLimitExceeded, AIUsageUnavailable)):
            raise
        service.fail(
            handle.id,
            error_code=exc.code,
            uncertain=submitted and _is_uncertain_failure(exc),
        )
        raise
    except BaseException:
        service.fail(
            handle.id,
            error_code="ai_call_failed",
            uncertain=submitted,
        )
        raise
    metadata = result.provider_metadata if isinstance(result, AIResult) else {}
    service.settle(
        handle.id,
        input_tokens=_usage_int(metadata, _PROVIDER_USAGE_KEYS["input"]),
        output_tokens=_usage_int(metadata, _PROVIDER_USAGE_KEYS["output"]),
        provider=result.provider if isinstance(result, AIResult) else None,
        model=result.model if isinstance(result, AIResult) else None,
    )
    service.maybe_cleanup()
    return result
