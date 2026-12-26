from __future__ import annotations

import asyncio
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

    def __init__(
        self,
        message: str = "",
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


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


class AIProviderRejected(AIError):
    code = "ai_provider_rejected"


class AIInvalidOutput(AIError):
    code = "invalid_ai_output"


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
        model: str | None = None,
        temperature: float | None = None,
    ) -> AIResult:
        del system_prompt, model, temperature
        if not isinstance(prompt, str) or not prompt.strip():
            raise AIProviderRejected
        marker = "[MOCK ONLY: no AI generation was performed.]"
        if json_mode:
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
        if settings.groq_api_key is None:
            raise AIProviderNotConfigured

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        json_mode: bool = False,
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
        if json_mode:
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
        )


def get_ai_provider(settings: Settings) -> TextGenerationProvider:
    if settings.ai_provider == "mock":
        if settings.environment.casefold() not in {"development", "test"}:
            raise AIProviderNotConfigured
        return MockTextGenerationProvider()
    if settings.ai_provider == "groq":
        _ensure_external_processing_enabled(settings)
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
    model: str | None = None,
    temperature: float | None = None,
    timeout_seconds: float,
) -> AIResult:
    try:
        return await asyncio.wait_for(
            provider.generate(
                prompt,
                system_prompt=system_prompt,
                json_mode=json_mode,
                model=model,
                temperature=temperature,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        raise AITimeout from None
    except AIError:
        raise


def parse_structured_output(
    content: str,
    schema: type[BaseModel],
) -> Any:
    if (
        not isinstance(content, str)
        or not content.strip()
        or len(content) > MAX_AI_RESPONSE_CHARACTERS
        or "\x00" in content
    ):
        raise AIInvalidOutput
    try:
        payload = json.loads(content, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise AIInvalidOutput from None
    if not isinstance(payload, dict):
        raise AIInvalidOutput
    try:
        return schema.model_validate(payload)
    except ValidationError:
        raise AIInvalidOutput from None


async def generate_structured_output(
    provider: TextGenerationProvider,
    *,
    prompt: str,
    schema: type[BaseModel],
    system_prompt: str | None = None,
    timeout_seconds: float,
    model: str | None = None,
    temperature: float | None = None,
) -> Any:
    result = await generate_with_timeout(
        provider,
        prompt,
        system_prompt=system_prompt,
        json_mode=True,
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
        raise AIAuthenticationError
    if status == 429:
        raise AIRateLimited(
            retry_after_seconds=_retry_after_seconds(
                response.headers.get("retry-after"),
            )
        )
    if status in {408, 504}:
        raise AITimeout
    if status >= 500:
        raise AIProviderUnavailable
    if status >= 400:
        raise AIProviderRejected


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
