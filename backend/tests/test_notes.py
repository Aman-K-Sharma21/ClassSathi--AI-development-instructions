from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import wave
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Lecture, Note, Subject, Transcript, User
from app.schemas.note import GeneratedNote
from app.services.ai_service import (
    AIInvalidOutput,
    AIProviderUnavailable,
    AIRateLimited,
    AIResult,
)
from app.services.file_service import get_audio_storage
from app.services.notes_service import validate_generated_notes
from app.services.transcription import TranscriptionAudioMetadata, TranscriptionResult
from app.workers.lecture_processor import process_lecture, recover_stale_jobs


class RecordingAIProvider:
    provider_name = "test-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        errors: list[Exception | None] | None = None,
    ) -> None:
        self.payload = payload or {
            "summary": "Cells are the basic units of life.",
            "key_points": ["Cells contain specialized structures."],
            "definitions": [
                {"term": "cell", "definition": "The basic unit of life."}
            ],
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 0.4}],
        }
        self.errors = list(errors or [])
        self.calls = 0
        self.prompts: list[str] = []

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
        del system_prompt, json_mode, json_schema, json_schema_name, model, temperature
        self.calls += 1
        self.prompts.append(prompt)
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        return AIResult(
            content=json.dumps(self.payload),
            provider=self.provider_name,
            model="test-ai-v1",
        )


class SuccessfulTranscriptionProvider:
    provider_name = "test-provider"

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        del audio, language_hint
        assert audio_file.is_file()
        return TranscriptionResult(
            text="A test transcript about cells.",
            language="en",
            segments=(
                # Imported lazily to keep the test helper compact.
                __import__(
                    "app.services.transcription",
                    fromlist=["TranscriptionSegment"],
                ).TranscriptionSegment(0.0, 0.4, "A test transcript about cells."),
            ),
            provider=self.provider_name,
            model="test-v1",
        )


class FailingTranscriptionProvider:
    provider_name = "test-provider"

    async def transcribe(
        self,
        audio_file: Path,
        *,
        audio: TranscriptionAudioMetadata,
        language_hint: str | None = None,
    ) -> TranscriptionResult:
        del audio_file, audio, language_hint
        raise AssertionError("transcription provider must not be called")


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _create_owned_lecture(
    engine: Engine,
    email: str,
    *,
    status: str = "ready",
    with_transcript: bool = True,
    with_note: bool = False,
    include_definitions: bool = True,
) -> tuple[User, UUID, UUID | None, UUID | None]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Notes test user",
    )
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Cell structure",
            processing_status=status,
            processing_stage="notes_complete" if status == "ready" else status,
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        transcript_id = None
        note_id = None
        if with_transcript:
            transcript = Transcript(
                lecture_id=lecture.id,
                processing_version=1,
                text="Cells are the basic units of life.",
                language="en",
                segments=[
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 3.2,
                        "text": "Cells are the basic units of life.",
                    }
                ],
                provider="test-provider",
                include_definitions=include_definitions,
            )
            db.add(transcript)
            db.flush()
            transcript_id = transcript.id
            if with_note:
                note = Note(
                    lecture_id=lecture.id,
                    transcript_id=transcript.id,
                    processing_version=1,
                    summary="Cells are the basic units of life.",
                    key_points=["Cells contain specialized structures."],
                    definitions=[
                        {"term": "cell", "definition": "The basic unit of life."}
                    ],
                    source_refs=[{"start_seconds": 0.0, "end_seconds": 3.2}],
                )
                db.add(note)
                db.flush()
                note_id = note.id
        db.commit()
        db.refresh(user)
        return user, lecture.id, transcript_id, note_id


def _wav_sample() -> bytes:
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 8000)
    return output.getvalue()


