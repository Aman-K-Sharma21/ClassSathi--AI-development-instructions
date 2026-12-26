from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Lecture
from app.models.types import utc_now
from app.services.audio_chunking import (
    AudioChunk,
    merge_chunk_results,
    prepare_audio_chunks,
)
from app.services.transcription import (
    TranscriptionAmbiguousOutcome,
    TranscriptionAudioMetadata,
    TranscriptionAuthenticationError,
    TranscriptionDeferred,
    TranscriptionEmptyResult,
    TranscriptionError,
    TranscriptionFileTooLarge,
    TranscriptionInvalidAudio,
    TranscriptionInvalidResult,
    TranscriptionProvider,
    TranscriptionProviderNotConfigured,
    TranscriptionProviderRejected,
    TranscriptionQuotaExhausted,
    TranscriptionRateLimited,
    TranscriptionResult,
    TranscriptionUsageLimitExceeded,
    TranscriptionTimeout,
    transcribe_with_timeout,
    validate_transcription_result,
)
from app.services.transcription_usage import (
    TranscriptionUsageError,
    TranscriptionUsageLedger,
    UsageReservation,
)


@dataclass(frozen=True)
class TranscriptionRequestContext:
    user_id: UUID
    lecture_id: UUID
    processing_version: int
    attempt_number: int


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    available: bool
    reason: str
    blocked_until: datetime | None = None


