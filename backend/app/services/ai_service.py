from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import re
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings

GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_AI_RESPONSE_CHARACTERS = 500_000
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MODEL_PATTERN = re.compile(r"^[@A-Za-z0-9][@A-Za-z0-9._/-]{0,127}$")


class AIError(Exception):
    code = "ai_generation_failed"
    retryable = False
    status_code: int | None = None

    def __init__(
        self,
        message: str = "",
        *,
        retry_after_seconds: float | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.status_code = status_code


class AIProviderNotConfigured(AIError):
    code = "provider_not_configured"
    retryable = True


class AIExternalProcessingDisabled(AIProviderNotConfigured):
    code = "external_processing_disabled"

    def __init__(
        self,
        message: str = "External AI processing is disabled.",
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message, retry_after_seconds=retry_after_seconds)


class AIProviderUnavailable(AIError):
    code = "provider_unavailable"
    retryable = True


class AITimeout(AIError):
    code = "ai_provider_timeout"
    retryable = True


class AIRateLimited(AIError):
    code = "ai_provider_rate_limited"
    retryable = True


class AIAuthenticationError(AIError):
    code = "ai_authentication_failed"

    def __init__(
        self,
        message: str = "",
        *,
        status_code: int = 401,
        diagnostic: str = "authentication_failed",
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.diagnostic = diagnostic


class AIProviderRejected(AIError):
    code = "ai_provider_rejected"

    def __init__(
        self,
        message: str = "",
        *,
        status_code: int = 400,
        diagnostic: str = "provider_rejected",
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.diagnostic = diagnostic


class AIInvalidOutput(AIError):
    code = "invalid_ai_output"

    def __init__(self, message: str = "", *, diagnostic: str | None = None) -> None:
        super().__init__(message)
        self.diagnostic = diagnostic


class AIUsageLimitExceeded(AIError):
    code = "ai_usage_limit_exceeded"
    retryable = False

    def __init__(
        self,
        message: str = "The AI usage limit was reached.",
        *,
        retry_after_seconds: float | None = None,
        concurrency: bool = False,
    ) -> None:
        super().__init__(message, retry_after_seconds=retry_after_seconds)
        self.concurrency = concurrency


class AIUsageUnavailable(AIError):
    code = "ai_usage_unavailable"
    retryable = False


@dataclass(frozen=True)
class AIResult:
    content: str
    provider: str
    model: str | None = None
    request_id: str | None = None
    provider_metadata: dict[str, str | int | float | bool | None] = field(
        default_factory=dict,
    )


class TextGenerationProvider(Protocol):
    provider_name: str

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
    ) -> AIResult: ...


class MockTextGenerationProvider:
    provider_name = "mock"
    model_name = "mock-placeholder-v1"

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
        del system_prompt, model, temperature
        if not isinstance(prompt, str) or not prompt.strip():
            raise AIProviderRejected
        marker = "[MOCK ONLY: no AI generation was performed.]"
        if json_mode or json_schema is not None:
            schema_name = json_schema_name.casefold()
            if "tutor" in schema_name:
                content = json.dumps(
                    {
                        "answer": marker,
                        "cited_passage_ids": [],
                    }
                )
            elif "quiz" in schema_name:
                content = json.dumps(
                    {
                        "questions": [
                            {
                                "prompt": "Which result was produced by the mock AI provider?",
                                "options": ["Mock only", "Real recognition", "External AI", "Unknown"],
                                "correct_answer": "Mock only",
                                "explanation": "This response is test-only and not real AI output.",
                                "source_refs": [
                                    {"start_seconds": 0.0, "end_seconds": 1.0}
                                ],
                            }
                        ]
                    }
                )
            elif "flashcard" in schema_name:
                content = json.dumps(
                    {
                        "cards": [
                            {
                                "front": "Mock AI flashcard?",
                                "back": "Test-only placeholder.",
                                "source_refs": [
                                    {"start_seconds": 0.0, "end_seconds": 1.0}
                                ],
                            }
                        ]
                    }
                )
            else:
                content = json.dumps(
                    {
                        "summary": marker,
                        "key_points": [marker],
                        "definitions": [],
                        "source_refs": [],
                    }
                )
        else:
            content = marker
        return AIResult(
            content=content,
            provider=self.provider_name,
            model=self.model_name,
        )


class GroqTextGenerationProvider:
    provider_name = "groq"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        model: str | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.model_name = model or settings.ai_model
        _ensure_external_processing_enabled(settings)
        if not settings.groq_enabled:
            raise AIProviderNotConfigured(
                "GROQ_ENABLED=true is required for Groq AI generation."
            )
        if (
            settings.groq_api_key is None
            or not settings.groq_api_key.get_secret_value().strip()
        ):
            raise AIProviderNotConfigured(
                "GROQ_API_KEY is required for Groq AI generation."
            )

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
        _ensure_external_processing_enabled(self.settings)
        if not isinstance(prompt, str) or not prompt.strip():
            raise AIProviderRejected

        api_key = self.settings.groq_api_key
        if api_key is None:
            raise AIProviderNotConfigured
        effective_model = model or self.model_name
        if not isinstance(effective_model, str) or not _MODEL_PATTERN.fullmatch(
            effective_model,
        ) or ".." in effective_model:
            raise AIProviderRejected
        effective_temperature = (
            self.settings.ai_temperature if temperature is None else temperature
        )
        if (
            isinstance(effective_temperature, bool)
            or not isinstance(effective_temperature, (int, float))
            or not math.isfinite(effective_temperature)
            or effective_temperature < 0
        ):
            raise AIProviderRejected

        messages: list[dict[str, str]] = []
        if system_prompt is not None and system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, object] = {
            "model": effective_model,
            "messages": messages,
            "temperature": float(effective_temperature),
        }
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": json_schema_name,
                    "strict": True,
                    "schema": json_schema,
                },
            }
        elif json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            if self.client is None:
                async with httpx.AsyncClient(
                    timeout=self.settings.ai_timeout_seconds,
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        GROQ_CHAT_COMPLETIONS_URL,
                        json=payload,
                        headers=headers,
                    )
            else:
                response = await self.client.post(
                    GROQ_CHAT_COMPLETIONS_URL,
                    json=payload,
                    headers=headers,
                )
        except httpx.TimeoutException:
            raise AITimeout from None
        except httpx.TransportError:
            raise AIProviderUnavailable from None

        _raise_for_status(response)
        try:
            body = response.json()
        except (ValueError, TypeError):
            raise AIInvalidOutput from None
        if not isinstance(body, dict):
            raise AIInvalidOutput
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIInvalidOutput
        first_choice = choices[0]
        if not isinstance(first_choice, dict):
            raise AIInvalidOutput
        message = first_choice.get("message")
        if not isinstance(message, dict):
            raise AIInvalidOutput
        content = message.get("content")
        if (
            not isinstance(content, str)
            or not content.strip()
            or len(content) > MAX_AI_RESPONSE_CHARACTERS
            or "\x00" in content
        ):
            raise AIInvalidOutput

        response_model = body.get("model")
        if not isinstance(response_model, str) or not _MODEL_PATTERN.fullmatch(
            response_model,
        ):
            response_model = effective_model
        request_id = response.headers.get("x-request-id")
        if not isinstance(request_id, str) or not _SAFE_ID.fullmatch(request_id):
            request_id = None
        return AIResult(
            content=content,
            provider=self.provider_name,
            model=response_model,
            request_id=request_id,
            provider_metadata=_extract_usage_metadata(body.get("usage")),
        )