def _create_queued_lecture(
    engine: Engine,
    settings: Settings,
    *,
    email: str,
) -> tuple[User, UUID]:
    storage = get_audio_storage(settings)
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Worker notes test user",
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
        stored = storage.store_upload(
            BytesIO(_wav_sample()),
            filename="lecture.wav",
            content_type="audio/wav",
            owner_id=user.id,
            lecture_id=lecture.id,
        )
        lecture.audio_object_key = stored.object_key
        lecture.audio_content_type = stored.content_type
        lecture.audio_size_bytes = stored.size_bytes
        lecture.audio_duration_seconds = stored.duration_seconds
        db.commit()
        db.refresh(user)
        return user, lecture.id


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", f"/api/v1/lectures/{uuid4()}/transcript"),
        ("GET", f"/api/v1/lectures/{uuid4()}/notes"),
        ("GET", f"/api/v1/notes/{uuid4()}"),
    ],
)
def test_new_read_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
) -> None:
    response = auth_client.request(method, path)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_generate_route_requires_authentication(auth_client: TestClient) -> None:
    response = auth_client.post(
        f"/api/v1/lectures/{uuid4()}/notes/generate",
        json={},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_transcript_route_returns_owner_transcript_and_hides_other_users(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, transcript_id, _ = _create_owned_lecture(
        auth_engine,
        "transcript-owner@example.edu",
    )
    _, other_lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "transcript-other@example.edu",
    )
    other_user, _, _, _ = _create_owned_lecture(
        auth_engine,
        "transcript-other-viewer@example.edu",
    )
    owner_headers = _headers(owner, auth_settings)
    other_headers = _headers(other_user, auth_settings)

    own_response = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/transcript",
        headers=owner_headers,
    )
    other_response = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/transcript",
        headers=other_headers,
    )
    missing_response = auth_client.get(
        f"/api/v1/lectures/{uuid4()}/transcript",
        headers=owner_headers,
    )

    assert own_response.status_code == 200
    data = own_response.json()["data"]
    assert data["id"] == str(transcript_id)
    assert data["lecture_id"] == str(lecture_id)
    assert data["language"] == "en"
    assert data["text"] == "Cells are the basic units of life."
    assert data["segments"] == [
        {
            "start_seconds": 0.0,
            "end_seconds": 3.2,
            "text": "Cells are the basic units of life.",
        }
    ]
    assert other_response.status_code == 404
    assert missing_response.status_code == 404
    assert other_lecture_id != lecture_id


def test_transcript_route_reports_processing_not_complete_without_transcript(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "transcript-pending@example.edu",
        status="queued",
        with_transcript=False,
    )
    awaiting_owner, awaiting_lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "transcript-awaiting@example.edu",
        status="awaiting_upload",
        with_transcript=False,
    )

    pending = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/transcript",
        headers=_headers(owner, auth_settings),
    )
    awaiting = auth_client.get(
        f"/api/v1/lectures/{awaiting_lecture_id}/transcript",
        headers=_headers(awaiting_owner, auth_settings),
    )

    assert pending.status_code == 409
    assert pending.json()["error"]["code"] == "processing_not_complete"
    assert awaiting.status_code == 404


def test_notes_list_and_detail_are_owner_scoped(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        "notes-owner@example.edu",
        with_note=True,
    )
    _, other_lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "notes-other-owner@example.edu",
    )
    other_user, _, _, _ = _create_owned_lecture(
        auth_engine,
        "notes-other-viewer@example.edu",
    )
    owner_headers = _headers(owner, auth_settings)
    other_headers = _headers(other_user, auth_settings)

    list_response = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/notes",
        headers=owner_headers,
    )
    other_list = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/notes",
        headers=other_headers,
    )
    detail_response = auth_client.get(
        f"/api/v1/notes/{note_id}",
        headers=owner_headers,
    )
    other_detail = auth_client.get(
        f"/api/v1/notes/{note_id}",
        headers=other_headers,
    )
    missing_detail = auth_client.get(
        f"/api/v1/notes/{uuid4()}",
        headers=owner_headers,
    )
    invalid_pagination = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/notes",
        headers=owner_headers,
        params={"limit": 0},
    )

    assert list_response.status_code == 200
    list_data = list_response.json()["data"]
    assert list_data["pagination"] == {"limit": 20, "offset": 0, "total": 1}
    item = list_data["items"][0]
    assert set(item) == {
        "id",
        "lecture_id",
        "summary",
        "key_points",
        "definitions",
        "source_refs",
        "created_at",
    }
    assert item["id"] == str(note_id)
    assert item["definitions"] == [
        {"term": "cell", "definition": "The basic unit of life."}
    ]
    assert other_list.status_code == 404
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["id"] == str(note_id)
    assert other_detail.status_code == 404
    assert missing_detail.status_code == 404
    assert invalid_pagination.status_code == 422
    assert other_lecture_id != lecture_id


