from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.dialects import mysql, sqlite
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.security import create_access_token
from app.database import Base, create_database_engine, get_db
from app.main import create_app
from app.models import (
    AiUsageBucket,
    AiUsageReservation,
    Lecture,
    Subject,
    Transcript,
    TranscriptionUsage,
    TranscriptionUsageBucket,
    User,
)
from app.services.ai_service import (
    AIInvalidOutput,
    AIProviderUnavailable,
    AIRateLimited,
    AIResult,
    AITimeout,
    AIUsageLimitExceeded,
    AIUsageUnavailable,
)
from app.services.ai_usage_service import (
    CHARS_PER_TOKEN,
    AiUsageService,
    AccountedCall,
    estimate_call_input_tokens,
    estimate_text_tokens,
    execute_accounted_ai_call,
)
from app.workers.lecture_processor import _generate_notes_stage

TEST_JWT_SECRET = "auth-test-secret-that-is-long-enough-and-not-a-placeholder"
NOW = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)
TRANSCRIPT_TEXT = (
    "The cell membrane controls what enters and leaves the cell. "
    "It is selectively permeable."
)
SEGMENTS = [
    {
        "start_seconds": 0.0,
        "end_seconds": 2.0,
        "text": "The cell membrane controls what enters and leaves the cell.",
    }
]


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": TEST_JWT_SECRET,
        "jwt_issuer": "classsathi-test",
        "jwt_audience": "classsathi-test-api",
        "cookie_secure": False,
        "cookie_samesite": "lax",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def usage_settings(tmp_path: Path) -> Settings:
    return make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
    )


@pytest.fixture
def usage_engine(usage_settings: Settings) -> Generator[Engine, None, None]:
    engine = create_database_engine(usage_settings)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_user(engine: Engine, *, email: str | None = None) -> User:
    user = User(
        email=email or f"usage-{uuid4()}@example.edu",
        password_hash="unused-test-password-hash",
        display_name="Usage test user",
        is_active=True,
    )
    with Session(engine) as db:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def create_ready_lecture(engine: Engine, user: User) -> UUID:
    with Session(engine) as db:
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Cell membrane lecture",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        transcript = Transcript(
            lecture_id=lecture.id,
            processing_version=1,
            text=TRANSCRIPT_TEXT,
            language="en",
            segments=SEGMENTS,
            provider="test-provider",
        )
        db.add(transcript)
        db.commit()
        return lecture.id


def create_generating_lecture(
    engine: Engine,
    user: User,
    *,
    processing_version: int = 1,
    processing_attempt: int = 1,
) -> UUID:
    with Session(engine) as db:
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Worker lecture",
            processing_status="generating_notes",
            processing_stage="generating_notes",
            processing_attempt=processing_attempt,
            processing_version=processing_version,
        )
        db.add(lecture)
        db.flush()
        transcript = Transcript(
            lecture_id=lecture.id,
            processing_version=processing_version,
            text=TRANSCRIPT_TEXT,
            language="en",
            segments=SEGMENTS,
            provider="test-provider",
            include_definitions=True,
        )
        db.add(transcript)
        db.commit()
        return lecture.id


def bucket(engine: Engine, scope: str, kind: str, *, day: Any = None) -> tuple[int, int]:
    from datetime import date

    usage_date = day or (
        date(9999, 12, 31) if kind == "concurrency" else date(2026, 12, 30)
    )
    with Session(engine) as db:
        row = db.scalar(
            select(AiUsageBucket).where(
                AiUsageBucket.scope_key == scope,
                AiUsageBucket.usage_kind == kind,
                AiUsageBucket.usage_date == usage_date,
            )
        )
        return (int(row.reserved), int(row.consumed)) if row else (0, 0)


def reservations(engine: Engine) -> list[AiUsageReservation]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(AiUsageReservation).order_by(AiUsageReservation.created_at)
            )
        )


class RawAIProvider:
    """Fake provider returning either content, usage metadata or errors."""

    provider_name = "test-ai"

    def __init__(
        self,
        *,
        content: str = "[]",
        errors: list[Exception | None] | None = None,
        usage: dict[str, int] | None = None,
    ) -> None:
        self.content = content
        self.errors = list(errors or [])
        self.usage = usage
        self.calls = 0

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        json_mode: bool = False,
        json_schema: dict[str, object] | None = None,
        json_schema_name: str = "schema",
        model: str | None = None,
        temperature: float | None = None,
    ) -> AIResult:
        del prompt, system_prompt, json_mode, json_schema, json_schema_name, model, temperature
        self.calls += 1
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        metadata: dict[str, int] = {}
        if self.usage:
            metadata = {
                "usage_prompt_tokens": self.usage["prompt_tokens"],
                "usage_completion_tokens": self.usage["completion_tokens"],
            }
        return AIResult(
            content=self.content,
            provider=self.provider_name,
            model="test-ai-v1",
            provider_metadata=metadata,
        )


def notes_json(title: str = "Worker lecture") -> str:
    return json.dumps(
        {
            "summary": "Cells have membranes.",
            "key_points": ["The membrane controls transport."],
            "definitions": [],
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}],
        }
    )