class TranscriptionProviderManager:
    provider_name = "provider-manager"

    def __init__(
        self,
        settings: Settings,
        *,
        db: Session | None = None,
        request_context: TranscriptionRequestContext | None = None,
        providers: Mapping[str, TranscriptionProvider] | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.request_context = request_context
        self._injected_providers = dict(providers or {})
        self._usage_ledger = (
            TranscriptionUsageLedger(db, settings) if db is not None else None
        )

    def provider_status(
        self,
        *,
        now: datetime | None = None,
    ) -> dict[str, ProviderStatus]:
        current_time = now or utc_now()
        return {
            name: self._provider_status(name, current_time)
            for name in ("groq", "cloudflare")
        }

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        if self.db is None or self._usage_ledger is None or self.request_context is None:
            raise TranscriptionDeferred(retry_after_seconds=60)
        if not self.settings.transcription_external_processing_enabled:
            raise TranscriptionDeferred(retry_after_seconds=300)

        if self.settings.transcription_routing_mode == "manual":
            ordered = [self.settings.transcription_manual_provider]
        else:
            ordered = [self.settings.transcription_primary_provider]
            if self.settings.transcription_automatic_fallback_enabled:
                ordered.append(self.settings.transcription_backup_provider)

        status = self.provider_status()
        eligible = [name for name in ordered if status[name].available]
        if not eligible:
            self._raise_unavailable(status, ordered)

        attempted_provider = eligible[0]
        try:
            return await self._attempt_provider(
                attempted_provider,
                audio_file,
                audio=audio,
                language_hint=language_hint,
            )
        except TranscriptionError as primary_error:
            if (
                self.settings.transcription_routing_mode != "automatic"
                or not self.settings.transcription_automatic_fallback_enabled
                or not _fallback_is_safe(primary_error)
            ):
                raise

            backup_provider = next(
                (name for name in ordered if name != attempted_provider),
                None,
            )
            if backup_provider is None:
                raise _deferred_after(primary_error) from None
            backup_status = self._provider_status(backup_provider, utc_now())
            if not backup_status.available:
                raise _deferred_after(primary_error) from None
            try:
                return await self._attempt_provider(
                    backup_provider,
                    audio_file,
                    audio=audio,
                    language_hint=language_hint,
                )
            except TranscriptionError as backup_error:
                if isinstance(backup_error, TranscriptionEmptyResult):
                    raise
                if _fallback_is_safe(backup_error):
                    raise _deferred_after(primary_error, backup_error) from None
                raise

    async def _attempt_provider(
        self,
        provider_name: str,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None,
    ) -> TranscriptionResult:
        if self._usage_ledger is None or self.request_context is None:
            raise TranscriptionDeferred(retry_after_seconds=60)
        provider = self._get_provider(provider_name)
        chunk_results: list[tuple[AudioChunk, TranscriptionResult]] = []
        with prepare_audio_chunks(
            audio_file,
            audio=audio,
            settings=self.settings,
            provider=provider_name,
        ) as chunks:
            duration_seconds = max(
                audio.duration_seconds or 0,
                max(
                    chunk.start_seconds + chunk.duration_seconds
                    for chunk in chunks
                ),
            )
            for chunk in chunks:
                chunk_metadata = TranscriptionAudioMetadata(
                    display_name=(
                        audio.display_name
                        if chunk.path == audio_file
                        else f"lecture-audio-chunk-{chunk.index + 1}.mp3"
                    ),
                    content_type=(
                        audio.content_type
                        if chunk.path == audio_file
                        else "audio/mpeg"
                    ),
                    size_bytes=chunk.size_bytes,
                    duration_seconds=chunk.duration_seconds,
                )
                reservation = self._reserve_usage(
                    provider_name,
                    chunk,
                    language_hint,
                )
                try:
                    self._mark_submission_started()
                except TranscriptionUsageError:
                    try:
                        self._usage_ledger.settle(
                            reservation,
                            outcome="released",
                        )
                    except TranscriptionUsageError:
                        raise TranscriptionDeferred(retry_after_seconds=60) from None
                    raise TranscriptionDeferred(retry_after_seconds=60) from None
                try:
                    result = await transcribe_with_timeout(
                        provider,
                        chunk.path,
                        audio=chunk_metadata,
                        language_hint=language_hint,
                        timeout_seconds=self.settings.transcription_timeout_seconds,
                    )
                    validated = validate_transcription_result(
                        result,
                        provider_name=provider_name,
                        audio_duration_seconds=math_ceil(chunk.duration_seconds),
                    )
                except TranscriptionError as exc:
                    self._settle_error(reservation, exc)
                    raise
                except Exception:
                    uncertain = TranscriptionAmbiguousOutcome
                    self._settle_error(reservation, uncertain())
                    raise uncertain from None
                else:
                    try:
                        self._usage_ledger.settle(
                            reservation,
                            outcome="succeeded",
                            result=validated,
                        )
                    except TranscriptionUsageError:
                        raise TranscriptionAmbiguousOutcome from None
                    chunk_results.append((chunk, validated))

        merged = merge_chunk_results(
            chunk_results,
            duration_seconds=duration_seconds,
        )
        return validate_transcription_result(
            merged,
            provider_name=provider_name,
            audio_duration_seconds=math_ceil(duration_seconds),
        )

    def _reserve_usage(
        self,
        provider_name: str,
        chunk: AudioChunk,
        language: str | None,
    ) -> UsageReservation:
        if self._usage_ledger is None or self.request_context is None:
            raise TranscriptionDeferred(retry_after_seconds=60)
        model = (
            "whisper-large-v3-turbo"
            if provider_name == "groq"
            else "@cf/openai/whisper-large-v3-turbo"
        )
        try:
            return self._usage_ledger.reserve(
                user_id=self.request_context.user_id,
                lecture_id=self.request_context.lecture_id,
                provider=provider_name,
                model=model,
                language=language,
                duration_seconds=chunk.duration_seconds,
                processing_version=self.request_context.processing_version,
                attempt_number=self.request_context.attempt_number,
                chunk_index=chunk.index,
            )
        except TranscriptionUsageLimitExceeded:
            raise
        except TranscriptionUsageError:
            raise TranscriptionDeferred(retry_after_seconds=60) from None

    def _settle_error(
        self,
        reservation: UsageReservation,
        error: TranscriptionError,
    ) -> None:
        if self._usage_ledger is None:
            raise TranscriptionAmbiguousOutcome from None
        if isinstance(error, TranscriptionEmptyResult):
            outcome = "empty"
        elif isinstance(
            error,
            (
                TranscriptionTimeout,
                TranscriptionAmbiguousOutcome,
                TranscriptionInvalidResult,
            ),
        ):
            outcome = "uncertain"
        elif isinstance(
            error,
            (
                TranscriptionAuthenticationError,
                TranscriptionFileTooLarge,
                TranscriptionInvalidAudio,
                TranscriptionProviderNotConfigured,
                TranscriptionProviderRejected,
                TranscriptionQuotaExhausted,
                TranscriptionRateLimited,
            ),
        ):
            outcome = "rejected"
        else:
            outcome = "failed"
        try:
            self._usage_ledger.settle(
                reservation,
                outcome=outcome,
                error=error,
            )
        except TranscriptionUsageError:
            raise TranscriptionAmbiguousOutcome from None

    def _mark_submission_started(self) -> None:
        if self.db is None or self.request_context is None:
            raise TranscriptionUsageError
        context = self.request_context
        try:
            self.db.rollback()
            result = self.db.execute(
                update(Lecture)
                .where(
                    Lecture.id == context.lecture_id,
                    Lecture.processing_status == "transcribing",
                    Lecture.processing_version == context.processing_version,
                    Lecture.processing_attempt == context.attempt_number,
                )
                .values(
                    processing_error_code="provider_submission_started",
                    processing_updated_at=utc_now(),
                    updated_at=utc_now(),
                )
            )
            if result.rowcount != 1:
                self.db.rollback()
                raise TranscriptionUsageError
            self.db.commit()
        except TranscriptionUsageError:
            raise
        except SQLAlchemyError:
            self.db.rollback()
            raise TranscriptionUsageError from None

    def _provider_status(
        self,
        provider: str,
        now: datetime,
    ) -> ProviderStatus:
        if not self.settings.transcription_external_processing_enabled:
            return ProviderStatus(provider, False, "external_processing_disabled")
        if self.db is None or self._usage_ledger is None:
            return ProviderStatus(provider, False, "usage_accounting_required")
        if provider == "groq":
            enabled = self.settings.groq_enabled
            free_confirmed = self.settings.groq_free_tier_confirmed
            budget = self.settings.groq_daily_audio_seconds_budget
            credentials_configured = (
                self.settings.groq_api_key is not None
                and bool(self.settings.groq_api_key.get_secret_value())
            )
        else:
            enabled = self.settings.cloudflare_enabled
            free_confirmed = self.settings.cloudflare_free_tier_confirmed
            budget = self.settings.cloudflare_daily_neuron_budget
            credentials_configured = (
                self.settings.cloudflare_account_id is not None
                and self.settings.cloudflare_api_token is not None
                and bool(self.settings.cloudflare_api_token.get_secret_value())
            )
        if not enabled:
            return ProviderStatus(provider, False, "disabled")
        if not free_confirmed:
            return ProviderStatus(provider, False, "free_tier_not_confirmed")
        if budget <= 0:
            return ProviderStatus(provider, False, "application_budget_disabled")
        if not credentials_configured:
            return ProviderStatus(provider, False, "credentials_missing")
        try:
            blocked_until = self._usage_ledger.provider_blocked_until(
                provider,
                now=now,
            )
            self.db.rollback()
        except TranscriptionUsageError:
            return ProviderStatus(provider, False, "usage_ledger_unavailable")
        if blocked_until is not None:
            return ProviderStatus(
                provider,
                False,
                "provider_rate_limited",
                blocked_until=blocked_until,
            )
        return ProviderStatus(provider, True, "available")

    def _get_provider(self, provider: str) -> TranscriptionProvider:
        injected = self._injected_providers.get(provider)
        if injected is not None:
            return injected
        if provider == "groq":
            from app.services.groq_transcription import GroqTranscriptionProvider

            return GroqTranscriptionProvider(self.settings)
        from app.services.cloudflare_transcription import CloudflareWhisperProvider

        return CloudflareWhisperProvider(self.settings)

    def _raise_unavailable(
        self,
        statuses: dict[str, ProviderStatus],
        ordered: list[str],
    ) -> None:
        blocked = [
            status.blocked_until
            for name in ordered
            if (status := statuses[name]).blocked_until is not None
        ]
        if blocked:
            retry_after = max(
                1.0,
                (min(blocked) - datetime.now(timezone.utc)).total_seconds(),
            )
        else:
            retry_after = 300.0
        raise TranscriptionDeferred(retry_after_seconds=retry_after)


def _fallback_is_safe(error: TranscriptionError) -> bool:
    return error.fallback_safe


def _deferred_after(*errors: TranscriptionError) -> TranscriptionDeferred:
    retry_delays = [
        error.retry_after_seconds
        for error in errors
        if error.retry_after_seconds is not None
    ]
    return TranscriptionDeferred(
        retry_after_seconds=max(retry_delays) if retry_delays else 300.0,
    )


def math_ceil(value: float) -> int:
    return int(value) if value.is_integer() else int(value) + 1