def test_generate_notes_route_queues_new_version_and_copies_transcript(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        "generate-owner@example.edu",
        with_note=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "generate-other@example.edu",
    )
    owner_headers = _headers(owner, auth_settings)

    denied = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=_headers(other, auth_settings),
        json={},
    )
    invalid = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=owner_headers,
        json={"unexpected": True},
    )
    accepted = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=owner_headers,
        json={"include_definitions": False},
    )

    assert denied.status_code == 404
    assert invalid.status_code == 422
    assert accepted.status_code == 202
    data = accepted.json()["data"]
    assert data == {
        "lecture_id": str(lecture_id),
        "status": "queued",
        "status_url": f"/api/v1/lectures/{lecture_id}/processing",
    }
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        assert lecture.processing_version == 2
        assert lecture.processing_status == "queued"
        assert lecture.processing_stage == "queued"
        assert lecture.processing_attempt == 0
        copied = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == 2,
            )
        )
        assert copied is not None
        assert copied.include_definitions is False
        assert copied.text == "Cells are the basic units of life."
        assert copied.segments == [
            {
                "start_seconds": 0.0,
                "end_seconds": 3.2,
                "text": "Cells are the basic units of life.",
            }
        ]
        assert db.get(Note, note_id) is not None


def test_generate_notes_route_rejects_missing_transcript_and_active_processing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, no_transcript_lecture, _, _ = _create_owned_lecture(
        auth_engine,
        "generate-no-transcript@example.edu",
        status="failed",
        with_transcript=False,
    )
    active_owner, active_lecture, _, _ = _create_owned_lecture(
        auth_engine,
        "generate-active@example.edu",
        status="generating_notes",
        with_transcript=True,
    )

    no_transcript = auth_client.post(
        f"/api/v1/lectures/{no_transcript_lecture}/notes/generate",
        headers=_headers(owner, auth_settings),
        json={},
    )
    active = auth_client.post(
        f"/api/v1/lectures/{active_lecture}/notes/generate",
        headers=_headers(active_owner, auth_settings),
        json={},
    )

    assert no_transcript.status_code == 409
    assert no_transcript.json()["error"]["code"] == "transcript_not_ready"
    assert active.status_code == 409
    assert active.json()["error"]["code"] == "processing_in_progress"


def test_worker_generates_and_persists_notes_without_duplicates(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-notes-success@example.edu",
    )
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider()

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
        )
    with Session(auth_engine) as db:
        assert not process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
        )
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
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

    assert lecture is not None
    assert lecture.processing_status == "ready"
    assert lecture.processing_stage == "notes_complete"
    assert lecture.processing_error_code is None
    assert transcript is not None
    assert note is not None
    assert note.transcript_id == transcript.id
    assert note.processing_version == lecture.processing_version
    assert note.summary == "Cells are the basic units of life."
    assert note.key_points == ["Cells contain specialized structures."]
    assert note.definitions == [
        {"term": "cell", "definition": "The basic unit of life."}
    ]
    assert note.source_refs == [{"start_seconds": 0.0, "end_seconds": 0.4}]
    assert transcript_count == 1
    assert note_count == 1
    assert ai_provider.calls == 1
    assert "Worker test lecture" in ai_provider.prompts[0]
    assert "A test transcript about cells." in ai_provider.prompts[0]


def test_failed_notes_generation_preserves_transcript_and_creates_no_note(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email=f"worker-notes-fail-{uuid4()}@example.edu",
    )
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider(errors=[AIInvalidOutput()])

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "invalid_ai_output"
        assert transcript is not None
        assert transcript.text == "A test transcript about cells."
        assert note is None


