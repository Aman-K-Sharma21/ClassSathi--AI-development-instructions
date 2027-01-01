from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
from threading import Event
import wave
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Lecture, Note, Subject, Transcript, User
from app.services.ai_service import AIResult
from app.services.file_service import AudioStorage, get_audio_storage
from app.services.provider_manager import (
    TranscriptionProviderManager,
    TranscriptionRequestContext,
)
from app.services.transcription import (
    TranscriptionAudioMetadata,
    TranscriptionProviderUnavailable,
    TranscriptionResult,
)
from app.workers.lecture_processor import (
    claim_lecture,
    claim_queued_lecture,
    process_claimed_lecture,
    process_lecture,
    recover_stale_jobs,
    run_worker,
)


class SuccessfulProvider:
    provider_name = "test-provider"

    def __init__(self) -> None:
        self.audio_path: Path | None = None
        self.audio_metadata: TranscriptionAudioMetadata | None = None

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        self.audio_path = audio_file
        self.audio_metadata = audio
        return TranscriptionResult(
            text="A test transcript.",
            language=language_hint or "en",
            segments=(),
            provider=self.provider_name,
            model="test-v1",
        )


class SuccessfulAIProvider:
    provider_name = "test-ai"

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
        return AIResult(
            content=json.dumps(
                {
                    "summary": "Cells are the basic units of life.",
                    "key_points": ["Cells contain specialized structures."],
                    "definitions": [],
                    "source_refs": [],
                }
            ),
            provider=self.provider_name,
            model="test-ai-v1",
        )


class UnavailableProvider:
    provider_name = "test-provider"

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        del audio_file, audio, language_hint
        raise TranscriptionProviderUnavailable


class InvalidResultProvider:
    provider_name = "test-provider"

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        del audio_file, audio, language_hint
        return TranscriptionResult(
            text="",
            language=None,
            segments=(),
            provider=self.provider_name,
        )


def _wav_sample() -> bytes:
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 800)
    return output.getvalue()


def _create_queued_lecture(
    engine: Engine,
    settings: Settings,
    *,
    email: str,
    with_audio: bool = True,
) -> tuple[User, UUID, AudioStorage, str | None]:
    storage = get_audio_storage(settings)
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Transcription test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Worker test lecture",
            processing_status="queued",
            processing_stage="queued",
            processing_attempt=0,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()

        stored_key = None
        if with_audio:
            stored = storage.store_upload(
                BytesIO(_wav_sample()),
                filename="lecture.wav",
                content_type="audio/wav",
                owner_id=user.id,
                lecture_id=lecture.id,
            )
            stored_key = stored.object_key
            lecture.audio_object_key = stored.object_key
            lecture.audio_content_type = stored.content_type
            lecture.audio_size_bytes = stored.size_bytes
            lecture.audio_duration_seconds = stored.duration_seconds
        db.commit()
        db.refresh(user)
        return user, lecture.id, storage, stored_key


def _settings_with_retries(
    settings: Settings,
    *,
    retries: int,
    retry_delay: int = 1,
) -> Settings:
    return settings.model_copy(
        update={
            "transcription_max_retries": retries,
            "transcription_retry_delay_seconds": retry_delay,
        }
    )


def test_queued_lecture_retrieves_private_audio_and_persists_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, lecture_id, storage, object_key = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-success@example.edu",
    )
    provider = SuccessfulProvider()

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            provider,
            ai_provider=SuccessfulAIProvider(),
        )

    assert provider.audio_path is not None
    assert provider.audio_path.is_file()
    assert object_key is not None
    assert object_key not in str(provider.audio_path)
    assert provider.audio_metadata is not None
    assert provider.audio_metadata.display_name == "lecture-audio.wav"
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.subject.user_id == user.id
        assert lecture.processing_status == "ready"
        assert lecture.processing_stage == "notes_complete"
        assert lecture.processing_attempt == 1
        assert lecture.processing_error_code is None
        assert transcript is not None
        assert transcript.processing_version == lecture.processing_version
        assert transcript.text == "A test transcript."
        assert transcript.provider == "test-provider"
        assert transcript.segments == []
        assert object_key not in transcript.text
        assert note is not None
        assert note.transcript_id == transcript.id
        assert note.summary == "Cells are the basic units of life."


