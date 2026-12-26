from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
from app.models import (
    Lecture,
    Subject,
    TranscriptionUsage,
    TranscriptionUsageBucket,
    User,
)
from app.services.transcription import (
    TranscriptionRateLimited,
    TranscriptionResult,
    TranscriptionUsageLimitExceeded,
)
from app.services.transcription_usage import (
    TranscriptionUsageError,
    TranscriptionUsageLedger,
)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "transcription_user_daily_audio_seconds": 1800,
        "groq_daily_audio_seconds_budget": 3600,
        "cloudflare_daily_neuron_budget": 8000,
    }
    values.update(overrides)
    return Settings(**values)


def _create_owned_lecture(engine: Engine) -> tuple[UUID, UUID]:
    with Session(engine) as db:
        user = User(
            email=f"usage-{uuid4()}@example.edu",
            password_hash="unused-test-password-hash",
            display_name="Usage test student",
        )
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Usage {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Usage test lecture",
            processing_status="queued",
        )
        db.add(lecture)
        db.commit()
        return user.id, lecture.id


def _reserve(
    ledger: TranscriptionUsageLedger,
    user_id: UUID,
    lecture_id: UUID,
    *,
    provider: str = "groq",
    duration: float = 15,
    attempt: int = 1,
    now: datetime | None = None,
):
    return ledger.reserve(
        user_id=user_id,
        lecture_id=lecture_id,
        provider=provider,
        model="whisper-large-v3-turbo",
        language="as",
        duration_seconds=duration,
        processing_version=1,
        attempt_number=attempt,
        chunk_index=0,
        now=now,
    )


def test_usage_reservation_release_and_idempotent_provider_metadata(
    auth_engine: Engine,
) -> None:
    user_id, lecture_id = _create_owned_lecture(auth_engine)
    with Session(auth_engine) as db:
        ledger = TranscriptionUsageLedger(db, _settings())
        reservation = _reserve(ledger, user_id, lecture_id)
        ledger.settle(
            reservation,
            outcome="rejected",
            error=TranscriptionRateLimited(
                retry_after_seconds=30,
                provider_metadata={"x_ratelimit_remaining_requests": "0"},
            ),
        )

        row = db.scalar(
            select(TranscriptionUsage).where(
                TranscriptionUsage.id == reservation.ledger_id,
            )
        )
        buckets = list(
            db.scalars(
                select(TranscriptionUsageBucket).where(
                    TranscriptionUsageBucket.usage_date == reservation.usage_date,
                )
            )
        )

    assert row is not None
    assert row.outcome == "rejected"
    assert row.actual_usage_units is None
    assert row.rate_limit_metadata == {"x_ratelimit_remaining_requests": "0"}
    assert len(buckets) == 2
    assert all(bucket.reserved_units == 0 for bucket in buckets)
    assert all(bucket.consumed_units == 0 for bucket in buckets)
    assert next(bucket for bucket in buckets if bucket.provider == "groq").blocked_until


def test_usage_records_estimates_without_labeling_them_actual(
    auth_engine: Engine,
) -> None:
    user_id, lecture_id = _create_owned_lecture(auth_engine)
    with Session(auth_engine) as db:
        ledger = TranscriptionUsageLedger(db, _settings())
        reservation = _reserve(
            ledger,
            user_id,
            lecture_id,
            provider="cloudflare",
            duration=60,
        )
        result = TranscriptionResult(
            text="অসমীয়া",
            language="as",
            segments=(),
            provider="cloudflare",
            model="@cf/openai/whisper-large-v3-turbo",
            provider_request_id="cf-ray-1",
        )
        ledger.settle(reservation, outcome="succeeded", result=result)
        row = db.scalar(
            select(TranscriptionUsage).where(
                TranscriptionUsage.id == reservation.ledger_id,
            )
        )
        buckets = list(
            db.scalars(
                select(TranscriptionUsageBucket).where(
                    TranscriptionUsageBucket.usage_date == reservation.usage_date,
                )
            )
        )

    assert row is not None
    assert row.provider_request_id == "cf-ray-1"
    assert row.estimated_usage_units == 47
    assert row.actual_usage_units is None
    assert row.actual_usage_source is None
    assert all(bucket.reserved_units == 0 for bucket in buckets)
    assert next(bucket for bucket in buckets if bucket.provider == "cloudflare").consumed_units == 47