def test_out_of_bounds_source_refs_are_rejected_without_corrupting_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="worker-notes-bounds@example.edu",
    )
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider(
        payload={
            "summary": "Cells are the basic units of life.",
            "key_points": ["Cells contain specialized structures."],
            "definitions": [],
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 99.0}],
        }
    )

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "invalid_ai_output"
        assert transcript is not None
        assert db.scalar(select(Note).where(Note.lecture_id == lecture_id)) is None


def test_retryable_notes_failure_requeues_and_reuses_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = auth_settings.model_copy(
        update={
            "transcription_max_retries": 1,
            "transcription_retry_delay_seconds": 1,
        }
    )
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        settings,
        email="worker-notes-retry@example.edu",
    )
    storage = get_audio_storage(settings)
    ai_provider = RecordingAIProvider(
        errors=[AIProviderUnavailable(), None],
    )
    first_attempt = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "queued"
        assert lecture.processing_error_code == "provider_unavailable"
        assert lecture.processing_attempt == 1
        assert transcript is not None
        assert db.scalar(select(Note).where(Note.lecture_id == lecture_id)) is None

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            SuccessfulTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt + timedelta(seconds=2),
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        transcript_count = db.scalar(
            select(func.count())
            .select_from(Transcript)
            .where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert lecture.processing_stage == "notes_complete"
        assert lecture.processing_error_code is None
        assert lecture.processing_attempt == 2
        assert note is not None
        assert transcript_count == 1
        assert ai_provider.calls == 2


def test_regeneration_processes_copied_transcript_without_retranscribing(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "regenerate-worker@example.edu",
        with_note=True,
    )
    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=_headers(owner, auth_settings),
        json={},
    )
    assert response.status_code == 202
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider()

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
        )

    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        notes = list(
            db.scalars(
                select(Note)
                .where(Note.lecture_id == lecture_id)
                .order_by(Note.processing_version)
            )
        )
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert lecture.processing_version == 2
        assert len(notes) == 2
        assert [note.processing_version for note in notes] == [1, 2]
        assert ai_provider.calls == 1


def _note_payload(
    *,
    definitions: list[dict[str, str]] | None = None,
    source_refs: list[dict[str, float]] | None = None,
) -> dict[str, object]:
    return {
        "summary": "Cells are the basic units of life.",
        "key_points": ["Cells contain specialized structures."],
        "definitions": definitions if definitions is not None else [],
        "source_refs": (
            source_refs
            if source_refs is not None
            else [{"start_seconds": 0.0, "end_seconds": 0.4}]
        ),
    }


def _add_notes_transcript(
    engine: Engine,
    lecture_id: UUID,
    *,
    include_definitions: bool,
    segments: list[dict[str, object]] | None = None,
) -> None:
    with Session(engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        db.add(
            Transcript(
                lecture_id=lecture_id,
                processing_version=lecture.processing_version,
                text="A test transcript about cells.",
                language="en",
                segments=segments
                or [
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 0.4,
                        "text": "A test transcript about cells.",
                    }
                ],
                provider="test-provider",
                include_definitions=include_definitions,
            )
        )
        db.commit()


def test_include_definitions_false_survives_retryable_notes_failure(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = auth_settings.model_copy(
        update={
            "transcription_max_retries": 1,
            "transcription_retry_delay_seconds": 1,
        }
    )
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        settings,
        email="notes-no-defs-retry@example.edu",
    )
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=False,
    )
    storage = get_audio_storage(settings)
    ai_provider = RecordingAIProvider(
        payload=_note_payload(definitions=[]),
        errors=[AIProviderUnavailable(), None],
    )
    first_attempt = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "queued"
        assert transcript is not None
        assert transcript.include_definitions is False

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt + timedelta(seconds=2),
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert note is not None
        assert note.definitions == []
        assert len(ai_provider.prompts) == 2
        assert all(
            "Return an empty definitions array." in prompt
            for prompt in ai_provider.prompts
        )


