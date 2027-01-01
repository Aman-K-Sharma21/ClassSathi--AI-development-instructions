from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from typing import TYPE_CHECKING, Protocol

from app.config import Settings

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.provider_manager import TranscriptionRequestContext

MAX_TRANSCRIPT_CHARACTERS = 5_000_000
MAX_TRANSCRIPT_SEGMENTS = 100_000
MAX_SEGMENT_CHARACTERS = 10_000
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_MODEL_PATTERN = re.compile(r"^[@A-Za-z0-9][@A-Za-z0-9._/-]{0,127}$")


class TranscriptionError(Exception):
    code = "transcription_failed"
    retryable = False
    fallback_safe = False
    uncertain = False

    def __init__(
        self,
        message: str = "",
        *,
        retry_after_seconds: float | None = None,
        provider_metadata: dict[str, str | int | float | bool | None] | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.provider_metadata = provider_metadata or {}


class TranscriptionProviderNotConfigured(TranscriptionError):
    code = "provider_not_configured"
    retryable = True


class TranscriptionProviderUnavailable(TranscriptionError):
    code = "provider_unavailable"
    retryable = True
    fallback_safe = True


class TranscriptionTimeout(TranscriptionError):
    code = "provider_timeout"
    uncertain = True


class TranscriptionQuotaExhausted(TranscriptionError):
    code = "provider_quota_exhausted"
    retryable = True
    fallback_safe = True


class TranscriptionRateLimited(TranscriptionError):
    code = "provider_rate_limited"
    retryable = True
    fallback_safe = True


class TranscriptionFileTooLarge(TranscriptionError):
    code = "provider_file_too_large"
    retryable = True
    fallback_safe = True


class TranscriptionProviderRejected(TranscriptionError):
    code = "provider_rejected"
    retryable = True
    fallback_safe = True


class TranscriptionAuthenticationError(TranscriptionError):
    code = "provider_authentication_failed"


class TranscriptionInvalidAudio(TranscriptionError):
    code = "invalid_audio"


class TranscriptionPreparationError(TranscriptionError):
    code = "audio_preparation_failed"


class TranscriptionAmbiguousOutcome(TranscriptionError):
    code = "provider_outcome_uncertain"
    uncertain = True


class TranscriptionInvalidResult(TranscriptionError):
    code = "invalid_transcription_result"


class TranscriptionEmptyResult(TranscriptionError):
    code = "empty_transcription"


class TranscriptionInputError(TranscriptionError):
    code = "invalid_audio_reference"


class TranscriptionUsageLimitExceeded(TranscriptionError):
    code = "transcription_budget_exhausted"
    retryable = True

    def __init__(
        self,
        message: str = "",
        *,
        retry_after_seconds: float | None = None,
        scope: str = "application",
    ) -> None:
        super().__init__(message, retry_after_seconds=retry_after_seconds)
        self.scope = scope
        self.fallback_safe = scope == "application"


class TranscriptionDeferred(TranscriptionError):
    code = "provider_temporarily_unavailable"
    retryable = True


@dataclass(frozen=True)
class TranscriptionAudioMetadata:
    display_name: str
    content_type: str
    size_bytes: int
    duration_seconds: float | None


@dataclass(frozen=True)
class TranscriptionSegment:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str | None
    segments: tuple[TranscriptionSegment, ...]
    provider: str
    model: str | None = None
    provider_request_id: str | None = None
    duration_seconds: float | None = None
    provider_metadata: dict[str, str | int | float | bool | None] = field(
        default_factory=dict,
    )


class TranscriptionProvider(Protocol):
    provider_name: str

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult: ...


async def transcribe_with_timeout(
    provider: TranscriptionProvider,
    audio_file: Path,
    *,
    audio: TranscriptionAudioMetadata,
    language_hint: str | None,
    timeout_seconds: float,
) -> TranscriptionResult:
    try:
        return await asyncio.wait_for(
            provider.transcribe(
                audio_file,
                audio=audio,
                language_hint=language_hint,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        raise TranscriptionTimeout from None


class MockTranscriptionProvider:
    provider_name = "mock"

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        if not audio_file.is_file() or audio.size_bytes <= 0:
            raise TranscriptionInputError
        return TranscriptionResult(
            text="[MOCK ONLY: no speech recognition was performed.]",
            language=language_hint,
            segments=(),
            provider=self.provider_name,
            model="mock-placeholder-v1",
        )


def get_transcription_provider(
    settings: Settings,
    *,
    db: Session | None = None,
    request_context: TranscriptionRequestContext | None = None,
) -> TranscriptionProvider:
    if settings.transcription_provider == "mock":
        if settings.environment.casefold() not in {"development", "test"}:
            raise TranscriptionProviderNotConfigured
        return MockTranscriptionProvider()
    if settings.transcription_provider == "groq":
        if not settings.transcription_external_processing_enabled:
            raise TranscriptionProviderNotConfigured(
                "transcription_external_processing_enabled=true is required."
            )
        if not settings.groq_enabled:
            raise TranscriptionProviderNotConfigured(
                "GROQ_ENABLED=true is required."
            )
        if not settings.groq_free_tier_confirmed:
            raise TranscriptionProviderNotConfigured(
                "GROQ_FREE_TIER_CONFIRMED=true is required."
            )
        if settings.groq_daily_audio_seconds_budget <= 0:
            raise TranscriptionProviderNotConfigured(
                "GROQ_DAILY_AUDIO_SECONDS_BUDGET must be greater than zero."
            )
        if (
            settings.groq_api_key is None
            or not settings.groq_api_key.get_secret_value().strip()
        ):
            raise TranscriptionProviderNotConfigured(
                "GROQ_API_KEY is required."
            )
    if settings.transcription_provider == "cloudflare":
        if not settings.transcription_external_processing_enabled:
            raise TranscriptionProviderNotConfigured(
                "transcription_external_processing_enabled=true is required."
            )
        if not settings.cloudflare_enabled:
            raise TranscriptionProviderNotConfigured(
                "CLOUDFLARE_ENABLED=true is required."
            )
        if not settings.cloudflare_free_tier_confirmed:
            raise TranscriptionProviderNotConfigured(
                "CLOUDFLARE_FREE_TIER_CONFIRMED=true is required."
            )
        if settings.cloudflare_daily_neuron_budget <= 0:
            raise TranscriptionProviderNotConfigured(
                "CLOUDFLARE_DAILY_NEURON_BUDGET must be greater than zero."
            )
        if (
            settings.cloudflare_account_id is None
            or settings.cloudflare_api_token is None
            or not settings.cloudflare_api_token.get_secret_value().strip()
        ):
            raise TranscriptionProviderNotConfigured(
                "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required."
            )
    if settings.transcription_provider == "unconfigured":
        raise TranscriptionProviderNotConfigured
    if not settings.groq_enabled and not settings.cloudflare_enabled:
        raise TranscriptionProviderNotConfigured
    if settings.transcription_provider == "groq" and db is None:
        from app.services.groq_transcription import GroqTranscriptionProvider

        return GroqTranscriptionProvider(settings)
    if settings.transcription_provider == "cloudflare" and db is None:
        from app.services.cloudflare_transcription import CloudflareWhisperProvider

        return CloudflareWhisperProvider(settings)
    from app.services.provider_manager import TranscriptionProviderManager

    return TranscriptionProviderManager(
        settings,
        db=db,
        request_context=request_context,
    )


def validate_transcription_result(
    result: TranscriptionResult,
    *,
    provider_name: str,
    audio_duration_seconds: int | None,
) -> TranscriptionResult:
    if not isinstance(result, TranscriptionResult):
        raise TranscriptionInvalidResult

    text = result.text.strip() if isinstance(result.text, str) else ""
    if not text:
        raise TranscriptionEmptyResult
    if (
        len(text) > MAX_TRANSCRIPT_CHARACTERS
        or "\x00" in text
        or not isinstance(result.provider, str)
        or len(result.provider) > 64
        or result.provider != provider_name
        or not _IDENTIFIER_PATTERN.fullmatch(result.provider)
        or (
            result.model is not None
            and (
                not isinstance(result.model, str)
                or not _MODEL_PATTERN.fullmatch(result.model)
                or ".." in result.model
            )
        )
    ):
        raise TranscriptionInvalidResult

    if result.language is not None and (
        not isinstance(result.language, str)
        or len(result.language) > 16
        or not _LANGUAGE_PATTERN.fullmatch(result.language)
    ):
        raise TranscriptionInvalidResult
    if result.provider_request_id is not None and (
        not isinstance(result.provider_request_id, str)
        or len(result.provider_request_id) > 128
        or not _IDENTIFIER_PATTERN.fullmatch(result.provider_request_id)
    ):
        raise TranscriptionInvalidResult
    if result.duration_seconds is not None and (
        isinstance(result.duration_seconds, bool)
        or not isinstance(result.duration_seconds, (int, float))
        or not math.isfinite(result.duration_seconds)
        or result.duration_seconds < 0
    ):
        raise TranscriptionInvalidResult
    if not isinstance(result.provider_metadata, dict) or len(result.provider_metadata) > 64:
        raise TranscriptionInvalidResult
    for key, value in result.provider_metadata.items():
        if (
            not isinstance(key, str)
            or not _IDENTIFIER_PATTERN.fullmatch(key)
            or not (
                value is None
                or isinstance(value, (str, int, float, bool))
            )
            or isinstance(value, str) and len(value) > 512
            or isinstance(value, float) and not math.isfinite(value)
        ):
            raise TranscriptionInvalidResult

    if not isinstance(result.segments, (list, tuple)):
        raise TranscriptionInvalidResult
    if len(result.segments) > MAX_TRANSCRIPT_SEGMENTS:
        raise TranscriptionInvalidResult

    normalized_segments: list[TranscriptionSegment] = []
    previous_start = -1.0
    total_segment_characters = 0
    for segment in result.segments:
        if not isinstance(segment, TranscriptionSegment):
            raise TranscriptionInvalidResult
        start = segment.start_seconds
        end = segment.end_seconds
        segment_text = segment.text.strip() if isinstance(segment.text, str) else ""
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
            or not math.isfinite(start)
            or not math.isfinite(end)
            or start < 0
            or end <= start
            or start < previous_start
            or not segment_text
            or len(segment_text) > MAX_SEGMENT_CHARACTERS
            or "\x00" in segment_text
            or (
                audio_duration_seconds is not None
                and end > audio_duration_seconds + 0.001
            )
        ):
            raise TranscriptionInvalidResult

        total_segment_characters += len(segment_text)
        if total_segment_characters > MAX_TRANSCRIPT_CHARACTERS:
            raise TranscriptionInvalidResult
        normalized_segments.append(
            TranscriptionSegment(
                start_seconds=float(start),
                end_seconds=float(end),
                text=segment_text,
            )
        )
        previous_start = float(start)

    return TranscriptionResult(
        text=text,
        language=result.language,
        segments=tuple(normalized_segments),
        provider=result.provider,
        model=result.model,
        provider_request_id=result.provider_request_id,
        duration_seconds=result.duration_seconds,
        provider_metadata=dict(result.provider_metadata),
    )