def test_per_student_budget_applies_across_providers(
    auth_engine: Engine,
) -> None:
    user_id, lecture_id = _create_owned_lecture(auth_engine)
    with Session(auth_engine) as db:
        ledger = TranscriptionUsageLedger(
            db,
            _settings(transcription_user_daily_audio_seconds=10),
        )
        _reserve(ledger, user_id, lecture_id, duration=8)
        with pytest.raises(TranscriptionUsageLimitExceeded) as raised:
            _reserve(
                ledger,
                user_id,
                lecture_id,
                provider="cloudflare",
                duration=5,
                attempt=2,
            )

    assert raised.value.scope == "student"
    assert not raised.value.fallback_safe


def test_duplicate_attempt_does_not_double_reserve_usage(
    auth_engine: Engine,
) -> None:
    user_id, lecture_id = _create_owned_lecture(auth_engine)
    with Session(auth_engine) as db:
        ledger = TranscriptionUsageLedger(db, _settings())
        reservation = _reserve(ledger, user_id, lecture_id)
        with pytest.raises(TranscriptionUsageError):
            _reserve(ledger, user_id, lecture_id)
        bucket = db.scalar(
            select(TranscriptionUsageBucket).where(
                TranscriptionUsageBucket.scope_key == f"user:{user_id.hex}",
                TranscriptionUsageBucket.usage_date == reservation.usage_date,
            )
        )

    assert bucket is not None
    assert bucket.reserved_units == 15
    assert bucket.consumed_units == 0


def test_utc_daily_buckets_reset_at_midnight(
    auth_engine: Engine,
) -> None:
    user_id, lecture_id = _create_owned_lecture(auth_engine)
    with Session(auth_engine) as db:
        ledger = TranscriptionUsageLedger(
            db,
            _settings(transcription_user_daily_audio_seconds=10),
        )
        first_day = datetime(2027, 1, 2, 23, 59, tzinfo=timezone.utc)
        first = _reserve(
            ledger,
            user_id,
            lecture_id,
            duration=8,
            now=first_day,
        )
        next_day = _reserve(
            ledger,
            user_id,
            lecture_id,
            duration=8,
            attempt=2,
            now=first_day + timedelta(minutes=2),
        )
        dates = set(
            db.scalars(
                select(TranscriptionUsageBucket.usage_date).where(
                    TranscriptionUsageBucket.scope_key == f"user:{user_id.hex}",
                )
            )
        )

    assert first.usage_date.isoformat() == "2027-01-02"
    assert next_day.usage_date.isoformat() == "2027-01-03"
    assert dates == {first.usage_date, next_day.usage_date}


def test_concurrent_reservations_cannot_overbook_student_budget(
    tmp_path: Path,
) -> None:
    engine = create_database_engine(
        _settings(
            database_url=f"sqlite+pysqlite:///{tmp_path / 'usage.sqlite'}",
            transcription_user_daily_audio_seconds=10,
        )
    )
    Base.metadata.create_all(engine)
    user_id, lecture_id = _create_owned_lecture(engine)
    barrier = Barrier(2)

    def reserve(attempt: int) -> str:
        with Session(engine) as db:
            barrier.wait()
            try:
                _reserve(
                    TranscriptionUsageLedger(
                        db,
                        _settings(
                            transcription_user_daily_audio_seconds=10,
                        ),
                    ),
                    user_id,
                    lecture_id,
                    duration=8,
                    attempt=attempt,
                )
                return "reserved"
            except TranscriptionUsageLimitExceeded:
                return "limited"
            except TranscriptionUsageError:
                return "serialization_error"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(reserve, (1, 2)))
        with Session(engine) as db:
            bucket = db.scalar(
                select(TranscriptionUsageBucket).where(
                    TranscriptionUsageBucket.scope_key == f"user:{user_id.hex}",
                    TranscriptionUsageBucket.provider == "all",
                )
            )
    finally:
        engine.dispose()

    assert bucket is not None
    assert bucket.reserved_units + bucket.consumed_units <= 10
    assert outcomes.count("reserved") == 1