def test_include_definitions_false_survives_stale_generating_notes_recovery(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = auth_settings.model_copy(
        update={"transcription_retry_delay_seconds": 1}
    )
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        settings,
        email="notes-no-defs-stale@example.edu",
    )
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=False,
    )
    now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    stale_at = now - timedelta(seconds=settings.worker_stale_job_seconds + 1)
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_status = "generating_notes"
        lecture.processing_stage = "generating_notes"
        lecture.processing_attempt = 1
        lecture.processing_updated_at = stale_at
        db.commit()

    with Session(auth_engine) as db:
        assert recover_stale_jobs(db, settings, now=now) == 1
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "queued"
        assert transcript is not None
        assert transcript.include_definitions is False

    storage = get_audio_storage(settings)
    ai_provider = RecordingAIProvider(payload=_note_payload(definitions=[]))
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
            now=now + timedelta(seconds=2),
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert note is not None
        assert note.definitions == []
        assert "Return an empty definitions array." in ai_provider.prompts[0]


def test_include_definitions_false_survives_manual_processing_retry(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="notes-no-defs-manual-retry@example.edu",
    )
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=False,
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_status = "failed"
        lecture.processing_stage = "failed"
        lecture.processing_error_code = "invalid_ai_output"
        lecture.processing_attempt = 1
        lecture.processing_updated_at = datetime.now(timezone.utc) - timedelta(
            seconds=30
        )
        db.commit()

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/processing/retry",
        headers=_headers(owner, auth_settings),
        json={},
    )

    assert response.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        copied = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == 2,
            )
        )
        assert lecture is not None
        assert lecture.processing_version == 2
        assert lecture.processing_status == "queued"
        assert copied is not None
        assert copied.include_definitions is False

    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider(payload=_note_payload(definitions=[]))
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert note is not None
        assert note.definitions == []
        assert "Return an empty definitions array." in ai_provider.prompts[0]


def test_include_definitions_true_remains_unchanged_through_retry(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    settings = auth_settings.model_copy(
        update={
            "transcription_max_retries": 1,
            "transcription_retry_delay_seconds": 1,
        }
    )
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        settings,
        email="notes-with-defs-retry@example.edu",
    )
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=True,
    )
    storage = get_audio_storage(settings)
    ai_provider = RecordingAIProvider(
        errors=[AIProviderUnavailable(), None],
    )
    first_attempt = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt,
        )
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
            now=first_attempt + timedelta(seconds=2),
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.scalar(select(Note).where(Note.lecture_id == lecture_id))
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "ready"
        assert transcript is not None
        assert transcript.include_definitions is True
        assert note is not None
        assert note.definitions == [
            {"term": "cell", "definition": "The basic unit of life."}
        ]
        assert all(
            "Include only definitions supported by the transcript." in prompt
            for prompt in ai_provider.prompts
        )


def test_definitions_returned_when_disabled_are_rejected_and_not_persisted(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="notes-defs-disabled-reject@example.edu",
    )
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=False,
    )
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider(
        payload=_note_payload(
            definitions=[
                {"term": "cell", "definition": "The basic unit of life."}
            ]
        )
    )

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "invalid_ai_output"
        assert transcript is not None
        assert db.scalar(select(Note).where(Note.lecture_id == lecture_id)) is None


@pytest.mark.parametrize(
    ("start", "end", "accepted"),
    [
        pytest.param(0.5, 1.5, True, id="inside_one_segment"),
        pytest.param(0.0, 2.0, True, id="exact_segment_bounds"),
        pytest.param(0.5, 3.5, False, id="spans_two_segments"),
        pytest.param(0.5, 2.5, False, id="extends_past_segment_boundary"),
        pytest.param(4.0, 5.5, False, id="extends_past_last_segment"),
        pytest.param(2.2, 2.8, False, id="inside_transcript_gap"),
    ],
)
def test_source_references_must_fit_inside_one_transcript_segment(
    start: float,
    end: float,
    accepted: bool,
) -> None:
    segments = [
        {"start_seconds": 0.0, "end_seconds": 2.0, "text": "First segment."},
        {"start_seconds": 3.0, "end_seconds": 5.0, "text": "Second segment."},
    ]
    generated = GeneratedNote.model_validate(
        _note_payload(
            definitions=[],
            source_refs=[{"start_seconds": start, "end_seconds": end}],
        )
    )

    if accepted:
        result = validate_generated_notes(generated, segments)
        assert result is generated
    else:
        with pytest.raises(AIInvalidOutput):
            validate_generated_notes(generated, segments)