def _extract_usage_metadata(usage: object) -> dict[str, int]:
    if not isinstance(usage, dict):
        return {}
    metadata: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            metadata[f"usage_{key}"] = value
    return metadata


def get_ai_provider(settings: Settings) -> TextGenerationProvider:
    if settings.ai_provider == "mock":
        if settings.environment.casefold() not in {"development", "test"}:
            raise AIProviderNotConfigured
        return MockTextGenerationProvider()
    if settings.ai_provider == "groq":
        _ensure_external_processing_enabled(settings)
        if not settings.groq_enabled:
            raise AIProviderNotConfigured(
                "GROQ_ENABLED=true is required for Groq AI generation."
            )
        if settings.groq_api_key is None or not settings.groq_api_key.get_secret_value().strip():
            raise AIProviderNotConfigured(
                "GROQ_API_KEY is required for Groq AI generation."
            )
        if not settings.ai_usage_accounting_enabled:
            raise AIProviderNotConfigured(
                "AI_USAGE_ACCOUNTING_ENABLED=true is required for Groq AI generation."
            )
        return GroqTextGenerationProvider(settings)
    raise AIProviderNotConfigured


def _ensure_external_processing_enabled(settings: Settings) -> None:
    if not settings.transcription_external_processing_enabled:
        raise AIExternalProcessingDisabled


