import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from groq import RateLimitError
from pydantic import SecretStr

from app.config import Settings
from app.services.cloudflare_transcription import (
    CLOUDFLARE_MODEL,
    CloudflareWhisperProvider,
)
from app.services.groq_transcription import GROQ_MODEL, GroqTranscriptionProvider
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionEmptyResult,
    TranscriptionFileTooLarge,
    TranscriptionInvalidResult,
    TranscriptionProviderNotConfigured,
    TranscriptionQuotaExhausted,
    TranscriptionRateLimited,
    TranscriptionResult,
    validate_transcription_result,
)


def _audio_metadata(
    *,
    size_bytes: int = 8,
    duration_seconds: float = 4,
    display_name: str = "lecture-audio.wav",
    content_type: str = "audio/wav",
) -> TranscriptionAudioMetadata:
    return TranscriptionAudioMetadata(
        display_name=display_name,
        content_type=content_type,
        size_bytes=size_bytes,
        duration_seconds=duration_seconds,
    )


class FakeGroqClient:
    def __init__(self, payload: dict[str, object], headers: dict[str, str] | None = None):
        self.payload = payload
        self.headers = headers or {}
        self.request: dict[str, object] | None = None
        self.audio = SimpleNamespace(
            transcriptions=SimpleNamespace(
                with_raw_response=SimpleNamespace(create=self.create),
            ),
        )

    def create(self, *, file, **kwargs):
        file.read()
        self.request = kwargs
        response = httpx.Response(
            200,
            json=self.payload,
            headers=self.headers,
            request=httpx.Request("POST", "https://api.groq.com/test"),
        )
        return SimpleNamespace(http_response=response)


def test_groq_verbose_json_normalizes_unicode_segments_and_headers(
    tmp_path: Path,
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")
    client = FakeGroqClient(
        {
            "text": "অসমীয়া transcript नमस्ते",
            "language": "assamese",
            "duration": 4.1,
            "segments": [{"start": 0, "end": 4.1, "text": "অসমীয়া transcript नमस्ते"}],
        },
        {
            "x-request-id": "req-123",
            "x-ratelimit-remaining-requests": "97",
            "x-ratelimit-reset-requests": "2m",
        },
    )
    settings = Settings(
        _env_file=None,
        groq_api_key=SecretStr("fake-key"),
    )
    provider = GroqTranscriptionProvider(settings, client=client)

    result = asyncio.run(
        provider.transcribe(
            audio_file,
            audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
            language_hint="as",
        )
    )

    assert result.text == "অসমীয়া transcript नमस्ते"
    assert result.language == "as"
    assert result.model == GROQ_MODEL
    assert result.provider_request_id == "req-123"
    assert result.segments[0].start_seconds == 0.0
    assert result.provider_metadata["x_ratelimit_remaining_requests"] == "97"
    assert client.request is not None
    assert client.request["model"] == GROQ_MODEL
    assert client.request["response_format"] == "verbose_json"
    assert client.request["temperature"] == 0.0
    assert client.request["language"] == "as"


def test_groq_automatic_detection_omits_language_and_empty_text_is_not_fabricated(
    tmp_path: Path,
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")
    client = FakeGroqClient({"text": "", "language": "english", "segments": []})
    provider = GroqTranscriptionProvider(
        Settings(_env_file=None, groq_api_key="fake-key"),
        client=client,
    )
    result = asyncio.run(
        provider.transcribe(
            audio_file,
            audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
        )
    )
    with pytest.raises(TranscriptionEmptyResult):
        validate_transcription_result(
            result,
            provider_name="groq",
            audio_duration_seconds=4,
        )
    assert client.request is not None
    assert "language" not in client.request


def test_groq_respects_file_size_limit_without_request(tmp_path: Path) -> None:
    audio_file = tmp_path / "oversized.wav"
    audio_file.write_bytes(b"\0" * 25_000_001)
    client = FakeGroqClient({"text": "not called"})
    provider = GroqTranscriptionProvider(
        Settings(_env_file=None, groq_api_key="fake-key"),
        client=client,
    )

    with pytest.raises(TranscriptionFileTooLarge):
        asyncio.run(
            provider.transcribe(
                audio_file,
                audio=_audio_metadata(size_bytes=25_000_001),
            )
        )
    assert client.request is None


@pytest.mark.parametrize(
    ("error_type", "body", "expected"),
    [
        (RateLimitError, {"error": {"type": "insufficient_quota"}}, TranscriptionQuotaExhausted),
        (RateLimitError, {"error": {"type": "rate_limit_exceeded"}}, TranscriptionRateLimited),
    ],
)
def test_groq_classifies_rate_limit_and_quota_errors(
    tmp_path: Path,
    error_type,
    body: dict[str, object],
    expected: type[Exception],
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")
    response = httpx.Response(
        429,
        headers={"retry-after": "3"},
        request=httpx.Request("POST", "https://api.groq.com/test"),
    )
    error = error_type("request rejected", response=response, body=body)

    class ErrorClient(FakeGroqClient):
        def create(self, *, file, **kwargs):
            del kwargs
            file.read()
            raise error

    provider = GroqTranscriptionProvider(
        Settings(_env_file=None, groq_api_key="fake-key"),
        client=ErrorClient({}),
    )

    with pytest.raises(expected) as raised:
        asyncio.run(
            provider.transcribe(
                audio_file,
                audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
            )
        )
    assert raised.value.retry_after_seconds == 3


def test_cloudflare_requires_credentials_and_uses_documented_direct_schema(
    tmp_path: Path,
) -> None:
    with pytest.raises(TranscriptionProviderNotConfigured):
        CloudflareWhisperProvider(Settings(_env_file=None))

    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"private audio")
    received: dict[str, object] = {}

    async def respond(request: httpx.Request) -> httpx.Response:
        received["url"] = str(request.url)
        received["headers"] = dict(request.headers)
        received["payload"] = request.content
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "text": "হিন্দী नमस्ते",
                    "transcription_info": {
                        "language": "Hindi",
                        "duration": 4.0,
                        "language_probability": 0.98,
                    },
                    "segments": [{"start": 0, "end": 4, "text": "হিন্দী नमस्ते"}],
                },
            },
            headers={"cf-ray": "abc123-SJC"},
        )

    async def transcribe() -> TranscriptionResult:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
        ) as client:
            provider = CloudflareWhisperProvider(
                Settings(
                    _env_file=None,
                    cloudflare_account_id="a" * 32,
                    cloudflare_api_token=SecretStr("fake-token"),
                ),
                client=client,
            )
            return await provider.transcribe(
                audio_file,
                audio=_audio_metadata(
                    size_bytes=audio_file.stat().st_size,
                    content_type="audio/wav",
                ),
                language_hint="hi",
            )

    result = asyncio.run(transcribe())
    payload = json.loads(received["payload"])

    assert result.text == "হিন্দী नमस्ते"
    assert result.language == "hi"
    assert result.model == CLOUDFLARE_MODEL
    assert result.provider_request_id == "abc123-SJC"
    assert result.segments[0].end_seconds == 4.0
    assert payload["task"] == "transcribe"
    assert payload["language"] == "hi"
    assert payload["audio"] == base64.b64encode(b"private audio").decode("ascii")
    assert str(audio_file) not in payload["audio"]
    assert received["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{'a' * 32}/ai/run/{CLOUDFLARE_MODEL}"
    )
    assert "Bearer fake-token" in received["headers"]["authorization"]