def test_invalid_source_reference_does_not_corrupt_or_delete_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    _, lecture_id = _create_queued_lecture(
        auth_engine,
        auth_settings,
        email="notes-invalid-ref-integrity@example.edu",
    )
    original_segments = [
        {"start_seconds": 0.0, "end_seconds": 2.0, "text": "First segment."},
        {"start_seconds": 3.0, "end_seconds": 5.0, "text": "Second segment."},
    ]
    _add_notes_transcript(
        auth_engine,
        lecture_id,
        include_definitions=True,
        segments=original_segments,
    )
    storage = get_audio_storage(auth_settings)
    ai_provider = RecordingAIProvider(
        payload=_note_payload(
            source_refs=[{"start_seconds": 2.2, "end_seconds": 2.8}],
        )
    )

    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
        )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_error_code == "invalid_ai_output"
        assert transcript is not None
        assert transcript.text == "A test transcript about cells."
        assert transcript.segments == original_segments
        assert db.scalar(select(Note).where(Note.lecture_id == lecture_id)) is None


def test_regeneration_uses_only_transcript_for_current_processing_version(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        "regeneration-current-version@example.edu",
        with_note=True,
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_version = 3
        db.add(
            Transcript(
                lecture_id=lecture_id,
                processing_version=3,
                text="Current version transcript.",
                language="en",
                segments=[
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 1.5,
                        "text": "Current version transcript.",
                    }
                ],
                provider="test-provider",
                include_definitions=True,
            )
        )
        db.commit()

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=_headers(owner, auth_settings),
        json={"include_definitions": False},
    )

    assert response.status_code == 202
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        copied = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == 4,
            )
        )
        transcript_versions = sorted(
            db.scalars(
                select(Transcript.processing_version).where(
                    Transcript.lecture_id == lecture_id
                )
            )
        )
        assert lecture is not None
        assert lecture.processing_version == 4
        assert lecture.processing_status == "queued"
        assert copied is not None
        assert copied.text == "Current version transcript."
        assert copied.include_definitions is False
        assert transcript_versions == [1, 3, 4]
        assert db.get(Note, note_id) is not None


def test_regeneration_rejects_transcript_older_than_current_processing_version(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        "regeneration-older-version@example.edu",
        with_note=True,
    )
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_version = 2
        db.commit()

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=_headers(owner, auth_settings),
        json={},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "transcript_not_ready"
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
        assert lecture.processing_version == 2
        assert [transcript.processing_version for transcript in transcripts] == [1]
        assert db.get(Note, note_id) is not None


def test_failed_newer_transcription_cannot_regenerate_from_older_transcript(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        "regeneration-failed-newer@example.edu",
        with_note=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "regeneration-failed-newer-other@example.edu",
    )
    failed_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        assert lecture is not None
        lecture.processing_version = 2
        lecture.processing_status = "failed"
        lecture.processing_stage = "failed"
        lecture.processing_error_code = "provider_unavailable"
        lecture.processing_attempt = 1
        lecture.processing_updated_at = failed_at
        db.commit()

    owner_headers = _headers(owner, auth_settings)
    denied = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=_headers(other, auth_settings),
        json={},
    )
    rejected = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=owner_headers,
        json={},
    )

    assert denied.status_code == 404
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "transcript_not_ready"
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
        assert lecture.processing_version == 2
        assert lecture.processing_status == "failed"
        assert lecture.processing_stage == "failed"
        assert lecture.processing_error_code == "provider_unavailable"
        assert lecture.processing_attempt == 1
        assert lecture.processing_updated_at == failed_at
        assert [transcript.processing_version for transcript in transcripts] == [1]
        assert db.get(Note, note_id) is not None

    notes_response = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/notes",
        headers=owner_headers,
    )
    assert notes_response.status_code == 200
    assert notes_response.json()["data"]["pagination"]["total"] == 1


