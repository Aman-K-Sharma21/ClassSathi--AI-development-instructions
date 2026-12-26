import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.schemas.note import GeneratedNote
from app.services.ai_service import (
    AIAuthenticationError,
    AIExternalProcessingDisabled,
    AIInvalidOutput,
    AIProviderNotConfigured,
    AIProviderRejected,
    AIProviderUnavailable,
    AIRateLimited,
    AIResult,
    AITimeout,
    GroqTextGenerationProvider,
    MockTextGenerationProvider,
    generate_structured_output,
    generate_with_timeout,
    get_ai_provider,
    parse_structured_output,
)


def _valid_note_payload() -> dict[str, object]:
    return {
        "summary": "Cells are the basic units of life.",
        "key_points": ["Cells contain specialized structures."],
        "definitions": [{"term": "cell", "definition": "The basic unit of life."}],
        "source_refs": [{"start_seconds": 0.0, "end_seconds": 3.2}],
    }


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "groq_api_key": SecretStr("fake-test-key"),
        "ai_provider": "groq",
        "transcription_external_processing_enabled": True,
    }
    values.update(overrides)
    return Settings(**values)


def test_groq_provider_requests_json_and_parses_structured_output() -> None:
    received: dict[str, object] = {}

    async def respond(request: httpx.Request) -> httpx.Response:
        received["url"] = str(request.url)
        received["headers"] = dict(request.headers)
        received["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "llama-3.3-70b-versatile",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(_valid_note_payload()),
                        }
                    }
                ],
            },
            headers={"x-request-id": "req-123"},
        )

    async def run() -> GeneratedNote:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
        ) as client:
            provider = GroqTextGenerationProvider(_settings(), client=client)
            return await generate_structured_output(
                provider,
                prompt="Generate notes.",
                schema=GeneratedNote,
                system_prompt="Return JSON.",
                timeout_seconds=5,
            )

    note = asyncio.run(run())
    payload = received["payload"]

    assert isinstance(note, GeneratedNote)
    assert note.summary == "Cells are the basic units of life."
    assert received["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert "Bearer fake-test-key" in received["headers"]["authorization"]
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["model"] == "llama-3.3-70b-versatile"
    assert payload["temperature"] == 0.0
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1]["content"] == "Generate notes."


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "```json\n{}\n```",
        "[]",
        '{"summary": NaN}',
    ],
)
def test_invalid_json_is_rejected(content: str) -> None:
    with pytest.raises(AIInvalidOutput):
        parse_structured_output(content, GeneratedNote)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"summary": "", "key_points": ["Point"]},
        {"summary": "Summary", "key_points": []},
        {"summary": "Summary", "key_points": ["Point"], "extra": "value"},
        {
            "summary": "Summary",
            "key_points": ["Point"],
            "source_refs": [{"start_seconds": 4, "end_seconds": 2}],
        },
        {
            "summary": "Summary",
            "key_points": ["Point"],
            "definitions": [{"term": "", "definition": "Definition"}],
        },
    ],
)
def test_invalid_schema_is_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(AIInvalidOutput):
        parse_structured_output(json.dumps(payload), GeneratedNote)


def test_provider_timeout_from_slow_provider_becomes_ai_timeout() -> None:
    class SlowProvider:
        provider_name = "slow"

        async def generate(
            self,
            prompt: str,
            *,
            system_prompt: str | None = None,
            json_mode: bool = False,
            model: str | None = None,
            temperature: float | None = None,
        ) -> AIResult:
            del prompt, system_prompt, json_mode, model, temperature
            await asyncio.sleep(0.05)
            return AIResult(content="{}", provider=self.provider_name)

    with pytest.raises(AITimeout):
        asyncio.run(
            generate_with_timeout(
                SlowProvider(),
                "prompt",
                timeout_seconds=0.001,
            )
        )