async def generate_with_timeout(
    provider: TextGenerationProvider,
    prompt: str,
    *,
    system_prompt: str | None = None,
    json_mode: bool = False,
    json_schema: dict[str, object] | None = None,
    json_schema_name: str = "schema",
    model: str | None = None,
    temperature: float | None = None,
    timeout_seconds: float,
    before_call: Callable[[], None] | None = None,
) -> AIResult:
    try:
        if before_call is not None:
            before_call()
        return await asyncio.wait_for(
            provider.generate(
                prompt,
                system_prompt=system_prompt,
                json_mode=json_mode,
                json_schema=json_schema,
                json_schema_name=json_schema_name,
                model=model,
                temperature=temperature,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        raise AITimeout from None
    except AIError:
        raise


_FENCED_JSON_OBJECT = re.compile(
    r"\A```(?:json)?[ \t]*(?:\r?\n)?(?P<body>.*?)(?:\r?\n)?```[ \t]*\Z",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_structured_json_text(content: str) -> str:
    """Unwrap one Markdown JSON code fence without accepting prose."""
    text = content.strip()
    if not text.startswith("```"):
        return text
    match = _FENCED_JSON_OBJECT.fullmatch(text)
    if match is None:
        return text
    return match.group("body").strip()


def parse_structured_output(
    content: str,
    schema: type[BaseModel],
    *,
    normalize_payload: Callable[[dict[str, object]], dict[str, object]] | None = None,
) -> Any:
    if (
        not isinstance(content, str)
        or not content.strip()
        or len(content) > MAX_AI_RESPONSE_CHARACTERS
        or "\x00" in content
    ):
        raise AIInvalidOutput(diagnostic="invalid_content")
    try:
        payload = json.loads(
            _normalize_structured_json_text(content),
            parse_constant=_reject_json_constant,
        )
    except (json.JSONDecodeError, TypeError, ValueError):
        raise AIInvalidOutput(diagnostic="invalid_json") from None
    if not isinstance(payload, dict):
        raise AIInvalidOutput(diagnostic="invalid_json_structure")
    if normalize_payload is not None:
        payload = normalize_payload(payload)
    try:
        return schema.model_validate(payload)
    except ValidationError:
        raise AIInvalidOutput(diagnostic="schema_validation") from None


def pydantic_to_groq_schema(
    schema_class: type[BaseModel],
) -> dict[str, object]:
    """Convert a Pydantic model to a Groq strict-mode compatible JSON Schema.

    Removes unsupported constraints, inlines nested definitions, makes all
    properties required, and sets additionalProperties to false on every object.
    """
    raw = schema_class.model_json_schema()
    defs = raw.pop("$defs", {}) if isinstance(raw, dict) else {}

    _UNSUPPORTED_KEYS = frozenset(
        {
            "title",
            "default",
            "examples",
            "deprecated",
            "readOnly",
            "writeOnly",
            "$schema",
            "minLength",
            "maxLength",
            "minItems",
            "maxItems",
            "pattern",
            "format",
        }
    )

    def _resolve_ref(ref: str) -> dict[str, object] | None:
        if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
            return None
        name = ref.split("/")[-1]
        definition = defs.get(name)
        if isinstance(definition, dict):
            return dict(definition)
        return None

    def _clean(obj: object, _seen_refs: frozenset[str] | None = None) -> object:
        if _seen_refs is None:
            _seen_refs = frozenset()
        if isinstance(obj, dict):
            # Handle $ref by inlining
            ref = obj.get("$ref")
            if isinstance(ref, str):
                resolved = _resolve_ref(ref)
                if resolved is not None and ref not in _seen_refs:
                    merged = dict(resolved)
                    # Apply any sibling keys (rare but possible)
                    for key, value in obj.items():
                        if key != "$ref":
                            merged[key] = value
                    return _clean(merged, _seen_refs | {ref})
                # If can't resolve, return a permissive object
                return {"type": "object", "additionalProperties": True}

            result: dict[str, object] = {}
            for key, value in obj.items():
                if key in _UNSUPPORTED_KEYS:
                    continue
                if key == "$defs":
                    continue
                result[key] = _clean(value, _seen_refs)

            # Make all properties required
            if "properties" in result and isinstance(result["properties"], dict):
                props = result["properties"]
                if isinstance(props, dict):
                    result["required"] = list(props.keys())
                    result["additionalProperties"] = False

            # Ensure objects with properties have additionalProperties: false
            if result.get("type") == "object" and "properties" in result:
                result["additionalProperties"] = False

            # Ensure nested objects in items also get cleaned
            if "items" in result:
                result["items"] = _clean(result["items"], _seen_refs)

            return result
        if isinstance(obj, list):
            return [_clean(item, _seen_refs) for item in obj]
        return obj

    cleaned = _clean(raw)
    if not isinstance(cleaned, dict):
        raise ValueError("schema conversion failed")
    # Ensure top-level is an object with additionalProperties: false
    cleaned.setdefault("type", "object")
    if cleaned.get("type") == "object":
        cleaned["additionalProperties"] = False
    # Remove $defs if present
    cleaned.pop("$defs", None)
    return cleaned


async def generate_structured_output(
    provider: TextGenerationProvider,
    *,
    prompt: str,
    schema: type[BaseModel],
    system_prompt: str | None = None,
    timeout_seconds: float,
    model: str | None = None,
    temperature: float | None = None,
    json_schema_name: str | None = None,
) -> Any:
    groq_schema = pydantic_to_groq_schema(schema)
    schema_name = json_schema_name or getattr(schema, "__name__", "schema")
    # Normalize schema name to a safe identifier
    schema_name = re.sub(r"[^A-Za-z0-9_-]", "_", schema_name)
    result = await generate_with_timeout(
        provider,
        prompt,
        system_prompt=system_prompt,
        json_schema=groq_schema,
        json_schema_name=schema_name,
        model=model,
        temperature=temperature,
        timeout_seconds=timeout_seconds,
    )
    if not isinstance(result, AIResult):
        raise AIInvalidOutput
    return parse_structured_output(result.content, schema)


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status in {401, 403}:
        raise AIAuthenticationError(
            status_code=status,
            diagnostic=(
                "authentication_failed"
                if status == 401
                else "permission_denied"
            ),
        )
    if status == 429:
        raise AIRateLimited(
            retry_after_seconds=_retry_after_seconds(
                response.headers.get("retry-after"),
            ),
            status_code=429,
        )
    if status in {408, 504}:
        raise AITimeout(status_code=status)
    if status >= 500:
        raise AIProviderUnavailable(status_code=status)
    if status >= 400:
        raise AIProviderRejected(
            status_code=status,
            diagnostic=_safe_rejection_diagnostic(response),
        )


def _safe_rejection_diagnostic(response: httpx.Response) -> str:
    if response.status_code != 400:
        return f"http_{response.status_code}_rejected"
    try:
        body = response.json()
    except (ValueError, TypeError):
        return "http_400_rejected"
    if not isinstance(body, dict):
        return "http_400_rejected"
    error = body.get("error")
    if not isinstance(error, dict):
        return "http_400_rejected"
    values = (
        error.get("code"),
        error.get("type"),
        error.get("param"),
    )
    combined = " ".join(
        value.casefold()
        for value in values
        if isinstance(value, str)
    )
    if "schema" in combined or "response_format" in combined:
        return "strict_schema_rejected"
    if "invalid_request" in combined:
        return "invalid_request"
    if "model" in combined:
        return "model_rejected"
    return "http_400_rejected"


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


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")