def test_notes_generation_queue_response_and_processing_status_are_consistent(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "notes-queue-contract@example.edu",
        with_note=True,
    )
    headers = _headers(owner, auth_settings)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=headers,
        json={"include_definitions": False},
    )

    assert response.status_code == 202
    assert response.json()["data"] == {
        "lecture_id": str(lecture_id),
        "status": "queued",
        "status_url": f"/api/v1/lectures/{lecture_id}/processing",
    }
    queued = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
        headers=headers,
    )
    assert queued.status_code == 200
    queued_data = queued.json()["data"]
    assert queued_data["lecture_id"] == str(lecture_id)
    assert queued_data["processing_status"] == "queued"
    assert queued_data["processing_stage"] == "queued"
    assert queued_data["processing_attempt"] == 0
    assert queued_data["error"] is None

    storage = get_audio_storage(auth_settings)
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            auth_settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=RecordingAIProvider(payload=_note_payload(definitions=[])),
        )

    completed = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
        headers=headers,
    )
    assert completed.status_code == 200
    completed_data = completed.json()["data"]
    assert completed_data["processing_status"] == "ready"
    assert completed_data["processing_stage"] == "notes_complete"
    assert completed_data["processing_attempt"] == 1
    assert completed_data["error"] is None


@pytest.mark.parametrize(
    ("provider_error", "internal_error_code"),
    [
        pytest.param(
            AIRateLimited("raw provider response secret=raw-secret"),
            "ai_provider_rate_limited",
            id="rate_limited",
        ),
        pytest.param(
            AIProviderUnavailable("Bearer raw-secret provider response"),
            "provider_unavailable",
            id="unavailable",
        ),
    ],
)
def test_async_provider_failures_are_visible_safely_through_processing_status(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    provider_error: Exception,
    internal_error_code: str,
) -> None:
    settings = auth_settings.model_copy(
        update={"transcription_max_retries": 0},
    )
    owner, lecture_id, _, note_id = _create_owned_lecture(
        auth_engine,
        f"notes-async-provider-failure-{uuid4()}@example.edu",
        with_note=True,
    )
    headers = _headers(owner, auth_settings)

    queued = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/notes/generate",
        headers=headers,
        json={"include_definitions": False},
    )
    assert queued.status_code == 202
    assert queued.json()["data"]["status"] == "queued"

    storage = get_audio_storage(settings)
    ai_provider = RecordingAIProvider(errors=[provider_error])
    with Session(auth_engine) as db:
        assert process_lecture(
            db,
            lecture_id,
            settings,
            storage,
            FailingTranscriptionProvider(),
            ai_provider=ai_provider,
        )

    assert ai_provider.calls == 1
    with Session(auth_engine) as db:
        lecture = db.get(Lecture, lecture_id)
        note = db.get(Note, note_id)
        copied = db.scalar(
            select(Transcript).where(
                Transcript.lecture_id == lecture_id,
                Transcript.processing_version == 2,
            )
        )
        assert lecture is not None
        assert lecture.processing_status == "failed"
        assert lecture.processing_stage == "failed"
        assert lecture.processing_error_code == internal_error_code
        assert lecture.processing_attempt == 1
        assert copied is not None
        assert note is not None

    processing = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/processing",
        headers=headers,
    )

    assert processing.status_code == 200
    data = processing.json()["data"]
    assert data["processing_status"] == "failed"
    assert data["processing_stage"] == "failed"
    assert data["processing_attempt"] == 1
    assert data["error"] == {
        "code": "processing_failed",
        "message": "Lecture processing failed.",
    }
    for forbidden in (
        "raw-secret",
        "raw provider response",
        "Bearer",
        "A test transcript about cells.",
        "test-ai",
        "traceback",
    ):
        assert forbidden not in processing.text

    notes = auth_client.get(
        f"/api/v1/lectures/{lecture_id}/notes",
        headers=headers,
    )
    assert notes.status_code == 200
    assert notes.json()["data"]["pagination"]["total"] == 1