def test_repeated_processing_does_not_duplicate_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id, storage, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-repeat@example.edu",
    )
    provider = SuccessfulProvider()

    ai_provider = SuccessfulAIProvider()
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            provider,
            ai_provider=ai_provider,
        )
    with Session(auth_engine) as db:
        assert not process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            provider,
            ai_provider=ai_provider,
        )
        transcript_count = db.scalar(
            select(func.count())
            .select_from(Transcript)
            .where(Transcript.lecture_id == lecture_id)
        )
        note_count = db.scalar(
            select(func.count())
            .select_from(Note)
            .where(Note.lecture_id == lecture_id)
        )

    assert transcript_count == 1
    assert note_count == 1


def test_two_worker_claims_cannot_claim_the_same_queued_lecture(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-claim@example.edu",
        with_audio=False,
    )

    with Session(auth_engine) as first_db:
        first_claim = claim_queued_lecture(first_db, auth_settings)
    with Session(auth_engine) as second_db:
        second_claim = claim_queued_lecture(second_db, auth_settings)

    assert first_claim == lecture_id
    assert second_claim is None


def test_first_worker_claim_does_not_apply_retry_backoff(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-initial-claim@example.edu",
        with_audio=False,
    )
    uploaded_at = datetime.now(timezone.utc)
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_updated_at = uploaded_at
        db.commit()

    with Session(auth_engine) as db:
        assert claim_lecture(db, lecture_id, auth_settings, now=uploaded_at)
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "transcribing"
        assert lecture.processing_attempt == 1