def test_http_timeout_and_status_errors_are_mapped() -> None:
    def make_provider(handler):
        async def run() -> AIResult:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
            ) as client:
                provider = GroqTextGenerationProvider(_settings(), client=client)
                return await provider.generate("prompt", json_mode=True)

        return asyncio.run(run())

    async def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    async def unauthorized_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    async def rate_limited_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "7"})

    async def server_error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    async def rejected_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400)

    async def malformed_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    with pytest.raises(AITimeout):
        make_provider(timeout_handler)
    with pytest.raises(AIAuthenticationError):
        make_provider(unauthorized_handler)
    with pytest.raises(AIRateLimited) as limited:
        make_provider(rate_limited_handler)
    assert limited.value.retry_after_seconds == 7
    with pytest.raises(AIProviderUnavailable):
        make_provider(server_error_handler)
    with pytest.raises(AIProviderRejected):
        make_provider(rejected_handler)
    with pytest.raises(AIInvalidOutput):
        make_provider(malformed_handler)


def test_invalid_model_output_is_rejected() -> None:
    async def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not json"}}]},
        )

    async def run() -> GeneratedNote:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
        ) as client:
            provider = GroqTextGenerationProvider(_settings(), client=client)
            return await generate_structured_output(
                provider,
                prompt="prompt",
                schema=GeneratedNote,
                timeout_seconds=5,
            )

    with pytest.raises(AIInvalidOutput):
        asyncio.run(run())


def test_provider_factory_fails_closed_and_mock_is_labeled() -> None:
    with pytest.raises(AIProviderNotConfigured):
        get_ai_provider(Settings(_env_file=None))

    mock = get_ai_provider(
        Settings(_env_file=None, environment="test", ai_provider="mock")
    )
    assert isinstance(mock, MockTextGenerationProvider)
    result = asyncio.run(mock.generate("prompt", json_mode=True))

    assert result.provider == "mock"
    assert "MOCK ONLY" in result.content


def test_configured_groq_is_blocked_when_external_processing_is_disabled() -> None:
    requests = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        raise AssertionError("HTTP request must not be made")

    settings = _settings(transcription_external_processing_enabled=False)

    with pytest.raises(AIExternalProcessingDisabled) as error:
        get_ai_provider(settings)
    with pytest.raises(AIProviderNotConfigured):
        asyncio.run(
            _generate_blocked(
                settings,
                respond,
                "private transcript content",
            )
        )

    assert not requests
    assert "fake-test-key" not in str(error.value)
    assert "private transcript content" not in str(error.value)


def test_external_processing_enabled_allows_groq_provider_initialization() -> None:
    settings = _settings(transcription_external_processing_enabled=True)

    provider = get_ai_provider(settings)

    assert isinstance(provider, GroqTextGenerationProvider)
    assert provider.provider_name == "groq"


def test_groq_without_api_key_fails_safely() -> None:
    settings = _settings(
        groq_api_key=None,
        transcription_external_processing_enabled=True,
    )

    with pytest.raises(AIProviderNotConfigured) as error:
        get_ai_provider(settings)

    assert "fake-test-key" not in str(error.value)


def test_disabled_provider_and_disabled_external_processing_make_no_request() -> None:
    requests = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, json={"choices": []})

    with pytest.raises(AIProviderNotConfigured):
        get_ai_provider(Settings(_env_file=None, ai_provider="unconfigured"))

    settings = _settings(transcription_external_processing_enabled=False)
    with pytest.raises(AIProviderNotConfigured):
        asyncio.run(
            _generate_blocked(
                settings,
                respond,
                "sensitive lecture transcript",
            )
        )

    assert requests == 0


def test_groq_generation_rechecks_privacy_setting_before_request() -> None:
    requests = 0

    async def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        raise AssertionError("HTTP request must not be made")

    settings = _settings(transcription_external_processing_enabled=True)

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
        ) as client:
            provider = GroqTextGenerationProvider(settings, client=client)
            settings.transcription_external_processing_enabled = False
            await provider.generate(
                "secret transcript that must stay local",
                json_mode=True,
            )

    with pytest.raises(AIExternalProcessingDisabled) as error:
        asyncio.run(run())

    assert requests == 0
    assert "fake-test-key" not in str(error.value)
    assert "secret transcript that must stay local" not in str(error.value)


async def _generate_blocked(
    settings: Settings,
    handler,
    prompt: str,
) -> AIResult:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
    ) as client:
        try:
            provider = GroqTextGenerationProvider(settings, client=client)
        except AIProviderNotConfigured:
            raise
        return await provider.generate(prompt, json_mode=True)