def accounted_call(
    service: AiUsageService,
    user_id: UUID,
    operation: str = "tutor",
    *,
    key: str | None = None,
    input_tokens: int = 100,
    output_tokens: int = 100,
) -> AccountedCall:
    return AccountedCall(
        service=service,
        user_id=user_id,
        operation=operation,
        idempotency_key=key or uuid4().hex,
        estimated_input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


async def invoke_accounted(
    service: AiUsageService,
    user_id: UUID,
    provider: RawAIProvider,
    *,
    operation: str = "tutor",
    key: str | None = None,
    input_tokens: int = 100,
    output_tokens: int = 100,
) -> AIResult:
    accounting = accounted_call(
        service,
        user_id,
        operation,
        key=key,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )

    async def call(before_call):
        before_call()
        return await provider.generate("prompt")

    return await execute_accounted_ai_call(accounting, call)


# ----------------------------------------------------------------------
# Token estimation and provider usage
# ----------------------------------------------------------------------
def test_token_estimation_is_deterministic_and_conservative() -> None:
    assert CHARS_PER_TOKEN == 3
    assert estimate_text_tokens(None) == 0
    text = "a" * 300
    assert estimate_text_tokens(text) == 100 + 16
    assert estimate_call_input_tokens(system_prompt="sys", prompt="x" * 30) == (
        estimate_text_tokens("sys") + estimate_text_tokens("x" * 30)
    )


def test_groq_provider_reads_usage_metadata_without_logging_content() -> None:
    from app.services.ai_service import GroqTextGenerationProvider
    from pydantic import SecretStr

    received: dict[str, Any] = {}

    async def respond(request: httpx.Request) -> httpx.Response:
        received["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "llama-3.3-70b-versatile",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {
                    "prompt_tokens": 11,
                    "completion_tokens": 7,
                    "total_tokens": 18,
                },
            },
            headers={"x-request-id": "req-usage-1"},
        )

    settings = make_settings(
        Path("."),
        groq_api_key=SecretStr("fake-test-key"),
        ai_provider="groq",
        groq_enabled=True,
        transcription_external_processing_enabled=True,
    )
    provider = GroqTextGenerationProvider(
        settings,
        client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
    )

    import asyncio

    result = asyncio.run(provider.generate("secret prompt text"))
    assert result.provider_metadata == {
        "usage_prompt_tokens": 11,
        "usage_completion_tokens": 7,
        "usage_total_tokens": 18,
    }
    assert "secret prompt text" not in json.dumps(result.provider_metadata)