def test_invalid_lecture_is_not_processed_and_worker_honors_shutdown(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    storage = get_audio_storage(auth_settings)
    with Session(auth_engine) as db:
        assert not process_lecture(
            db,
            uuid4(),
            auth_settings,
            storage,
            SuccessfulProvider(),
        )

    shutdown = Event()
    shutdown.set()
    run_worker(auth_settings, stop_event=shutdown)


def test_missing_audio_fails_without_calling_provider(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    user, lecture_id, storage, object_key = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-missing-audio@example.edu",
    )
    assert object_key is not None
    storage.delete_object(
        object_key,
        owner_id=user.id,
        lecture_id=lecture_id,
    )
    provider = SuccessfulProvider()

    with Session(auth_engine) as db:
        assert process_lecture(db, lecture_id, auth_settings, storage, provider)

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "audio_missing"
    assert provider.audio_path is None


def test_storage_reference_cannot_access_another_owners_audio(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id, storage, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-owner@example.edu",
        with_audio=False,
    )
    other_owner_id = uuid4()
    other_lecture_id = uuid4()
    other_audio = storage.store_upload(
        BytesIO(_wav_sample()),
        filename="other.wav",
        content_type="audio/wav",
        owner_id=other_owner_id,
        lecture_id=other_lecture_id,
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.audio_object_key = other_audio.object_key
        lecture.audio_content_type = other_audio.content_type
        lecture.audio_size_bytes = other_audio.size_bytes
        lecture.audio_duration_seconds = other_audio.duration_seconds
        db.commit()
    provider = SuccessfulProvider()

    with Session(auth_engine) as db:
        assert process_lecture(db, lecture_id, auth_settings, storage, provider)

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "audio_reference_invalid"
    assert provider.audio_path is None
    storage.delete_object(
        other_audio.object_key,
        owner_id=other_owner_id,
        lecture_id=other_lecture_id,
    )


def test_retryable_provider_failures_are_bounded_and_delayed(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = _settings_with_retries(auth_settings, retries=1)
    _, lecture_id, storage, _ = _create_queued_lecture(
        auth_engine,
        settings,
        email="worker-retry@example.edu",
    )
    first_attempt = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            UnavailableProvider(),
            now=first_attempt,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "queued"
        assert lecture.processing_attempt == 1
        assert claim_queued_lecture(db, settings, now=first_attempt) is None
        assert claim_queued_lecture(
            db,
            settings,
            now=first_attempt + timedelta(seconds=2),
        ) == lecture_id
    with Session(auth_engine) as db:
        assert process_claimed_lecture(
            db,
            lecture_id,
            settings,
            storage,
            UnavailableProvider(),
            now=first_attempt + timedelta(seconds=2),
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_attempt == 2
        assert lecture.processing_error_code == "provider_unavailable"


def test_invalid_provider_output_fails_and_preserves_previous_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id, storage, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-invalid-result@example.edu",
    )
    with Session(auth_engine) as db:
        db.add(
            Transcript(
                lecture_id=lecture_id,
                processing_version=0,
                text="Previously successful transcript.",
                language="en",
                segments=[],
                provider="test-provider",
            )
        )
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_version = 1
        db.commit()

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            InvalidResultProvider(),
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcripts = list(
            db.scalars(
                select(Transcript)
                .where(Transcript.lecture_id == lecture_id)
                .order_by(Transcript.processing_version)
            )
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "empty_transcription"
        assert len(transcripts) == 1
        assert transcripts[0].text == "Previously successful transcript."


def test_stale_processing_jobs_are_requeued_or_failed_by_retry_budget(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = _settings_with_retries(auth_settings, retries=1)
    _, retry_lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        settings,
        email="worker-stale-retry@example.edu",
        with_audio=False,
    )
    _, failed_lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        settings,
        email="worker-stale-fail@example.edu",
        with_audio=False,
    )
    _, uncertain_lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        settings,
        email="worker-stale-uncertain@example.edu",
        with_audio=False,
    )
    now = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
    stale_at = now - timedelta(seconds=settings.worker_stale_job_seconds + 1)
    with Session(auth_engine) as db:
        retry_lecture = db.get(Lecture, retry_lecture_id)
        failed_lecture = db.get(Lecture, failed_lecture_id)
        uncertain_lecture = db.get(Lecture, uncertain_lecture_id)
        assert retry_lecture is not None
        assert failed_lecture is not None
        assert uncertain_lecture is not None
        retry_lecture.processing_status = "transcribing"
        retry_lecture.processing_attempt = 1
        retry_lecture.processing_updated_at = stale_at
        failed_lecture.processing_status = "transcribing"
        failed_lecture.processing_attempt = 2
        failed_lecture.processing_updated_at = stale_at
        uncertain_lecture.processing_status = "transcribing"
        uncertain_lecture.processing_attempt = 1
        uncertain_lecture.processing_error_code = "provider_submission_started"
        uncertain_lecture.processing_updated_at = stale_at
        db.commit()

    with Session(auth_engine) as db:
        assert recover_stale_jobs(db, settings, now=now) == 3
    with Session(auth_engine) as db:
        retry_lecture = db.get(Lecture, retry_lecture_id)
        failed_lecture = db.get(Lecture, failed_lecture_id)
        uncertain_lecture = db.get(Lecture, uncertain_lecture_id)
        assert retry_lecture is not None
        assert failed_lecture is not None
        assert uncertain_lecture is not None
        assert retry_lecture.processing_status == "queued"
        assert retry_lecture.processing_error_code == "worker_interrupted"
        assert failed_lecture.processing_status == "failed"
        assert failed_lecture.processing_error_code == "worker_interrupted"
        assert uncertain_lecture.processing_status == "failed"
        assert uncertain_lecture.processing_error_code == "provider_outcome_uncertain"


def test_status_and_retry_routes_are_authenticated_and_owner_scoped(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, object_key = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-api-owner@example.edu",
    )
    other_user = User(
        email="worker-api-other@example.edu",
        password_hash="unused-test-password-hash",
        display_name="Other student",
    )
    with Session(auth_engine) as db:
        db.add(other_user)
        db.flush()
        other_user_id = other_user.id
        other_subject = Subject(user_id=other_user.id, name="Other subject")
        db.add(other_subject)
        db.flush()
        other_lecture = Lecture(
            subject_id=other_subject.id,
            title="Other lecture",
            processing_status="awaiting_upload",
        )
        db.add(other_lecture)
        db.commit()
        other_lecture_id = other_lecture.id

    unauthorized_status = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
    )
    unauthorized_retry = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        json={},
    )
    owner_headers = {
        "Authorization": f"Bearer {create_access_token(owner.id, auth_settings)}",
    }
    other_headers = {
        "Authorization": (
            f"Bearer {create_access_token(other_user_id, auth_settings)}"
        ),
    }
    owner_status = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
        headers=owner_headers,
    )
    retry_not_failed = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers=owner_headers,
        json={},
    )
    other_status = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
        headers=other_headers,
    )
    missing_status = auth_client.get(
        f"/api/v1/lectures/{uuid4()}/processing",
        headers=owner_headers,
    )

    assert unauthorized_status.status_code == 401
    assert unauthorized_retry.status_code == 401
    assert owner_status.status_code == 200
    assert owner_status.json()["data"]["processing_status"] == "queued"
    assert retry_not_failed.status_code == 409
    assert other_status.status_code == 404
    assert missing_status.status_code == 404
    assert object_key is not None
    assert object_key not in owner_status.text
    assert str(auth_settings.audio_upload_dir) not in owner_status.text
    assert other_lecture_id != lecture_id


