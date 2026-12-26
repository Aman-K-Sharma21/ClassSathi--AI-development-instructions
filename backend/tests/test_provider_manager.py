import asyncio
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import (
    Lecture,
    Subject,
    TranscriptionUsage,
    User,
)
from app.services.provider_manager import (
    TranscriptionProviderManager,
    TranscriptionRequestContext,
    _fallback_is_safe,
)
from app.services.transcription import (
    TranscriptionAmbiguousOutcome,
    TranscriptionAudioMetadata,
    TranscriptionAuthenticationError,
    TranscriptionDeferred,
    TranscriptionEmptyResult,
    TranscriptionInvalidAudio,
    TranscriptionQuotaExhausted,
    TranscriptionRateLimited,
    TranscriptionResult,
    TranscriptionUsageLimitExceeded,
)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "cors_allow_origins": ["http://localhost:5173"],
        "transcription_external_processing_enabled": True,
        "groq_enabled": True,
        "groq_free_tier_confirmed": True,
        "groq_api_key": "groq-test-key",
        "groq_daily_audio_seconds_budget": 3600,
        "cloudflare_enabled": True,
        "cloudflare_free_tier_confirmed": True,
        "cloudflare_account_id": "d" * 32,
        "cloudflare_api_token": "cloudflare-test-token",
        "cloudflare_daily_neuron_budget": 8000,
    }
    values.update(overrides)
    return Settings(**values)


