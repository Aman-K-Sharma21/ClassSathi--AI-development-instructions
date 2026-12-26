import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
from pathlib import Path
import re
from typing import Any

from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    PermissionDeniedError,
    RateLimitError,
)

from app.config import Settings
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionAuthenticationError,
    TranscriptionFileTooLarge,
    TranscriptionInvalidAudio,
    TranscriptionInvalidResult,
    TranscriptionProviderNotConfigured,
    TranscriptionQuotaExhausted,
    TranscriptionRateLimited,
    TranscriptionResult,
    TranscriptionSegment,
    TranscriptionTimeout,
    TranscriptionAmbiguousOutcome,
    TranscriptionProviderRejected,
)

GROQ_MODEL = "whisper-large-v3-turbo"
GROQ_FREE_FILE_LIMIT_BYTES = 25_000_000
_LANGUAGE_CODES = {
    "english": "en",
    "hindi": "hi",
    "assamese": "as",
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_RATE_HEADERS = (
    "retry-after",
    "x-ratelimit-limit-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-requests",
    "x-ratelimit-reset-tokens",
)


class GroqTranscriptionProvider:
    provider_name = "groq"
    model_name = GROQ_MODEL

    def __init__(
        self,
        settings: Settings,
        *,
        client: Groq | None = None,
    ) -> None:
        self.settings = settings
        if client is None:
            if settings.groq_api_key is None:
                raise TranscriptionProviderNotConfigured
            client = Groq(
                api_key=settings.groq_api_key.get_secret_value(),
                timeout=settings.transcription_timeout_seconds,
                max_retries=0,
            )
        self.client = client

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        try:
            actual_size = audio_file.stat().st_size
        except OSError:
            raise TranscriptionInvalidAudio from None
        if (
            not audio_file.is_file()
            or actual_size <= 0
            or audio.size_bytes != actual_size
        ):
            raise TranscriptionInvalidAudio
        if actual_size > GROQ_FREE_FILE_LIMIT_BYTES:
            raise TranscriptionFileTooLarge

        try:
            response = await asyncio.to_thread(
                self._request,
                audio_file,
                language_hint,
            )
        except AuthenticationError:
            raise TranscriptionAuthenticationError from None
        except PermissionDeniedError:
            raise TranscriptionAuthenticationError from None
        except RateLimitError as exc:
            headers = _error_headers(exc)
            retry_after = _retry_after_seconds(headers.get("retry-after"))
            if retry_after is None:
                retry_after = _rate_reset_seconds(headers)
            metadata = _metadata_from_headers(headers)
            if _is_quota_exhaustion(exc):
                raise TranscriptionQuotaExhausted(
                    retry_after_seconds=retry_after,
                    provider_metadata=metadata,
                ) from None
            raise TranscriptionRateLimited(
                retry_after_seconds=retry_after,
                provider_metadata=metadata,
            ) from None
        except APITimeoutError:
            raise TranscriptionTimeout from None
        except APIConnectionError:
            raise TranscriptionAmbiguousOutcome from None
        except APIStatusError as exc:
            _raise_groq_status_error(exc)

        raw_response = response.http_response
        headers = _normalized_rate_headers(raw_response.headers)
        try:
            payload = raw_response.json()
        except (ValueError, TypeError):
            raise TranscriptionInvalidResult from None
        if not isinstance(payload, dict):
            raise TranscriptionInvalidResult

        text = payload.get("text")
        if not isinstance(text, str):
            raise TranscriptionInvalidResult
        language = _normalize_language(payload.get("language"))
        duration = _optional_number(payload.get("duration"))
        segments = _normalize_segments(payload.get("segments"))
        request_id = _safe_identifier(
            payload.get("id")
            or headers.pop("x-request-id", None)
            or headers.pop("request-id", None)
        )
        metadata = {
            key.replace("-", "_"): value
            for key, value in headers.items()
            if key.startswith("x-ratelimit-")
        }
        retry_after = _retry_after_seconds(headers.get("retry-after"))
        if retry_after is not None:
            metadata["retry_after_seconds"] = retry_after
        return TranscriptionResult(
            text=text,
            language=language,
            segments=segments,
            provider=self.provider_name,
            model=GROQ_MODEL,
            provider_request_id=request_id,
            duration_seconds=duration,
            provider_metadata=metadata,
        )

    def _request(self, audio_file: Path, language_hint: str | None) -> Any:
        request = {
            "model": GROQ_MODEL,
            "response_format": "verbose_json",
            "temperature": 0.0,
            "timestamp_granularities": ["segment"],
            "timeout": self.settings.transcription_timeout_seconds,
        }
        if language_hint is not None:
            request["language"] = language_hint
        with audio_file.open("rb") as audio_stream:
            return self.client.audio.transcriptions.with_raw_response.create(
                file=audio_stream,
                **request,
            )


def _raise_groq_status_error(error: APIStatusError) -> None:
    status = error.status_code
    headers = _error_headers(error)
    retry_after = _retry_after_seconds(headers.get("retry-after"))
    if retry_after is None:
        retry_after = _rate_reset_seconds(headers)
    metadata = _metadata_from_headers(headers)
    if status == 413 or _is_file_too_large(error):
        raise TranscriptionFileTooLarge from None
    if status == 429:
        error_type = TranscriptionQuotaExhausted if _is_quota_exhaustion(error) else TranscriptionRateLimited
        raise error_type(
            retry_after_seconds=retry_after,
            provider_metadata=metadata,
        ) from None
    if status in {400, 415, 422}:
        raise TranscriptionInvalidAudio from None
    if status in {401, 403}:
        raise TranscriptionAuthenticationError from None
    if status >= 500:
        raise TranscriptionAmbiguousOutcome from None
    raise TranscriptionProviderRejected from None


def _error_headers(error: APIStatusError) -> dict[str, str]:
    response = getattr(error, "response", None)
    if response is None:
        return {}
    return _normalized_rate_headers(response.headers)


def _normalized_rate_headers(headers: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    for name in _RATE_HEADERS + ("x-request-id", "request-id"):
        value = headers.get(name)
        if value is not None and len(str(value)) <= 128:
            result[name] = str(value)
    return result


def _is_quota_exhaustion(error: APIStatusError) -> bool:
    body = getattr(error, "body", None)
    error_info = body.get("error") if isinstance(body, dict) else None
    fields = (
        error_info.get("code"),
        error_info.get("type"),
        error_info.get("message"),
    ) if isinstance(error_info, dict) else ()
    markers = ("quota", "insufficient_quota", "billing", "usage limit")
    return any(
        isinstance(value, str) and any(marker in value.casefold() for marker in markers)
        for value in fields
    )


def _is_file_too_large(error: APIStatusError) -> bool:
    body = getattr(error, "body", None)
    error_info = body.get("error") if isinstance(body, dict) else None
    message = error_info.get("message") if isinstance(error_info, dict) else None
    return isinstance(message, str) and any(
        marker in message.casefold()
        for marker in ("file too large", "file size limit", "maximum file size")
    )


def _retry_after_seconds(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
        return max(0.0, seconds) if math.isfinite(seconds) else None
    except ValueError:
        try:
            reset_at = parsedate_to_datetime(value)
            if reset_at.tzinfo is None:
                reset_at = reset_at.replace(tzinfo=timezone.utc)
            return max(
                0.0,
                (reset_at - datetime.now(timezone.utc)).total_seconds(),
            )
        except (TypeError, ValueError, OverflowError):
            return None


def _rate_reset_seconds(headers: dict[str, str]) -> float | None:
    resets = [
        seconds
        for name in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")
        if (seconds := _parse_rate_duration(headers.get(name))) is not None
    ]
    return min(resets) if resets else None


def _parse_rate_duration(value: str | None) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(
        r"\s*(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?"
        r"(?:(\d+(?:\.\d+)?)s)?\s*",
        value,
    )
    if match is None:
        return _retry_after_seconds(value)
    units = (3600.0, 60.0, 1.0)
    total = sum(
        float(number) * unit
        for number, unit in zip(match.groups(), units)
        if number is not None
    )
    return total if total > 0 else None


def _metadata_from_headers(
    headers: dict[str, str],
) -> dict[str, str | int | float | bool | None]:
    return {
        name.replace("-", "_"): value
        for name, value in headers.items()
        if name.startswith("x-ratelimit-")
    }


def _normalize_language(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().casefold()
    if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", normalized):
        return normalized
    return _LANGUAGE_CODES.get(normalized)


def _optional_number(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number >= 0 else None


def _normalize_segments(value: object) -> tuple[TranscriptionSegment, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise TranscriptionInvalidResult
    segments: list[TranscriptionSegment] = []
    for item in value:
        if not isinstance(item, dict):
            raise TranscriptionInvalidResult
        start = _optional_number(item.get("start"))
        end = _optional_number(item.get("end"))
        text = item.get("text")
        if start is None or end is None or not isinstance(text, str):
            raise TranscriptionInvalidResult
        segments.append(TranscriptionSegment(start, end, text))
    return tuple(segments)


def _safe_identifier(value: object) -> str | None:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        return None
    return value