@pytest.mark.parametrize("language", ["en", "hi", "as"])
def test_cloudflare_accepts_supported_language_hints(
    tmp_path: Path,
    language: str,
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")

    async def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["language"] == language
        assert payload["task"] == "transcribe"
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {"text": "text", "transcription_info": {"language": language}},
            },
        )

    async def transcribe() -> TranscriptionResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = CloudflareWhisperProvider(
                Settings(
                    _env_file=None,
                    cloudflare_account_id="b" * 32,
                    cloudflare_api_token="fake-token",
                ),
                client=client,
            )
            return await provider.transcribe(
                audio_file,
                audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
                language_hint=language,
            )

    assert asyncio.run(transcribe()).language == language


def test_cloudflare_rejects_response_without_text(tmp_path: Path) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")

    async def respond(_request: httpx.Request) -> httpx.Response:
        del _request
        return httpx.Response(200, json={"success": True, "result": {}})

    async def transcribe() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = CloudflareWhisperProvider(
                Settings(
                    _env_file=None,
                    cloudflare_account_id="c" * 32,
                    cloudflare_api_token="fake-token",
                ),
                client=client,
            )
            await provider.transcribe(
                audio_file,
                audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
            )

    with pytest.raises(TranscriptionInvalidResult):
        asyncio.run(transcribe())


def test_cloudflare_sanitizes_colon_request_id_and_preserves_tracing_metadata(
    tmp_path: Path,
) -> None:
    audio_file = tmp_path / "lecture.wav"
    audio_file.write_bytes(b"audio")

    async def respond(_request: httpx.Request) -> httpx.Response:
        del _request
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "text": "Recognized text",
                    "request_id": "cf-req:abc123:01",
                    "transcription_info": {"language": "en", "duration": 4.0},
                },
            },
        )

    async def transcribe() -> TranscriptionResult:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = CloudflareWhisperProvider(
                Settings(
                    _env_file=None,
                    cloudflare_account_id="e" * 32,
                    cloudflare_api_token="fake-token",
                ),
                client=client,
            )
            return await provider.transcribe(
                audio_file,
                audio=_audio_metadata(size_bytes=audio_file.stat().st_size),
                language_hint="en",
            )

    raw_result = asyncio.run(transcribe())
    validated = validate_transcription_result(
        raw_result,
        provider_name="cloudflare",
        audio_duration_seconds=4,
    )

    assert validated.provider_request_id == "cf-req-abc123-01"
    assert validated.provider_metadata["raw_request_id"] == "cf-req:abc123:01"