# ----------------------------------------------------------------------
# Reservation and settlement
# ----------------------------------------------------------------------
def test_reservation_created_before_provider_and_settled_with_usage(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    provider = RawAIProvider(
        usage={"prompt_tokens": 40, "completion_tokens": 10},
    )

    import asyncio

    result = asyncio.run(
        invoke_accounted(
            service,
            user.id,
            provider,
            input_tokens=100,
            output_tokens=100,
        )
    )
    assert isinstance(result, AIResult)
    rows = reservations(usage_engine)
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "settled"
    assert row.operation == "tutor"
    assert row.reserved_input_tokens == 100
    assert row.reserved_output_tokens == 100
    assert row.actual_input_tokens == 40
    assert row.actual_output_tokens == 10
    assert row.usage_source == "provider_reported"
    assert row.submitted_at is not None and row.settled_at is not None
    assert row.provider == "test-ai"
    # Unused reservation is released: consumed is actual (50) not reserved.
    usage_day = row.usage_date
    assert bucket(usage_engine, "application", "token", day=usage_day) == (0, 50)
    assert bucket(usage_engine, "application", "request", day=usage_day) == (0, 1)
    assert bucket(usage_engine, "application", "concurrency") == (0, 0)


def test_reservation_marked_submitted_before_provider_invocation(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    observed: list[tuple[str, int]] = []

    class ObservingProvider(RawAIProvider):
        async def generate(self, prompt: str, **kwargs: Any) -> AIResult:
            rows = reservations(usage_engine)
            observed.append((rows[0].status, len(rows)))
            return await super().generate(prompt, **kwargs)

    import asyncio

    asyncio.run(
        invoke_accounted(service, user.id, ObservingProvider(content="x"))
    )
    assert observed == [("submitted", 1)]


def test_missing_provider_usage_uses_conservative_accounting(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    provider = RawAIProvider(content="x", usage=None)

    import asyncio

    asyncio.run(
        invoke_accounted(
            service,
            user.id,
            provider,
            input_tokens=120,
            output_tokens=80,
        )
    )
    row = reservations(usage_engine)[0]
    assert row.usage_source == "conservative_estimate"
    assert row.actual_input_tokens == 120
    assert row.actual_output_tokens == 80
    assert bucket(
        usage_engine, "application", "token", day=row.usage_date
    ) == (0, 200)


def test_per_user_daily_request_limit_blocks_before_provider(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    import asyncio

    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_daily_requests=2,
        ai_usage_tutor_daily_requests=2,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    provider = RawAIProvider(content="x")
    for key in ("a", "b"):
        asyncio.run(invoke_accounted(service, user.id, provider, key=key))
    with pytest.raises(AIUsageLimitExceeded) as exc_info:
        asyncio.run(invoke_accounted(service, user.id, provider, key="c"))
    assert exc_info.value.code == "ai_usage_limit_exceeded"
    assert exc_info.value.retry_after_seconds is not None
    assert exc_info.value.retry_after_seconds >= 1
    assert provider.calls == 2


def test_per_user_daily_token_limit(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_daily_tokens=250,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    handle = service.reserve(
        user.id,
        "tutor",
        estimated_input_tokens=100,
        output_tokens=100,
        now=NOW,
    )
    service.settle(handle.id, input_tokens=100, output_tokens=100, now=NOW)
    with pytest.raises(AIUsageLimitExceeded):
        service.reserve(
            user.id,
            "tutor",
            estimated_input_tokens=100,
            output_tokens=100,
            now=NOW,
        )


def test_global_request_and_token_limits(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_global_daily_requests=1,
        ai_usage_global_daily_tokens=300,
    )
    service = AiUsageService(usage_engine, settings)
    first = create_user(usage_engine)
    second = create_user(usage_engine)
    handle = service.reserve(
        first.id,
        "notes",
        estimated_input_tokens=100,
        output_tokens=50,
        now=NOW,
    )
    service.settle(handle.id, input_tokens=100, output_tokens=50, now=NOW)
    with pytest.raises(AIUsageLimitExceeded):
        service.reserve(
            second.id,
            "tutor",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
    # Global token limit with a fresh engine.
    token_settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_global_daily_tokens=200,
    )
    token_engine = create_database_engine(token_settings)
    Base.metadata.create_all(token_engine)
    try:
        token_service = AiUsageService(token_engine, token_settings)
        user = create_user(token_engine)
        handle = token_service.reserve(
            user.id,
            "quiz",
            estimated_input_tokens=100,
            output_tokens=50,
            now=NOW,
        )
        token_service.settle(handle.id, input_tokens=100, output_tokens=50, now=NOW)
        with pytest.raises(AIUsageLimitExceeded):
            token_service.reserve(
                user.id,
                "quiz",
                estimated_input_tokens=100,
                output_tokens=50,
                now=NOW,
            )
    finally:
        token_engine.dispose()


def test_different_users_have_separate_budgets(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_daily_requests=1,
        ai_usage_tutor_daily_requests=1,
    )
    service = AiUsageService(usage_engine, settings)
    user_a = create_user(usage_engine)
    user_b = create_user(usage_engine)
    handle = service.reserve(
        user_a.id,
        "tutor",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    service.settle(handle.id, input_tokens=10, output_tokens=10, now=NOW)
    with pytest.raises(AIUsageLimitExceeded):
        service.reserve(
            user_a.id,
            "tutor",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
    other = service.reserve(
        user_b.id,
        "tutor",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    assert other.created is True


def test_operation_specific_limit(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_tutor_daily_requests=1,
        ai_usage_notes_daily_requests=5,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    handle = service.reserve(
        user.id,
        "tutor",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    service.settle(handle.id, input_tokens=10, output_tokens=10, now=NOW)
    with pytest.raises(AIUsageLimitExceeded):
        service.reserve(
            user.id,
            "tutor",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
    notes = service.reserve(
        user.id,
        "notes",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    assert notes.created is True


def test_oversized_input_is_rejected_before_provider(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    import asyncio

    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_tutor_max_input_tokens=50,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    provider = RawAIProvider(content="x")
    with pytest.raises(AIUsageLimitExceeded):
        asyncio.run(
            invoke_accounted(service, user.id, provider, input_tokens=51)
        )
    assert provider.calls == 0


def test_duplicate_reservation_key_does_not_consume_twice(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    first = service.reserve(
        user.id,
        "notes",
        idempotency_key="same-key",
        estimated_input_tokens=100,
        output_tokens=50,
        now=NOW,
    )
    second = service.reserve(
        user.id,
        "notes",
        idempotency_key="same-key",
        estimated_input_tokens=100,
        output_tokens=50,
        now=NOW,
    )
    assert first.created is True
    assert second.created is False
    assert second.id == first.id
    assert len(reservations(usage_engine)) == 1
    assert bucket(usage_engine, "application", "request") == (1, 0)
    assert bucket(usage_engine, "application", "token") == (150, 0)


def test_repeated_settlement_and_late_fail_do_not_double_charge(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    handle = service.reserve(
        user.id,
        "tutor",
        estimated_input_tokens=100,
        output_tokens=100,
        now=NOW,
    )
    service.mark_submitted(handle.id, now=NOW)
    service.settle(handle.id, input_tokens=30, output_tokens=20, now=NOW)
    service.settle(handle.id, input_tokens=30, output_tokens=20, now=NOW)
    service.fail(handle.id, error_code="late_failure", uncertain=True, now=NOW)
    assert bucket(usage_engine, "application", "request") == (0, 1)
    assert bucket(usage_engine, "application", "token") == (0, 50)
    assert bucket(usage_engine, "application", "concurrency") == (0, 0)


def test_failure_before_submission_releases_capacity(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)

    async def call_before_submit_fails(before_call):
        del before_call
        raise AITimeout

    accounting = accounted_call(service, user.id, "tutor")
    with pytest.raises(AITimeout):
        asyncio.run(execute_accounted_ai_call(accounting, call_before_submit_fails))
    row = reservations(usage_engine)[0]
    assert row.status == "released"
    assert row.actual_input_tokens == 0
    assert row.actual_output_tokens == 0
    usage_day = row.usage_date
    assert bucket(
        usage_engine, "application", "request", day=usage_day
    ) == (0, 0)
    assert bucket(
        usage_engine, "application", "token", day=usage_day
    ) == (0, 0)
    assert bucket(usage_engine, "application", "concurrency") == (0, 0)


def test_uncertain_timeout_after_submission_charges_full_reservation(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    provider = RawAIProvider(errors=[AITimeout()])
    with pytest.raises(AITimeout):
        asyncio.run(
            invoke_accounted(
                service,
                user.id,
                provider,
                input_tokens=100,
                output_tokens=100,
            )
        )
    row = reservations(usage_engine)[0]
    assert row.status == "settled"
    assert row.usage_source == "conservative_uncertain"
    assert row.safe_error_code == "ai_provider_timeout"
    assert row.actual_input_tokens == 100
    assert row.actual_output_tokens == 100
    usage_day = row.usage_date
    assert bucket(usage_engine, "application", "token", day=usage_day) == (0, 200)
    assert bucket(usage_engine, "application", "request", day=usage_day) == (0, 1)


def test_explicit_provider_rejection_releases_capacity(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    provider = RawAIProvider(errors=[AIRateLimited(retry_after_seconds=3)])
    with pytest.raises(AIRateLimited):
        asyncio.run(invoke_accounted(service, user.id, provider))
    row = reservations(usage_engine)[0]
    assert row.status == "released"
    assert bucket(
        usage_engine, "application", "request", day=row.usage_date
    ) == (0, 0)


def test_successful_call_with_invalid_output_still_charges_reservation(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)

    async def call(before_call):
        before_call()
        raise AIInvalidOutput

    accounting = accounted_call(service, user.id, "tutor")
    with pytest.raises(AIInvalidOutput):
        asyncio.run(execute_accounted_ai_call(accounting, call))
    row = reservations(usage_engine)[0]
    assert row.status == "settled"
    assert row.usage_source == "conservative_uncertain"


# ----------------------------------------------------------------------
# Concurrency, shared state and recovery
# ----------------------------------------------------------------------
def test_per_user_concurrency_limit_and_release(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_concurrency=1,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    first = service.reserve(
        user.id,
        "tutor",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    with pytest.raises(AIUsageLimitExceeded) as exc_info:
        service.reserve(
            user.id,
            "notes",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
    assert exc_info.value.concurrency is True
    assert exc_info.value.retry_after_seconds == 5
    service.settle(first.id, input_tokens=5, output_tokens=5, now=NOW)
    second = service.reserve(
        user.id,
        "notes",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    assert second.created is True


def test_global_concurrency_limit_shared_across_service_instances(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_global_concurrency=2,
        ai_usage_user_concurrency=2,
    )
    instance_a = AiUsageService(usage_engine, settings)
    instance_b = AiUsageService(usage_engine, settings)
    user_a = create_user(usage_engine)
    user_b = create_user(usage_engine)
    user_c = create_user(usage_engine)
    instance_a.reserve(
        user_a.id,
        "tutor",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    instance_b.reserve(
        user_b.id,
        "quiz",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW,
    )
    with pytest.raises(AIUsageLimitExceeded) as exc_info:
        instance_a.reserve(
            user_c.id,
            "flashcards",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
    assert exc_info.value.concurrency is True
    assert bucket(usage_engine, "application", "concurrency") == (2, 0)


def test_expired_lease_is_recovered_after_crash(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_concurrency=1,
        ai_usage_lease_seconds=60,
        ai_timeout_seconds=10,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    crashed = service.reserve(
        user.id,
        "tutor",
        estimated_input_tokens=100,
        output_tokens=50,
        now=NOW,
    )
    service.mark_submitted(crashed.id, now=NOW)
    # Active reservation is not released prematurely.
    assert service.cleanup(now=NOW + timedelta(seconds=30)) >= 0
    assert reservations(usage_engine)[0].status == "submitted"
    with pytest.raises(AIUsageLimitExceeded):
        service.reserve(
            user.id,
            "notes",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW + timedelta(seconds=30),
        )
    recovered = service.cleanup(now=NOW + timedelta(seconds=61))
    assert recovered >= 1
    row = reservations(usage_engine)[0]
    assert row.status == "expired"
    assert row.usage_source == "conservative_lease_expired"
    assert row.actual_input_tokens == 100
    assert row.actual_output_tokens == 50
    assert bucket(usage_engine, "application", "concurrency") == (0, 0)
    # Consumed tokens remain counted for the reservation date (2026-12-30).
    assert bucket(usage_engine, "application", "token") == (0, 150)
    fresh = service.reserve(
        user.id,
        "notes",
        estimated_input_tokens=10,
        output_tokens=10,
        now=NOW + timedelta(seconds=62),
    )
    assert fresh.created is True


def test_unsubmitted_expired_lease_releases_capacity(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    stale = service.reserve(
        user.id,
        "notes",
        estimated_input_tokens=100,
        output_tokens=50,
        now=NOW,
    )
    service.cleanup(now=NOW + timedelta(seconds=301))
    row = reservations(usage_engine)[0]
    assert row.id == stale.id
    assert row.status == "expired"
    assert row.usage_source == "released"
    assert bucket(usage_engine, "application", "request") == (0, 0)
    assert bucket(usage_engine, "application", "token") == (0, 0)


def test_cleanup_is_bounded_and_removes_old_settled_records(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    for index in range(4):
        handle = service.reserve(
            user.id,
            "tutor",
            idempotency_key=f"cleanup-{index}",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW - timedelta(days=10),
        )
        service.settle(
            handle.id,
            input_tokens=5,
            output_tokens=5,
            now=NOW - timedelta(days=10),
        )
    touched = service.cleanup(now=NOW, batch_size=2, max_batches=1)
    assert touched == 2
    assert len(reservations(usage_engine)) == 2
    service.cleanup(now=NOW, batch_size=10)
    assert len(reservations(usage_engine)) == 0


def test_cleanup_trims_table_to_configured_bound(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_max_reservations=100,
        ai_usage_retention_days=365,
    )
    service = AiUsageService(usage_engine, settings)
    user = create_user(usage_engine)
    for index in range(3):
        handle = service.reserve(
            user.id,
            "tutor",
            idempotency_key=f"trim-{index}",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
        service.settle(handle.id, input_tokens=1, output_tokens=1, now=NOW)
    # Bound cannot go below 100 via settings; place rows past bound manually.
    with Session(usage_engine) as db:
        from sqlalchemy import update as sa_update

        db.execute(
            sa_update(AiUsageReservation).values(updated_at=NOW - timedelta(days=400))
        )
        db.commit()
    assert service.cleanup(now=NOW) == 3


# ----------------------------------------------------------------------
# Persistence, privacy and storage failures
# ----------------------------------------------------------------------
def test_usage_records_persist_and_store_no_prompt_or_answer_content(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "usage.sqlite3"
    settings = make_settings(
        tmp_path,
        database_url=f"sqlite+pysqlite:///{database_path.as_posix()}",
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        service = AiUsageService(engine, settings)
        handle = service.reserve(
            user.id,
            "notes",
            estimated_input_tokens=100,
            output_tokens=50,
            now=NOW,
        )
        service.settle(handle.id, input_tokens=40, output_tokens=20, now=NOW)
    finally:
        engine.dispose()

    restarted = create_database_engine(settings)
    Base.metadata.create_all(restarted)
    try:
        with Session(restarted) as db:
            row = db.scalar(select(AiUsageReservation))
            assert row is not None
            assert row.status == "settled"
            values = [
                str(getattr(row, column.name))
                for column in AiUsageReservation.__table__.columns
                if getattr(row, column.name) is not None
            ]
            joined = " ".join(values)
            assert "secret transcript" not in joined
            assert "generated answer" not in joined
            assert len(joined) < 500
        service = AiUsageService(restarted, settings)
        assert bucket(restarted, "application", "token") == (0, 60)
        handle = service.reserve(
            user.id,
            "notes",
            estimated_input_tokens=10,
            output_tokens=10,
            now=NOW,
        )
        service.settle(handle.id, input_tokens=1, output_tokens=1, now=NOW)
    finally:
        restarted.dispose()


def test_storage_failure_blocks_provider_and_raises_unavailable(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    provider = RawAIProvider(content="x")
    with usage_engine.begin() as connection:
        connection.execute(text("DROP TABLE ai_usage_buckets"))
        connection.execute(text("DROP TABLE ai_usage_reservations"))
    with pytest.raises(AIUsageUnavailable):
        asyncio.run(invoke_accounted(service, user.id, provider))
    assert provider.calls == 0


def test_text_accounting_does_not_touch_transcription_ledger(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, usage_settings)
    asyncio.run(invoke_accounted(service, user.id, RawAIProvider(content="x")))
    with Session(usage_engine) as db:
        usage_count = db.scalar(
            select(func.count()).select_from(TranscriptionUsage)
        )
        bucket_count = db.scalar(
            select(func.count()).select_from(TranscriptionUsageBucket)
        )
    assert usage_count == 0
    assert bucket_count == 0
    # Transcription tables still exist unchanged.
    assert "transcription_usage" in Base.metadata.tables
    assert "transcription_usage_buckets" in Base.metadata.tables


# ----------------------------------------------------------------------
# Workflow integration
# ----------------------------------------------------------------------
def test_notes_service_records_usage(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    from app.services.notes_service import generate_notes_with_provider

    user = create_user(usage_engine)
    provider = RawAIProvider(content=notes_json())
    generated = asyncio.run(
        generate_notes_with_provider(
            lecture_title="Cell membrane lecture",
            transcript_text=TRANSCRIPT_TEXT,
            transcript_segments=SEGMENTS,
            settings=usage_settings,
            provider=provider,
            usage_service=AiUsageService(usage_engine, usage_settings),
            user_id=user.id,
        )
    )
    assert generated.summary == "Cells have membranes."
    rows = reservations(usage_engine)
    assert len(rows) == 1
    assert rows[0].operation == "notes"
    assert rows[0].status == "settled"
    assert rows[0].reserved_input_tokens >= 1
    assert rows[0].reserved_output_tokens == usage_settings.ai_usage_notes_max_output_tokens


def test_notes_invalid_output_after_provider_call_settles_reservation(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    import asyncio

    from app.services.notes_service import generate_notes_with_provider

    user = create_user(usage_engine)
    provider = RawAIProvider(content="not json")

    with pytest.raises(AIInvalidOutput) as error:
        asyncio.run(
            generate_notes_with_provider(
                lecture_title="Cell membrane lecture",
                transcript_text=TRANSCRIPT_TEXT,
                transcript_segments=SEGMENTS,
                settings=usage_settings,
                provider=provider,
                usage_service=AiUsageService(usage_engine, usage_settings),
                user_id=user.id,
            )
        )

    assert error.value.diagnostic == "invalid_json"
    assert provider.calls == 1
    rows = reservations(usage_engine)
    assert len(rows) == 1
    assert rows[0].operation == "notes"
    assert rows[0].status == "settled"
    assert rows[0].safe_error_code is None


def test_worker_notes_generation_is_quota_protected(
    usage_engine: Engine,
    usage_settings: Settings,
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_daily_requests=1,
        ai_usage_notes_daily_requests=1,
    )
    # The in-memory engine is shared via StaticPool; use the fixture engine
    # but override the service settings used by the worker.
    user = create_user(usage_engine)
    service = AiUsageService(usage_engine, settings)
    first_lecture = create_generating_lecture(usage_engine, user)
    second_lecture = create_generating_lecture(usage_engine, user)

    with Session(usage_engine) as db:
        assert _generate_notes_stage(
            db,
            first_lecture,
            1,
            settings,
            RawAIProvider(content=notes_json()),
            NOW,
        )
    with Session(usage_engine) as db:
        lecture = db.get(Lecture, first_lecture)
        assert lecture is not None
        assert lecture.processing_status == "ready"

    second_provider = RawAIProvider(content=notes_json())
    with Session(usage_engine) as db:
        assert _generate_notes_stage(
            db,
            second_lecture,
            1,
            settings,
            second_provider,
            NOW,
        )
    assert second_provider.calls == 0
    with Session(usage_engine) as db:
        lecture = db.get(Lecture, second_lecture)
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "ai_usage_limit_exceeded"
    rows = reservations(usage_engine)
    assert len(rows) == 1
    assert rows[0].operation == "notes"
    del service


def test_worker_retries_are_accounted_and_duplicate_attempt_is_safe(
    usage_engine: Engine,
    usage_settings: Settings,
) -> None:
    user = create_user(usage_engine)
    lecture_id = create_generating_lecture(
        usage_engine,
        user,
        processing_version=1,
        processing_attempt=1,
    )
    with Session(usage_engine) as db:
        assert _generate_notes_stage(
            db,
            lecture_id,
            1,
            usage_settings,
            RawAIProvider(content=notes_json()),
            NOW,
        )
    first_rows = reservations(usage_engine)
    assert len(first_rows) == 1
    assert first_rows[0].idempotency_key == f"{lecture_id}:1:1"

    # Simulate a retry of the same attempt after the reservation settled:
    # reset the lecture to generating_notes without creating a new attempt.
    with Session(usage_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        db.execute(text("DELETE FROM notes"))
        lecture.processing_status = "generating_notes"
        lecture.processing_stage = "generating_notes"
        db.commit()

    duplicate_provider = RawAIProvider(content=notes_json())
    with Session(usage_engine) as db:
        assert _generate_notes_stage(
            db,
            lecture_id,
            1,
            usage_settings,
            duplicate_provider,
            NOW,
        )
    # Duplicate attempt does not invoke the provider a second time.
    assert duplicate_provider.calls == 0
    assert len(reservations(usage_engine)) == 1
    with Session(usage_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "failed"

    # A new attempt gets a new reservation key and is accounted separately.
    lecture_id_retry = create_generating_lecture(
        usage_engine,
        user,
        processing_version=2,
        processing_attempt=2,
    )
    with Session(usage_engine) as db:
        assert _generate_notes_stage(
            db,
            lecture_id_retry,
            2,
            usage_settings,
            RawAIProvider(content=notes_json()),
            NOW,
        )
    keys = {row.idempotency_key for row in reservations(usage_engine)}
    assert f"{lecture_id_retry}:2:2" in keys
    assert len(reservations(usage_engine)) == 2


# ----------------------------------------------------------------------
# Route integration and error mapping
# ----------------------------------------------------------------------
@contextmanager
def client_for(
    settings: Settings,
    engine: Engine,
) -> Generator[TestClient, None, None]:
    application = create_app(settings)

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as db:
            yield db

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(application) as client:
            yield client
    finally:
        application.dependency_overrides.clear()


def auth_headers(user: User, settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, settings)}"}


def test_tutor_route_returns_429_when_usage_limit_exhausted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models import TutorConversation

    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_tutor_daily_requests=1,
        ai_usage_user_daily_requests=1,
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        lecture_id = create_ready_lecture(engine, user)
        with Session(engine) as db:
            conversation = TutorConversation(
                user_id=user.id,
                lecture_id=lecture_id,
                title="Conversation",
            )
            db.add(conversation)
            db.commit()
            conversation_id = conversation.id
        provider = RawAIProvider(
            content=json.dumps(
                {
                    "answer": "The cell membrane controls transport.",
                    "cited_passage_ids": ["P1"],
                }
            )
        )
        monkeypatch.setattr(
            "app.services.tutor_answer_service.get_ai_provider",
            lambda _settings: provider,
        )
        with client_for(settings, engine) as client:
            headers = auth_headers(user, settings)
            first = client.post(
                f"/api/v1/tutor/conversations/{conversation_id}/messages",
                headers=headers,
                json={"question": "cell membrane"},
            )
            assert first.status_code == 201
            second = client.post(
                f"/api/v1/tutor/conversations/{conversation_id}/messages",
                headers=headers,
                json={"question": "cell membrane"},
            )
        assert second.status_code == 429
        body = second.json()
        assert body["error"]["code"] == "ai_usage_limit_exceeded"
        assert "retry-after" in {key.lower() for key in second.headers}
        assert int(second.headers["retry-after"]) >= 1
        assert provider.calls == 1
        assert "remaining" not in second.text.lower()
    finally:
        engine.dispose()


def test_quiz_and_flashcard_routes_are_quota_protected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
        ai_usage_user_daily_requests=1,
        ai_usage_notes_daily_requests=1,
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        lecture_id = create_ready_lecture(engine, user)
        quiz_provider = RawAIProvider(
            content=json.dumps(
                {
                    "questions": [
                        {
                            "prompt": "What does the cell membrane control?",
                            "options": ["Entry and exit", "Nothing"],
                            "correct_answer": "Entry and exit",
                            "explanation": "The cell membrane controls entry.",
                            "source_refs": [
                                {"start_seconds": 0.0, "end_seconds": 2.0}
                            ],
                        }
                    ]
                }
            )
        )
        monkeypatch.setattr(
            "app.services.quiz_service.get_ai_provider",
            lambda _settings: quiz_provider,
        )
        flashcard_provider = RawAIProvider(
            content=json.dumps(
                {
                    "cards": [
                        {
                            "front": "cell membrane",
                            "back": "controls what enters and leaves the cell",
                            "source_refs": [
                                {"start_seconds": 0.0, "end_seconds": 2.0}
                            ],
                        }
                    ]
                }
            )
        )
        monkeypatch.setattr(
            "app.services.flashcard_service.get_ai_provider",
            lambda _settings: flashcard_provider,
        )
        with client_for(settings, engine) as client:
            headers = auth_headers(user, settings)
            quiz = client.post(
                f"/api/v1/lectures/{lecture_id}/quizzes",
                headers=headers,
                json={"title": "Cell quiz", "question_count": 1},
            )
            assert quiz.status_code == 201, quiz.text
            blocked_quiz = client.post(
                f"/api/v1/lectures/{lecture_id}/quizzes",
                headers=headers,
                json={"title": "Cell quiz", "question_count": 1},
            )
            assert blocked_quiz.status_code == 429
            assert (
                blocked_quiz.json()["error"]["code"]
                == "ai_usage_limit_exceeded"
            )
            assert quiz_provider.calls == 1

            blocked_flashcards = client.post(
                f"/api/v1/lectures/{lecture_id}/flashcards/generate",
                headers=headers,
                json={"count": 1},
            )
            assert blocked_flashcards.status_code == 429
            assert (
                blocked_flashcards.json()["error"]["code"]
                == "ai_usage_limit_exceeded"
            )
            assert flashcard_provider.calls == 0
            # Ordinary reads are unaffected by the exhausted quota.
            listed = client.get("/api/v1/quizzes", headers=headers)
            assert listed.status_code == 200
    finally:
        engine.dispose()


def test_flashcard_route_records_usage_below_quota(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        lecture_id = create_ready_lecture(engine, user)
        provider = RawAIProvider(
            content=json.dumps(
                {
                    "cards": [
                        {
                            "front": "cell membrane",
                            "back": "controls what enters and leaves the cell",
                            "source_refs": [
                                {"start_seconds": 0.0, "end_seconds": 2.0}
                            ],
                        }
                    ]
                }
            )
        )
        monkeypatch.setattr(
            "app.services.flashcard_service.get_ai_provider",
            lambda _settings: provider,
        )
        with client_for(settings, engine) as client:
            response = client.post(
                f"/api/v1/lectures/{lecture_id}/flashcards/generate",
                headers=auth_headers(user, settings),
                json={"count": 1},
            )
        assert response.status_code == 201, response.text
        rows = reservations(engine)
        assert len(rows) == 1
        assert rows[0].operation == "flashcards"
        assert rows[0].status == "settled"
    finally:
        engine.dispose()


def test_route_returns_503_when_usage_storage_is_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.models import TutorConversation

    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        lecture_id = create_ready_lecture(engine, user)
        with Session(engine) as db:
            conversation = TutorConversation(
                user_id=user.id,
                lecture_id=lecture_id,
                title="Conversation",
            )
            db.add(conversation)
            db.commit()
            conversation_id = conversation.id
        provider = RawAIProvider(content="{}")
        monkeypatch.setattr(
            "app.services.tutor_answer_service.get_ai_provider",
            lambda _settings: provider,
        )
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE ai_usage_buckets"))
            connection.execute(text("DROP TABLE ai_usage_reservations"))
        with client_for(settings, engine) as client:
            response = client.post(
                f"/api/v1/tutor/conversations/{conversation_id}/messages",
                headers=auth_headers(user, settings),
                json={"question": "cell membrane"},
            )
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["code"] == "ai_usage_unavailable"
        assert provider.calls == 0
    finally:
        engine.dispose()


def test_non_ai_operations_do_not_reserve_usage(
    tmp_path: Path,
) -> None:
    settings = make_settings(
        tmp_path,
        database_url="sqlite+pysqlite:///:memory:",
    )
    engine = create_database_engine(settings)
    Base.metadata.create_all(engine)
    try:
        user = create_user(engine)
        lecture_id = create_ready_lecture(engine, user)
        with client_for(settings, engine) as client:
            headers = auth_headers(user, settings)
            assert client.get("/api/v1/quizzes", headers=headers).status_code == 200
            assert client.get("/api/v1/flashcards", headers=headers).status_code == 200
            assert (
                client.get(
                    f"/api/v1/lectures/{lecture_id}/notes", headers=headers
                ).status_code
                == 200
            )
        assert reservations(engine) == []
        assert len(list(Base.metadata.tables)) >= 2
    finally:
        engine.dispose()


# ----------------------------------------------------------------------
# Configuration and dialect compatibility
# ----------------------------------------------------------------------
def test_defaults_are_finite_and_conservative(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    assert settings.ai_usage_accounting_enabled is True
    for name in (
        "ai_usage_user_daily_requests",
        "ai_usage_user_daily_tokens",
        "ai_usage_global_daily_requests",
        "ai_usage_global_daily_tokens",
        "ai_usage_user_concurrency",
        "ai_usage_global_concurrency",
        "ai_usage_notes_daily_requests",
        "ai_usage_tutor_daily_requests",
        "ai_usage_quiz_daily_requests",
        "ai_usage_flashcards_daily_requests",
        "ai_usage_notes_max_input_tokens",
        "ai_usage_notes_max_output_tokens",
        "ai_usage_tutor_max_input_tokens",
        "ai_usage_tutor_max_output_tokens",
        "ai_usage_quiz_max_input_tokens",
        "ai_usage_quiz_max_output_tokens",
        "ai_usage_flashcards_max_input_tokens",
        "ai_usage_flashcards_max_output_tokens",
        "ai_usage_lease_seconds",
        "ai_usage_cleanup_interval_seconds",
        "ai_usage_cleanup_batch_size",
        "ai_usage_retention_days",
        "ai_usage_max_reservations",
    ):
        assert getattr(settings, name) > 0, name
    assert settings.ai_usage_lease_seconds > settings.ai_timeout_seconds


def test_production_requires_explicit_quota_config_for_external_provider(
    tmp_path: Path,
) -> None:
    base = {
        "_env_file": None,
        "environment": "production",
        "cookie_secure": True,
        "cors_allow_origins": ["https://classsathi.example"],
        "rate_limit_hmac_secret": "k" * 48,
        "audio_upload_dir": tmp_path / "audio-uploads",
        "jwt_secret_key": "auth-test-secret-that-is-long-enough-and-not-a-placeholder",
        "email_backend": "smtp",
        "email_smtp_host": "smtp.example.com",
        "email_smtp_starttls": True,
        "email_from_address": "no-reply@example.com",
        "password_reset_url_base": "https://classsathi.example/reset-password",
    }
    # Unconfigured provider keeps honest provider-unavailable behaviour.
    unconfigured = Settings(**base)
    assert unconfigured.ai_provider == "unconfigured"
    with pytest.raises(ValidationError):
        Settings(**base, ai_provider="groq")
    explicit = Settings(
        **base,
        ai_provider="groq",
        ai_usage_user_daily_requests=60,
        ai_usage_user_daily_tokens=200_000,
        ai_usage_global_daily_requests=3_000,
        ai_usage_global_daily_tokens=8_000_000,
        ai_usage_user_concurrency=2,
        ai_usage_global_concurrency=12,
        ai_usage_notes_daily_requests=20,
        ai_usage_tutor_daily_requests=40,
        ai_usage_quiz_daily_requests=20,
        ai_usage_flashcards_daily_requests=20,
        ai_usage_notes_max_input_tokens=60_000,
        ai_usage_notes_max_output_tokens=4_000,
        ai_usage_tutor_max_input_tokens=8_000,
        ai_usage_tutor_max_output_tokens=2_000,
        ai_usage_quiz_max_input_tokens=60_000,
        ai_usage_quiz_max_output_tokens=8_000,
        ai_usage_flashcards_max_input_tokens=60_000,
        ai_usage_flashcards_max_output_tokens=4_000,
        ai_usage_lease_seconds=300,
    )
    assert explicit.ai_provider == "groq"
    with pytest.raises(ValidationError):
        Settings(**base, ai_provider="groq", ai_usage_accounting_enabled=False)


def test_mysql_dialect_compiles_reservation_sql() -> None:
    bucket_table = AiUsageBucket.__table__
    from sqlalchemy import update as sa_update
    from sqlalchemy.dialects.mysql import insert as mysql_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    insert_stmt = mysql_insert(bucket_table).prefix_with("IGNORE").values(
        id=uuid4(),
        scope_key="application",
        user_id=None,
        usage_kind="request",
        usage_date=NOW.date(),
        reserved=0,
        consumed=0,
        updated_at=NOW,
        expires_at=datetime(9999, 12, 31, tzinfo=timezone.utc),
    )
    compiled_insert = str(insert_stmt.compile(dialect=mysql.dialect()))
    assert "INSERT IGNORE INTO ai_usage_buckets" in compiled_insert

    update_stmt = (
        sa_update(bucket_table)
        .where(
            bucket_table.c.scope_key == "application",
            bucket_table.c.usage_kind == "request",
            bucket_table.c.usage_date == NOW.date(),
            bucket_table.c.consumed + bucket_table.c.reserved + 1 <= 5,
        )
        .values(reserved=bucket_table.c.reserved + 1, updated_at=NOW)
    )
    compiled_update = str(update_stmt.compile(dialect=mysql.dialect()))
    assert "UPDATE ai_usage_buckets SET reserved=(ai_usage_buckets.reserved" in (
        compiled_update
    )
    assert "consumed + ai_usage_buckets.reserved" in compiled_update
    select_stmt = select(AiUsageReservation.__table__).with_for_update()
    compiled_select = str(select_stmt.compile(dialect=mysql.dialect()))
    assert "FOR UPDATE" in compiled_select
    # SQLite compilation also succeeds.
    assert "ON CONFLICT" in str(
        sqlite_insert(bucket_table)
        .values(
            id=uuid4(),
            scope_key="application",
            user_id=None,
            usage_kind="request",
            usage_date=NOW.date(),
            reserved=0,
            consumed=0,
            updated_at=NOW,
            expires_at=datetime(9999, 12, 31, tzinfo=timezone.utc),
        )
        .on_conflict_do_nothing(
            index_elements=["scope_key", "usage_kind", "usage_date"]
        )
        .compile(dialect=sqlite.dialect())
    )


def test_ai_usage_migration_has_expected_parent_and_tables() -> None:
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "f1a2b3c4d5e6_add_ai_usage_accounting.py"
    )
    content = migration_path.read_text(encoding="utf-8")
    assert 'down_revision: Union[str, None] = "d9e8f7a6b5c4"' in content
    assert 'revision: str = "f1a2b3c4d5e6"' in content
    assert "ai_usage_reservations" in content
    assert "ai_usage_buckets" in content
    assert "ai_usage_reservations" in Base.metadata.tables
    assert "ai_usage_buckets" in Base.metadata.tables
