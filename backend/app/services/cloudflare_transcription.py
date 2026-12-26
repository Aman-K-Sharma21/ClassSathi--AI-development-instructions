import base64
import json
import math
from pathlib import Path
import re

import httpx

from app.config import Settings
from app.services.transcription import (
    TranscriptionAmbiguousOutcome,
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
)

CLOUDFLARE_MODEL = "@cf/openai/whisper-large-v3-turbo"
CLOUDFLARE_NEURONS_PER_AUDIO_MINUTE = 46.63
CLOUDFLARE_MAX_JSON_BODY_BYTES = 8_000_000
_LANGUAGE_CODES = {
    "english": "en",
    "hindi": "hi",
    "assamese": "as",
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_RAW_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class CloudflareWhisperProvider:
    provider_name = "cloudflare"
    model_name = CLOUDFLARE_MODEL

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        if (
            settings.cloudflare_account_id is None
            or settings.cloudflare_api_token is None
        ):
            raise TranscriptionProviderNotConfigured

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        if not audio_file.is_file() or audio.size_bytes <= 0 or audio_file.is_symlink():
            raise TranscriptionInvalidAudio
        try:
            audio_bytes = audio_file.read_bytes()
        except OSError:
            raise TranscriptionInvalidAudio from None
        if not audio_bytes or len(audio_bytes) != audio.size_bytes:
            raise TranscriptionInvalidAudio
        encoded_audio = base64.b64encode(audio_bytes).decode("ascii")
        request_data: dict[str, str] = {
            "audio": encoded_audio,
            "task": "transcribe",
        }
        if language_hint is not None:
            request_data["language"] = language_hint
        body = json.dumps(request_data, separators=(",", ":")).encode("utf-8")
        if len(body) > CLOUDFLARE_MAX_JSON_BODY_BYTES:
            raise TranscriptionFileTooLarge

        account_id = self.settings.cloudflare_account_id
        api_token = self.settings.cloudflare_api_token
        if account_id is None or api_token is None:
            raise TranscriptionProviderNotConfigured
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{account_id}/ai/run/{CLOUDFLARE_MODEL}"
        )
        headers = {
            "Authorization": f"Bearer {api_token.get_secret_value()}",
            "Content-Type": "application/json",
        }

        try:
            if self.client is None:
                async with httpx.AsyncClient(
                    timeout=self.settings.transcription_timeout_seconds,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(url, content=body, headers=headers)
            else:
                response = await self.client.post(url, content=body, headers=headers)
        except httpx.TimeoutException:
            raise TranscriptionTimeout from None
        except httpx.TransportError:
            raise TranscriptionAmbiguousOutcome from None

        if response.status_code == 401 or response.status_code == 403:
            raise TranscriptionAuthenticationError
        if response.status_code == 413:
            raise TranscriptionFileTooLarge
        if response.status_code == 429:
            raise TranscriptionRateLimited(
                retry_after_seconds=_retry_after_seconds(
                    response.headers.get("retry-after"),
                ),
                provider_metadata={
                    "cf_ray": response.headers["cf-ray"],
                } if response.headers.get("cf-ray") else {},
            )
        if response.status_code >= 500:
            raise TranscriptionAmbiguousOutcome
        if response.status_code >= 400:
            if response.status_code == 402:
                raise TranscriptionQuotaExhausted
            raise TranscriptionInvalidAudio

        try:
            envelope = response.json()
        except (ValueError, TypeError):
            raise TranscriptionInvalidResult from None
        if not isinstance(envelope, dict):
            raise TranscriptionInvalidResult
        if envelope.get("success") is not True:
            _raise_cloudflare_rejection(envelope)
        result = envelope.get("result")
        if not isinstance(result, dict):
            raise TranscriptionInvalidResult

        text = result.get("text")
        if not isinstance(text, str):
            raise TranscriptionInvalidResult
        transcription_info = result.get("transcription_info")
        if not isinstance(transcription_info, dict):
            transcription_info = {}
        language = _normalize_language(transcription_info.get("language"))
        duration = _optional_number(transcription_info.get("duration"))
        segments = _normalize_segments(result.get("segments"))
        raw_request_id = (
            result.get("request_id")
            or response.headers.get("cf-ray")
            or response.headers.get("x-request-id")
        )
        request_id, preserved_raw_request_id = _normalize_request_identifier(
            raw_request_id,
        )
        metadata: dict[str, str | int | float | bool | None] = {}
        if preserved_raw_request_id is not None:
            metadata["raw_request_id"] = preserved_raw_request_id
        language_probability = _optional_number(
            transcription_info.get("language_probability"),
        )
        if language_probability is not None:
            metadata["language_probability"] = language_probability
        if duration is not None:
            metadata["duration_seconds"] = duration
        return TranscriptionResult(
            text=text,
            language=language,
            segments=segments,
            provider=self.provider_name,
            model=CLOUDFLARE_MODEL,
            provider_request_id=request_id,
            duration_seconds=duration,
            provider_metadata=metadata,
        )


def _raise_cloudflare_rejection(envelope: dict[str, object]) -> None:
    errors = envelope.get("errors")
    error_details = errors if isinstance(errors, list) else []
    safe_error_codes = [
        error.get("code")
        for error in error_details
        if isinstance(error, dict) and isinstance(error.get("code"), int)
    ]
    safe_messages = [
        error.get("message")
        for error in error_details
        if isinstance(error, dict) and isinstance(error.get("message"), str)
    ]
    combined = " ".join(
        [str(code) for code in safe_error_codes]
        + [message for message in safe_messages if isinstance(message, str)]
    ).casefold()
    if "quota" in combined or "neuron" in combined or "daily limit" in combined:
        raise TranscriptionQuotaExhausted
    if any(
        marker in combined
        for marker in ("invalid audio", "unsupported audio", "decod", "format")
    ):
        raise TranscriptionInvalidAudio
    raise TranscriptionInvalidResult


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


def _retry_after_seconds(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _normalize_request_identifier(
    value: object,
) -> tuple[str | None, str | None]:
    if not isinstance(value, str):
        return None, None
    if _SAFE_ID.fullmatch(value):
        return value, None
    if _RAW_SAFE_ID.fullmatch(value):
        sanitized = value.replace(":", "-")
        if _SAFE_ID.fullmatch(sanitized):
            return sanitized, value
    return None, None