def test_failed_lecture_retry_queues_a_new_processing_version(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, object_key = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-api-retry@example.edu",
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_status = "failed"
        lecture.processing_stage = "failed"
        lecture.processing_error_code = "provider_error"
        lecture.processing_updated_at = datetime.now(timezone.utc)
        db.commit()
        original_version = lecture.processing_version

    headers = {
        "Authorization": f"Bearer {create_access_token(owner.id, auth_settings)}",
    }
    cooldown_response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers=headers,
        json={},
    )
    assert cooldown_response.status_code == 409
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_updated_at = datetime.now(timezone.utc) - timedelta(
            seconds=10,
        )
        db.commit()

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers=headers,
        json={},
    )

    assert response.status_code == 202
    response_data = response.json()["data"]
    assert response_data["processing_status"] == "queued"
    assert response_data["processing_attempt"] == 0
    assert response_data["error"] is None
    assert object_key is not None
    assert object_key not in response.text
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_version == original_version + 1
        assert lecture.processing_status == "queued"


@pytest.mark.parametrize(
    "error_code",
    ["provider_timeout", "provider_outcome_uncertain"],
)
def test_uncertain_provider_submission_cannot_be_retried_blindly(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    error_code: str,
) -> None:
    owner, lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email=f"uncertain-{error_code}@example.edu",
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_status = "failed"
        lecture.processing_stage = "failed"
        lecture.processing_error_code = error_code
        lecture.processing_updated_at = datetime.now(timezone.utc) - timedelta(
            seconds=auth_settings.transcription_retry_delay_seconds + 1,
        )
        original_version = lecture.processing_version
        db.commit()

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers={
            "Authorization": f"Bearer {create_access_token(owner.id, auth_settings)}",
        },
        json={},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "processing_not_retryable"
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_version == original_version


def test_worker_processes_lecture_through_provider_manager(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    class ManagedStubProvider:
        provider_name = "groq"

        async def transcribe(
            self,
            audio_file: Path,
            *,
            audio: TranscriptionAudioMetadata,
            language_hint: str | None = None,
        ) -> TranscriptionResult:
            assert audio_file.is_file()
            assert audio.size_bytes > 0
            return TranscriptionResult(
                text="Managed provider transcript.",
                language=language_hint or "en",
                segments=(),
                provider="groq",
                model="whisper-large-v3-turbo",
            )

    owner, lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-managed@example.edu",
    )
    settings = auth_settings.model_copy(
        update={
            "transcription_external_processing_enabled": True,
            "groq_enabled": True,
            "groq_free_tier_confirmed": True,
            "groq_api_key": SecretStr("groq-test-key"),
            "groq_daily_audio_seconds_budget": 3600,
        }
    )
    storage = get_audio_storage(settings)
    with Session(auth_engine) as db:
        assert claim_lecture(db, lecture_id, settings) is True
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        manager = TranscriptionProviderManager(
            settings,
            db=db,
            request_context=TranscriptionRequestContext(
                user_id=owner.id,
                lecture_id=lecture_id,
                processing_version=lecture.processing_version,
                attempt_number=lecture.processing_attempt,
            ),
            providers={"groq": ManagedStubProvider()},
        )
        assert (
            process_claimed_lecture(
                db,
                lecture_id,
                settings,
                storage,
                manager,
                ai_provider=SuccessfulAIProvider(),
            )
            is True
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert lecture.processing_error_code is None
        assert transcript is not None
        assert transcript.provider == "groq"
        assert transcript.text == "Managed provider transcript."
        assert note is not None


def test_worker_rejects_disallowed_provider_from_provider_manager(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    class DisallowedResultManager:
        provider_name = "provider-manager"

        async def transcribe(
            self,
            audio_file: Path,
            *,
            audio: TranscriptionAudioMetadata,
            language_hint: str | None = None,
        ) -> TranscriptionResult:
            del audio_file, audio, language_hint
            return TranscriptionResult(
                text="Unexpected provider output.",
                language="en",
                segments=(),
                provider="untrusted-provider",
                model="unexpected-model",
            )

    _, lecture_id, _, _ = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-disallowed-provider@example.edu",
    )
    storage = get_audio_storage(auth_settings)
    with Session(auth_engine) as db:
        assert (
            process_lecture(
                db,
                lecture_id,
                auth_settings,
                storage,
                DisallowedResultManager(),
            )
            is True
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "invalid_transcription_result"
        assert transcript is None