def _context(engine: Engine, attempt: int = 1) -> TranscriptionRequestContext:
    with Session(engine) as db:
        user = User(
            email=f"routing-{uuid4()}@example.edu",
            password_hash="unused-test-password-hash",
            display_name="Routing test student",
        )
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Routing {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Routing test lecture",
            processing_status="transcribing",
            processing_attempt=attempt,
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return TranscriptionRequestContext(
            user_id=user.id,
            lecture_id=lecture.id,
            processing_version=1,
            attempt_number=attempt,
        )


class StubProvider:
    def __init__(
        self,
        provider_name: str,
        *,
        outcome: TranscriptionResult | Exception,
    ) -> None:
        self.provider_name = provider_name
        self.outcome = outcome
        self.calls = 0
        self.language_hint: str | None = None

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        assert audio_file.is_file()
        assert audio.size_bytes > 0
        self.calls += 1
        self.language_hint = language_hint
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def _result(
    provider: str,
    text: str = "recognized text",
    language: str | None = "en",
) -> TranscriptionResult:
    return TranscriptionResult(
        text=text,
        language=language,
        segments=(),
        provider=provider,
        model="whisper-large-v3-turbo",
    )


def _audio_file(tmp_path: Path) -> Path:
    path = tmp_path / "lecture.wav"
    path.write_bytes(b"private-sample")
    return path


def _audio(path: Path, duration: float = 12) -> TranscriptionAudioMetadata:
    return TranscriptionAudioMetadata(
        display_name="lecture-audio.wav",
        content_type="audio/wav",
        size_bytes=path.stat().st_size,
        duration_seconds=duration,
    )


def _manager(
    db: Session,
    settings: Settings,
    context: TranscriptionRequestContext,
    groq: StubProvider,
    cloudflare: StubProvider,
) -> TranscriptionProviderManager:
    return TranscriptionProviderManager(
        settings,
        db=db,
        request_context=context,
        providers={"groq": groq, "cloudflare": cloudflare},
    )


def test_automatic_routing_uses_groq_first_and_preserves_language(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    groq = StubProvider("groq", outcome=_result("groq", language="as"))
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        result = asyncio.run(
            _manager(db, _settings(), context, groq, cloudflare).transcribe(
                audio_file,
                audio=_audio(audio_file),
                language_hint="as",
            )
        )

    assert result.provider == "groq"
    assert result.language == "as"
    assert groq.calls == 1
    assert cloudflare.calls == 0
    assert groq.language_hint == "as"


def test_quota_exhaustion_falls_back_to_cloudflare(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    groq = StubProvider(
        "groq",
        outcome=TranscriptionQuotaExhausted(retry_after_seconds=90),
    )
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare", "অসমীয়া", "as"))

    with Session(auth_engine) as db:
        manager = _manager(db, _settings(), context, groq, cloudflare)
        result = asyncio.run(
            manager.transcribe(
                audio_file,
                audio=_audio(audio_file),
                language_hint="as",
            )
        )
        usage = list(
            db.scalars(
                select(TranscriptionUsage).where(
                    TranscriptionUsage.lecture_id == context.lecture_id,
                )
            )
        )

    assert result.provider == "cloudflare"
    assert result.text == "অসমীয়া"
    assert groq.calls == 1
    assert cloudflare.calls == 1
    assert {row.provider: row.outcome for row in usage} == {
        "groq": "rejected",
        "cloudflare": "succeeded",
    }


def test_empty_groq_result_does_not_fall_back_to_cloudflare(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    audio_file = _audio_file(tmp_path)
    empty_context = _context(auth_engine)
    empty_groq = StubProvider("groq", outcome=_result("groq", ""))
    fallback_cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))
    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionEmptyResult):
            asyncio.run(
                _manager(
                    db,
                    _settings(),
                    empty_context,
                    empty_groq,
                    fallback_cloudflare,
                ).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )
        usage = list(
            db.scalars(
                select(TranscriptionUsage).where(
                    TranscriptionUsage.lecture_id == empty_context.lecture_id,
                )
            )
        )
    assert empty_groq.calls == 1
    assert fallback_cloudflare.calls == 0
    assert {row.provider: row.outcome for row in usage} == {"groq": "empty"}


def test_empty_cloudflare_result_does_not_trigger_another_provider(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    audio_file = _audio_file(tmp_path)
    context = _context(auth_engine)
    settings = _settings(
        transcription_primary_provider="cloudflare",
        transcription_backup_provider="groq",
    )
    groq = StubProvider("groq", outcome=_result("groq"))
    empty_cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare", ""))
    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionEmptyResult):
            asyncio.run(
                _manager(
                    db,
                    settings,
                    context,
                    groq,
                    empty_cloudflare,
                ).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )
        usage = list(
            db.scalars(
                select(TranscriptionUsage).where(
                    TranscriptionUsage.lecture_id == context.lecture_id,
                )
            )
        )
    assert empty_cloudflare.calls == 1
    assert groq.calls == 0
    assert {row.provider: row.outcome for row in usage} == {"cloudflare": "empty"}


def test_rate_limit_fallback_still_works(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    groq = StubProvider("groq", outcome=TranscriptionRateLimited(retry_after_seconds=30))
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        result = asyncio.run(
            _manager(db, _settings(), context, groq, cloudflare).transcribe(
                audio_file,
                audio=_audio(audio_file),
            )
        )
        usage = list(
            db.scalars(
                select(TranscriptionUsage).where(
                    TranscriptionUsage.lecture_id == context.lecture_id,
                )
            )
        )

    assert result.provider == "cloudflare"
    assert groq.calls == 1
    assert cloudflare.calls == 1
    assert {row.provider: row.outcome for row in usage} == {
        "groq": "rejected",
        "cloudflare": "succeeded",
    }


def test_missing_backup_credentials_do_not_trigger_a_request(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    settings = _settings(cloudflare_api_token=None)
    groq = StubProvider("groq", outcome=TranscriptionQuotaExhausted())
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionDeferred):
            asyncio.run(
                _manager(db, settings, context, groq, cloudflare).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )

    assert groq.calls == 1
    assert cloudflare.calls == 0


def test_manual_mode_does_not_switch_after_quota_failure(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    settings = _settings(
        transcription_routing_mode="manual",
        transcription_manual_provider="groq",
    )
    groq = StubProvider("groq", outcome=TranscriptionQuotaExhausted())
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionQuotaExhausted):
            asyncio.run(
                _manager(db, settings, context, groq, cloudflare).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )

    assert groq.calls == 1
    assert cloudflare.calls == 0


def test_application_budget_exhaustion_uses_configured_backup(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    settings = _settings(groq_daily_audio_seconds_budget=5)
    groq = StubProvider("groq", outcome=_result("groq"))
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        result = asyncio.run(
            _manager(db, settings, context, groq, cloudflare).transcribe(
                audio_file,
                audio=_audio(audio_file, duration=12),
            )
        )

    assert result.provider == "cloudflare"
    assert groq.calls == 0
    assert cloudflare.calls == 1


@pytest.mark.parametrize(
    "error",
    [
        TranscriptionInvalidAudio(),
        TranscriptionAuthenticationError(),
        TranscriptionAmbiguousOutcome(),
    ],
)
def test_invalid_auth_and_uncertain_errors_never_fall_back(
    auth_engine: Engine,
    tmp_path: Path,
    error: Exception,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    groq = StubProvider("groq", outcome=error)
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        with pytest.raises(type(error)):
            asyncio.run(
                _manager(db, _settings(), context, groq, cloudflare).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )
        usage = db.scalar(
            select(TranscriptionUsage).where(
                TranscriptionUsage.lecture_id == context.lecture_id,
                TranscriptionUsage.provider == "groq",
            )
        )

    assert groq.calls == 1
    assert cloudflare.calls == 0
    if isinstance(error, TranscriptionAmbiguousOutcome):
        assert usage is not None
        assert usage.outcome == "uncertain"


def test_backup_empty_result_reports_failure_and_does_not_create_transcript(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    groq = StubProvider("groq", outcome=TranscriptionRateLimited())
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare", ""))

    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionEmptyResult):
            asyncio.run(
                _manager(db, _settings(), context, groq, cloudflare).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )
        outcomes = list(
            db.scalars(
                select(TranscriptionUsage.outcome).where(
                    TranscriptionUsage.lecture_id == context.lecture_id,
                )
            )
        )

    assert groq.calls == 1
    assert cloudflare.calls == 1
    assert outcomes == ["rejected", "empty"]


def test_student_usage_limit_does_not_trigger_fallback(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    student_limit_error = TranscriptionUsageLimitExceeded(
        retry_after_seconds=60,
        scope="student",
    )
    assert student_limit_error.fallback_safe is False
    assert _fallback_is_safe(student_limit_error) is False

    groq = StubProvider("groq", outcome=student_limit_error)
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        with pytest.raises(TranscriptionUsageLimitExceeded) as exc_info:
            asyncio.run(
                _manager(db, _settings(), context, groq, cloudflare).transcribe(
                    audio_file,
                    audio=_audio(audio_file),
                )
            )

    assert exc_info.value.scope == "student"
    assert groq.calls == 1
    assert cloudflare.calls == 0


def test_application_usage_limit_allows_fallback(
    auth_engine: Engine,
    tmp_path: Path,
) -> None:
    context = _context(auth_engine)
    audio_file = _audio_file(tmp_path)
    app_limit_error = TranscriptionUsageLimitExceeded(
        retry_after_seconds=60,
        scope="application",
    )
    assert app_limit_error.fallback_safe is True
    assert _fallback_is_safe(app_limit_error) is True

    groq = StubProvider("groq", outcome=app_limit_error)
    cloudflare = StubProvider("cloudflare", outcome=_result("cloudflare"))

    with Session(auth_engine) as db:
        result = asyncio.run(
            _manager(db, _settings(), context, groq, cloudflare).transcribe(
                audio_file,
                audio=_audio(audio_file),
            )
        )

    assert result.provider == "cloudflare"
    assert groq.calls == 1
    assert cloudflare.calls == 1
