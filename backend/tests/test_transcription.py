import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services.transcription import (
    MockTranscriptionProvider,
    TranscriptionAudioMetadata,
    TranscriptionEmptyResult,
    TranscriptionInvalidResult,
    TranscriptionInputError,
    TranscriptionProvider,
    TranscriptionProviderNotConfigured,
    TranscriptionResult,
    TranscriptionSegment,
    TranscriptionTimeout,
    get_transcription_provider,
    transcribe_with_timeout,
    validate_transcription_result,
)
from app.services.groq_transcription import GroqTranscriptionProvider


def _audio_metadata() -> TranscriptionAudioMetadata:
    return TranscriptionAudioMetadata(
        display_name="lecture-audio.wav",
        content_type="audio/wav",
        size_bytes=128,
        duration_seconds=10,
    )


def test_mock_provider_is_explicit_and_does_not_claim_real_recognition(
    tmp_path: Path,
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")
    provider: TranscriptionProvider = MockTranscriptionProvider()

    result = asyncio.run(
        provider.transcribe(
            audio_file,
            audio=_audio_metadata(),
            language_hint="en",
        )
    )

    assert provider.provider_name == "mock"
    assert result.provider == "mock"
    assert result.model == "mock-placeholder-v1"
    assert result.language == "en"
    assert result.text.startswith("[MOCK ONLY:")
    assert result.segments == ()


def test_provider_factory_fails_closed_without_approved_provider() -> None:
    with pytest.raises(TranscriptionProviderNotConfigured):
        get_transcription_provider(Settings(_env_file=None))
    with pytest.raises(ValidationError):
        Settings(_env_file=None, transcription_provider="vendor")
    with pytest.raises(ValidationError):
        Settings(
        _env_file=None,
        transcription_timeout_seconds=120,
        worker_stale_job_seconds=120,
        )


def test_mock_provider_cannot_be_selected_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            transcription_provider="mock",
            cookie_secure=True,
            cors_allow_origins=["https://classsathi.example"],
        )


def test_mock_provider_factory_is_available_only_in_development_and_tests() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        transcription_provider="mock",
    )

    assert isinstance(get_transcription_provider(settings), MockTranscriptionProvider)


def test_transcription_timeout_is_reported_as_retryable_provider_error(
    tmp_path: Path,
) -> None:
    class SlowProvider:
        provider_name = "slow-test"

        async def transcribe(
            self,
            audio_file: Path,
            *,
            audio: TranscriptionAudioMetadata,
            language_hint: str | None = None,
        ) -> TranscriptionResult:
            if not audio_file.is_file() or audio.size_bytes <= 0:
                raise TranscriptionInputError
            await asyncio.sleep(0.05)
            return TranscriptionResult(
                text="too late",
                language=language_hint,
                segments=(),
                provider=self.provider_name,
            )

    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")

    with pytest.raises(TranscriptionTimeout) as error:
        asyncio.run(
            transcribe_with_timeout(
                SlowProvider(),
                audio_file,
                audio=_audio_metadata(),
                language_hint=None,
                timeout_seconds=0.001,
            )
        )

    assert error.value.code == "provider_timeout"
    assert error.value.uncertain
    assert not error.value.retryable


def test_transcription_result_validation_normalizes_segments() -> None:
    result = validate_transcription_result(
        TranscriptionResult(
            text="  Lecture text  ",
            language="en-US",
            segments=(
                TranscriptionSegment(0, 2.5, " First sentence "),
                TranscriptionSegment(3, 4, "Second sentence"),
            ),
            provider="test-provider",
            model="test-v1",
        ),
        provider_name="test-provider",
        audio_duration_seconds=10,
    )

    assert result.text == "Lecture text"
    assert result.segments[0].start_seconds == 0.0
    assert result.segments[0].text == "First sentence"


@pytest.mark.parametrize(
    "result",
    [
        TranscriptionResult("text", None, (), "unexpected-provider"),
        TranscriptionResult(
            "text",
            None,
            (TranscriptionSegment(3, 2, "invalid timing"),),
            "test-provider",
        ),
        TranscriptionResult(
            "text",
            None,
            (TranscriptionSegment(0, 11, "outside duration"),),
            "test-provider",
        ),
    ],
)
def test_invalid_transcription_results_are_rejected(
    result: TranscriptionResult,
) -> None:
    with pytest.raises(TranscriptionInvalidResult):
        validate_transcription_result(
            result,
            provider_name="test-provider",
            audio_duration_seconds=10,
        )


def test_empty_transcription_is_distinct_from_malformed_provider_output() -> None:
    with pytest.raises(TranscriptionEmptyResult):
        validate_transcription_result(
            TranscriptionResult("", None, (), "test-provider"),
            provider_name="test-provider",
            audio_duration_seconds=10,
        )


def test_groq_transcription_selection_requires_explicit_configuration() -> None:
    settings = Settings(
        _env_file=None,
        transcription_provider="groq",
        transcription_external_processing_enabled=True,
        groq_enabled=True,
        groq_free_tier_confirmed=True,
        groq_daily_audio_seconds_budget=180,
        groq_api_key=None,
    )

    with pytest.raises(
        TranscriptionProviderNotConfigured,
        match="GROQ_API_KEY",
    ):
        get_transcription_provider(settings)


def test_explicit_groq_transcription_provider_is_selected_without_secrets() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        transcription_provider="groq",
        transcription_external_processing_enabled=True,
        groq_enabled=True,
        groq_free_tier_confirmed=True,
        groq_daily_audio_seconds_budget=180,
        groq_api_key="runtime-test-key",
    )

    provider = get_transcription_provider(settings)

    assert isinstance(provider, GroqTranscriptionProvider)
    assert provider.provider_name == "groq"
