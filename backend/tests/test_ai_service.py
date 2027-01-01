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
    pydantic_to_groq_schema,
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
        "groq_enabled": True,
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
    assert payload["response_format"]["type"] == "json_schema"
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert payload["response_format"]["json_schema"]["name"] == "GeneratedNote"
    assert payload["model"] == "openai/gpt-oss-20b"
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
            json_schema: dict[str, object] | None = None,
            json_schema_name: str = "schema",
            model: str | None = None,
            temperature: float | None = None,
        ) -> AIResult:
            del prompt, system_prompt, json_mode, json_schema, json_schema_name, model, temperature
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
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "invalid_request_error",
                    "type": "invalid_request_error",
                    "param": "response_format",
                    "message": "secret raw response text must never appear",
                }
            },
        )

    async def malformed_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    with pytest.raises(AITimeout):
        make_provider(timeout_handler)
    with pytest.raises(AIAuthenticationError) as authentication:
        make_provider(unauthorized_handler)
    assert authentication.value.status_code == 401
    assert authentication.value.diagnostic == "authentication_failed"
    with pytest.raises(AIRateLimited) as limited:
        make_provider(rate_limited_handler)
    assert limited.value.retry_after_seconds == 7
    assert limited.value.status_code == 429
    with pytest.raises(AIProviderUnavailable) as unavailable:
        make_provider(server_error_handler)
    assert unavailable.value.status_code == 503
    with pytest.raises(AIProviderRejected) as rejected:
        make_provider(rejected_handler)
    assert rejected.value.status_code == 400
    assert rejected.value.diagnostic == "strict_schema_rejected"
    assert "secret" not in str(rejected.value)
    assert "message" not in str(rejected.value)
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


def test_default_ai_model_is_gpt_oss_20b_and_env_override_is_preserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None)
    assert settings.ai_model == "openai/gpt-oss-20b"

    monkeypatch.setenv("AI_MODEL", "openai/custom-model")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        overridden = get_settings()
        assert overridden.ai_model == "openai/custom-model"
    finally:
        get_settings.cache_clear()


def test_generated_note_schema_is_strict_and_preserves_numeric_application_bounds() -> None:
    schema = pydantic_to_groq_schema(GeneratedNote)

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {
        "summary",
        "key_points",
        "definitions",
        "source_refs",
    }
    assert "title" not in schema
    assert "default" not in schema

    source_refs = schema["properties"]["source_refs"]
    assert source_refs["type"] == "array"
    item_schema = source_refs["items"]
    assert item_schema["type"] == "object"
    assert item_schema["additionalProperties"] is False
    assert item_schema["required"] == ["start_seconds", "end_seconds"]
    assert item_schema["properties"]["start_seconds"]["minimum"] == 0
    assert "exclusiveMinimum" in item_schema["properties"]["end_seconds"]

    with pytest.raises(AIInvalidOutput):
        parse_structured_output(
            json.dumps(
                {
                    "summary": "Summary",
                    "key_points": ["Point"],
                    "definitions": [],
                    "source_refs": [{"start_seconds": 4, "end_seconds": 2}],
                }
            ),
            GeneratedNote,
        )


def test_runtime_environment_groq_settings_are_loaded_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "runtime-only-test-key")
    monkeypatch.setenv("GROQ_ENABLED", "true")
    monkeypatch.setenv("AI_PROVIDER", "groq")
    monkeypatch.setenv("TRANSCRIPTION_PROVIDER", "groq")
    monkeypatch.setenv("TRANSCRIPTION_EXTERNAL_PROCESSING_ENABLED", "true")
    monkeypatch.setenv("GROQ_FREE_TIER_CONFIRMED", "true")
    monkeypatch.setenv("GROQ_DAILY_AUDIO_SECONDS_BUDGET", "180")
    monkeypatch.setenv("AI_USAGE_ACCOUNTING_ENABLED", "true")

    settings = Settings(_env_file=None)
    status = settings.groq_configuration_status()

    assert settings.groq_api_key is not None
    assert settings.groq_enabled is True
    assert settings.ai_provider == "groq"
    assert settings.transcription_provider == "groq"
    assert settings.transcription_external_processing_enabled is True
    assert status["groq_key_configured"] is True
    assert "runtime-only-test-key" not in repr(status)


@pytest.mark.parametrize(
    ("schema_name", "expected_field"),
    [
        ("GeneratedTutorAnswer", "answer"),
        ("GeneratedQuiz", "questions"),
        ("GeneratedFlashcards", "cards"),
        ("GeneratedNote", "summary"),
    ],
)
def test_mock_structured_output_supports_schema_names_without_crashing(
    schema_name: str,
    expected_field: str,
) -> None:
    provider = MockTextGenerationProvider()
    result = asyncio.run(
        provider.generate(
            "test prompt",
            json_schema={"type": "object"},
            json_schema_name=schema_name,
        )
    )
    payload = json.loads(result.content)
    assert expected_field in payload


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


def test_groq_text_generation_requires_explicit_enablement() -> None:
    settings = _settings(groq_enabled=False)

    with pytest.raises(AIProviderNotConfigured, match="GROQ_ENABLED=true"):
        get_ai_provider(settings)


def test_groq_text_generation_requires_usage_accounting() -> None:
    settings = _settings(ai_usage_accounting_enabled=False)

    with pytest.raises(AIProviderNotConfigured, match="AI_USAGE_ACCOUNTING_ENABLED=true"):
        get_ai_provider(settings)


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
