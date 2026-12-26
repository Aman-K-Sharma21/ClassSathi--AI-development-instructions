from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
import math
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import TranscriptionUsage, TranscriptionUsageBucket
from app.models.types import utc_now
from app.services.transcription import (
    TranscriptionError,
    TranscriptionResult,
    TranscriptionUsageLimitExceeded,
)

CLOUDFLARE_NEURONS_PER_AUDIO_MINUTE = Decimal("46.63")


class TranscriptionUsageError(Exception):
    pass


@dataclass(frozen=True)
class UsageReservation:
    ledger_id: UUID
    provider: str
    usage_date: date
    user_scope_key: str
    app_scope_key: str
    user_units: int
    provider_units: int
    usage_unit: str


class TranscriptionUsageLedger:
    def __init__(self, db: Session, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def reserve(
        self,
        *,
        user_id: UUID,
        lecture_id: UUID,
        provider: str,
        model: str,
        language: str | None,
        duration_seconds: float,
        processing_version: int,
        attempt_number: int,
        chunk_index: int,
        now: datetime | None = None,
    ) -> UsageReservation:
        if (
            not math.isfinite(duration_seconds)
            or duration_seconds <= 0
            or provider not in {"groq", "cloudflare"}
        ):
            raise TranscriptionUsageError("transcription usage estimate is invalid")

        current_time = now or utc_now()
        usage_date = current_time.astimezone(timezone.utc).date()
        user_units = math.ceil(duration_seconds)
        usage_unit = "audio_seconds"
        if provider == "groq":
            provider_units = max(10, user_units)
            app_limit = self.settings.groq_daily_audio_seconds_budget
        else:
            usage_unit = "neurons"
            provider_units = int(
                (Decimal(str(duration_seconds)) * CLOUDFLARE_NEURONS_PER_AUDIO_MINUTE
                 / Decimal(60)).to_integral_value(rounding=ROUND_CEILING)
            )
            app_limit = (
                self.settings.cloudflare_daily_neuron_budget
                * (100 - self.settings.transcription_usage_safety_margin_percent)
                // 100
            )
        if user_units <= 0 or provider_units <= 0:
            raise TranscriptionUsageError("transcription usage estimate is invalid")

        user_scope_key = f"user:{user_id.hex}"
        app_scope_key = "application"
        app_provider = provider
        app_unit = usage_unit
        user_unit = "audio_seconds"
        user_limit = self.settings.transcription_user_daily_audio_seconds
        next_reset = _seconds_until_next_utc_day(current_time)
        ledger_id = uuid4()
        request_identifier = uuid4()

        try:
            with self.db.begin():
                user_bucket = _ensure_bucket(
                    self.db,
                    scope_key=user_scope_key,
                    user_id=user_id,
                    provider="all",
                    usage_unit=user_unit,
                    usage_date=usage_date,
                )
                app_bucket = _ensure_bucket(
                    self.db,
                    scope_key=app_scope_key,
                    user_id=None,
                    provider=app_provider,
                    usage_unit=app_unit,
                    usage_date=usage_date,
                )
                if not _reserve_bucket(
                    self.db,
                    user_bucket.id,
                    user_units,
                    user_limit,
                    current_time,
                ):
                    raise TranscriptionUsageLimitExceeded(
                        retry_after_seconds=next_reset,
                        scope="student",
                    )
                if not _reserve_bucket(
                    self.db,
                    app_bucket.id,
                    provider_units,
                    app_limit,
                    current_time,
                ):
                    raise TranscriptionUsageLimitExceeded(
                        retry_after_seconds=next_reset,
                        scope="application",
                    )
                self.db.add(
                    TranscriptionUsage(
                        id=ledger_id,
                        request_identifier=request_identifier,
                        user_id=user_id,
                        lecture_id=lecture_id,
                        provider=provider,
                        model=model,
                        language=language,
                        audio_duration_seconds=Decimal(str(duration_seconds)),
                        processing_version=processing_version,
                        attempt_number=attempt_number,
                        chunk_index=chunk_index,
                        usage_date=usage_date,
                        usage_unit=usage_unit,
                        estimated_usage_units=Decimal(provider_units),
                        outcome="reserved",
                    )
                )
                self.db.flush()
        except TranscriptionUsageLimitExceeded:
            raise
        except SQLAlchemyError:
            self.db.rollback()
            raise TranscriptionUsageError from None

        return UsageReservation(
            ledger_id=ledger_id,
            provider=provider,
            usage_date=usage_date,
            user_scope_key=user_scope_key,
            app_scope_key=app_scope_key,
            user_units=user_units,
            provider_units=provider_units,
            usage_unit=usage_unit,
        )

    def settle(
        self,
        reservation: UsageReservation,
        *,
        outcome: str,
        result: TranscriptionResult | None = None,
        error: TranscriptionError | None = None,
        now: datetime | None = None,
    ) -> None:
        if outcome not in {
            "succeeded",
            "empty",
            "rejected",
            "failed",
            "uncertain",
            "released",
        }:
            raise ValueError("unsupported transcription usage outcome")
        current_time = now or utc_now()
        consumes_usage = outcome in {"succeeded", "empty", "failed", "uncertain"}
        provider_metadata = (
            result.provider_metadata if result is not None
            else error.provider_metadata if error is not None
            else {}
        )
        safe_metadata = _safe_metadata(provider_metadata)
        try:
            with self.db.begin():
                user_bucket = self.db.scalar(
                    select(TranscriptionUsageBucket)
                    .where(
                        TranscriptionUsageBucket.scope_key
                        == reservation.user_scope_key,
                        TranscriptionUsageBucket.provider == "all",
                        TranscriptionUsageBucket.usage_unit == "audio_seconds",
                        TranscriptionUsageBucket.usage_date == reservation.usage_date,
                    )
                    .with_for_update()
                )
                app_bucket = self.db.scalar(
                    select(TranscriptionUsageBucket)
                    .where(
                        TranscriptionUsageBucket.scope_key
                        == reservation.app_scope_key,
                        TranscriptionUsageBucket.provider == reservation.provider,
                        TranscriptionUsageBucket.usage_unit == reservation.usage_unit,
                        TranscriptionUsageBucket.usage_date == reservation.usage_date,
                    )
                    .with_for_update()
                )
                if user_bucket is None or app_bucket is None:
                    raise TranscriptionUsageError
                _settle_bucket(
                    self.db,
                    user_bucket.id,
                    reservation.user_units,
                    consumes_usage=consumes_usage,
                )
                _settle_bucket(
                    self.db,
                    app_bucket.id,
                    reservation.provider_units,
                    consumes_usage=consumes_usage,
                )
                if (
                    error is not None
                    and error.retry_after_seconds is not None
                    and error.code in {"provider_rate_limited", "provider_quota_exhausted"}
                ):
                    blocked_until = current_time + timedelta(
                        seconds=max(0.0, error.retry_after_seconds),
                    )
                    self.db.execute(
                        update(TranscriptionUsageBucket)
                        .where(TranscriptionUsageBucket.id == app_bucket.id)
                        .values(blocked_until=blocked_until)
                    )
                row = self.db.scalar(
                    select(TranscriptionUsage).where(
                        TranscriptionUsage.id == reservation.ledger_id,
                    )
                )
                if row is None or row.outcome != "reserved":
                    raise TranscriptionUsageError
                row.outcome = outcome
                row.safe_error_code = error.code if error is not None else None
                row.rate_limit_metadata = safe_metadata
                if result is not None:
                    row.provider_request_id = result.provider_request_id
                if error is not None:
                    row.provider_request_id = _error_request_identifier(error)
        except TranscriptionUsageError:
            self.db.rollback()
            raise
        except SQLAlchemyError:
            self.db.rollback()
            raise TranscriptionUsageError from None

    def provider_blocked_until(
        self,
        provider: str,
        *,
        now: datetime | None = None,
    ) -> datetime | None:
        current_time = now or utc_now()
        usage_unit = "audio_seconds" if provider == "groq" else "neurons"
        try:
            return self.db.scalar(
                select(TranscriptionUsageBucket.blocked_until).where(
                    TranscriptionUsageBucket.scope_key == "application",
                    TranscriptionUsageBucket.provider == provider,
                    TranscriptionUsageBucket.usage_unit == usage_unit,
                    TranscriptionUsageBucket.usage_date
                    == current_time.astimezone(timezone.utc).date(),
                    TranscriptionUsageBucket.blocked_until > current_time,
                )
            )
        except SQLAlchemyError:
            self.db.rollback()
            raise TranscriptionUsageError from None

    def budget_blocked_until(
        self,
        provider: str,
        user_id: UUID,
        *,
        now: datetime | None = None,
    ) -> datetime | None:
        current_time = now or utc_now()
        usage_date = current_time.astimezone(timezone.utc).date()
        if provider == "groq":
            provider_unit = "audio_seconds"
            provider_limit = self.settings.groq_daily_audio_seconds_budget
        else:
            provider_unit = "neurons"
            provider_limit = (
                self.settings.cloudflare_daily_neuron_budget
                * (100 - self.settings.transcription_usage_safety_margin_percent)
                // 100
            )
        next_reset = datetime.combine(
            usage_date + timedelta(days=1),
            time.min,
            tzinfo=timezone.utc,
        )
        try:
            app_row = self.db.execute(
                select(
                    TranscriptionUsageBucket.reserved_units,
                    TranscriptionUsageBucket.consumed_units,
                ).where(
                    TranscriptionUsageBucket.scope_key == "application",
                    TranscriptionUsageBucket.provider == provider,
                    TranscriptionUsageBucket.usage_unit == provider_unit,
                    TranscriptionUsageBucket.usage_date == usage_date,
                )
            ).one_or_none()
            if (
                provider_limit <= 0
                or app_row is not None
                and app_row.reserved_units + app_row.consumed_units >= provider_limit
            ):
                return next_reset

            user_row = self.db.execute(
                select(
                    TranscriptionUsageBucket.reserved_units,
                    TranscriptionUsageBucket.consumed_units,
                ).where(
                    TranscriptionUsageBucket.scope_key == f"user:{user_id.hex}",
                    TranscriptionUsageBucket.provider == "all",
                    TranscriptionUsageBucket.usage_unit == "audio_seconds",
                    TranscriptionUsageBucket.usage_date == usage_date,
                )
            ).one_or_none()
            if (
                self.settings.transcription_user_daily_audio_seconds <= 0
                or user_row is not None
                and user_row.reserved_units + user_row.consumed_units
                >= self.settings.transcription_user_daily_audio_seconds
            ):
                return next_reset
            return None
        except SQLAlchemyError:
            self.db.rollback()
            raise TranscriptionUsageError from None


def _ensure_bucket(
    db: Session,
    *,
    scope_key: str,
    user_id: UUID | None,
    provider: str,
    usage_unit: str,
    usage_date: date,
) -> TranscriptionUsageBucket:
    values = {
        "id": uuid4(),
        "scope_key": scope_key,
        "user_id": user_id,
        "provider": provider,
        "usage_unit": usage_unit,
        "usage_date": usage_date,
        "reserved_units": 0,
        "consumed_units": 0,
    }
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        statement = sqlite_insert(TranscriptionUsageBucket).values(**values)
        statement = statement.on_conflict_do_nothing(
            index_elements=["scope_key", "provider", "usage_unit", "usage_date"],
        )
    elif dialect == "mysql":
        statement = mysql_insert(TranscriptionUsageBucket).values(**values)
        statement = statement.on_duplicate_key_update(
            id=TranscriptionUsageBucket.id,
        )
    else:
        raise TranscriptionUsageError("unsupported database dialect for usage ledger")
    db.execute(statement)
    bucket = db.scalar(
        select(TranscriptionUsageBucket)
        .where(
            TranscriptionUsageBucket.scope_key == scope_key,
            TranscriptionUsageBucket.provider == provider,
            TranscriptionUsageBucket.usage_unit == usage_unit,
            TranscriptionUsageBucket.usage_date == usage_date,
        )
        .with_for_update()
    )
    if bucket is None:
        raise TranscriptionUsageError
    return bucket


def _reserve_bucket(
    db: Session,
    bucket_id: UUID,
    units: int,
    limit: int,
    now: datetime,
) -> bool:
    if limit <= 0:
        return False
    result = db.execute(
        update(TranscriptionUsageBucket)
        .where(
            TranscriptionUsageBucket.id == bucket_id,
            TranscriptionUsageBucket.blocked_until.is_(None)
            | (TranscriptionUsageBucket.blocked_until <= now),
            TranscriptionUsageBucket.reserved_units
            + TranscriptionUsageBucket.consumed_units
            + units
            <= limit,
        )
        .values(
            reserved_units=TranscriptionUsageBucket.reserved_units + units,
        )
    )
    return result.rowcount == 1


def _settle_bucket(
    db: Session,
    bucket_id: UUID,
    units: int,
    *,
    consumes_usage: bool,
) -> None:
    result = db.execute(
        update(TranscriptionUsageBucket)
        .where(
            TranscriptionUsageBucket.id == bucket_id,
            TranscriptionUsageBucket.reserved_units >= units,
        )
        .values(
            reserved_units=TranscriptionUsageBucket.reserved_units - units,
            consumed_units=(
                TranscriptionUsageBucket.consumed_units + units
                if consumes_usage
                else TranscriptionUsageBucket.consumed_units
            ),
        )
    )
    if result.rowcount != 1:
        raise TranscriptionUsageError


def _seconds_until_next_utc_day(current_time: datetime) -> float:
    now_utc = current_time.astimezone(timezone.utc)
    next_day = now_utc.date() + timedelta(days=1)
    reset_at = datetime.combine(next_day, time.min, tzinfo=timezone.utc)
    return max(1.0, (reset_at - now_utc).total_seconds())


def _safe_metadata(
    metadata: dict[str, str | int | float | bool | None],
) -> dict[str, str | int | float | bool | None]:
    normalized: dict[str, str | int | float | bool | None] = {}
    for key, value in metadata.items():
        if len(key) > 64 or not key.replace("_", "").isalnum():
            continue
        if isinstance(value, str) and len(value) <= 128:
            normalized[key] = value
        elif isinstance(value, bool) or isinstance(value, int):
            normalized[key] = value
        elif isinstance(value, float) and math.isfinite(value):
            normalized[key] = value
        elif value is None:
            normalized[key] = None
    return normalized


def _error_request_identifier(error: TranscriptionError) -> str | None:
    value = error.provider_metadata.get("request_id")
    if not isinstance(value, str) or len(value) > 128:
        return None
    return value if value.isascii() else None
