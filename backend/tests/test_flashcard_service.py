import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Flashcard, Lecture, Subject, Transcript, User
from app.schemas.flashcard import GeneratedFlashcards
from app.services.ai_service import (
    AIExternalProcessingDisabled,
    AIInvalidOutput,
    AIResult,
)
from app.services.flashcard_service import (
    FlashcardLectureNotFound,
    FlashcardPersistenceError,
    FlashcardRequestError,
    FlashcardSourceNotReady,
    generate_flashcards,
    validate_generated_flashcards,
)


class RecordingFlashcardAIProvider:
    provider_name = "test-flashcard-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        content: str | None = None,
    ) -> None:
        self.payload = payload
        self.content = content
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
        content = (
            self.content
            if self.content is not None
            else json.dumps(self.payload or {"cards": []})
        )
        return AIResult(
            content=content,
            provider=self.provider_name,
            model="test-flashcard-v1",
        )


def _valid_cards(count: int = 2) -> list[dict[str, object]]:
    cards = [
        {
            "front": "What is the basic unit of life?",
            "back": "The cell is the basic unit of life.",
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}],
        },
        {
            "front": "What surrounds the cell?",
            "back": "The cell membrane surrounds the cell.",
            "source_refs": [{"start_seconds": 2.0, "end_seconds": 4.0}],
        },
        {
            "front": "What do cells contain?",
            "back": "Cells contain specialized structures.",
            "source_refs": [{"start_seconds": 4.0, "end_seconds": 6.0}],
        },
    ]
    return cards[:count]


def _valid_payload(count: int = 2) -> dict[str, object]:
    return {"cards": _valid_cards(count)}


def _create_owned_lecture(
    engine: Engine,
    email: str,
    *,
    status: str = "ready",
    processing_version: int = 1,
    transcript_version: int | None = None,
    with_transcript: bool = True,
    with_existing_flashcard: bool = False,
) -> tuple[User, UUID, UUID | None, UUID | None]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Flashcard test user",
    )
    transcript_id: UUID | None = None
    existing_flashcard_id: UUID | None = None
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
            processing_version=processing_version,
        )
        db.add(lecture)
        db.flush()
        if with_transcript:
            transcript = Transcript(
                lecture_id=lecture.id,
                processing_version=transcript_version or processing_version,
                text=(
                    "The cell is the basic unit of life. "
                    "The cell membrane surrounds the cell. "
                    "Cells contain specialized structures."
                ),
                language="en",
                segments=[
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 2.0,
                        "text": "The cell is the basic unit of life.",
                    },
                    {
                        "start_seconds": 2.0,
                        "end_seconds": 4.0,
                        "text": "The cell membrane surrounds the cell.",
                    },
                    {
                        "start_seconds": 4.0,
                        "end_seconds": 6.0,
                        "text": "Cells contain specialized structures.",
                    },
                ],
                provider="test-provider",
            )
            db.add(transcript)
            db.flush()
            transcript_id = transcript.id
        if with_existing_flashcard:
            existing = Flashcard(
                user_id=user.id,
                lecture_id=lecture.id,
                front="Existing front",
                back="Existing back",
                source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
            )
            db.add(existing)
            db.flush()
            existing_flashcard_id = existing.id
        db.commit()
        db.refresh(user)
        return user, lecture.id, transcript_id, existing_flashcard_id


def _flashcard_count(engine: Engine) -> int:
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(Flashcard)) or 0


def test_generate_flashcards_persists_valid_cards_with_model_fields(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, transcript_id, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-success@example.edu",
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(2))
    generated_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        cards = generate_flashcards(
            db,
            owner.id,
            lecture_id,
            auth_settings,
            count=2,
            provider=provider,
            now=generated_at,
        )

    assert provider.calls == 1
    assert "Create exactly 2 flashcards." in provider.prompts[0]
    assert "The cell is the basic unit of life." in provider.prompts[0]
    assert "Cell structure" in provider.prompts[0]
    assert "Treat the lecture title, transcript, and timestamped segments" in (
        provider.prompts[0]
    )
    assert len(cards) == 2
    assert all(card.id is not None for card in cards)
    first, second = cards
    assert first.user_id == owner.id
    assert first.lecture_id == lecture_id
    assert first.front == "What is the basic unit of life?"
    assert first.back == "The cell is the basic unit of life."
    assert first.source_refs == [{"start_seconds": 0.0, "end_seconds": 2.0}]
    assert first.interval_days == 0
    assert first.ease_factor == Decimal("2.50")
    assert first.due_at == generated_at
    assert first.created_at == generated_at
    assert first.updated_at == generated_at
    assert second.user_id == owner.id
    assert second.lecture_id == lecture_id
    assert second.front == "What surrounds the cell?"
    assert second.back == "The cell membrane surrounds the cell."
    assert second.source_refs == [{"start_seconds": 2.0, "end_seconds": 4.0}]
    assert _flashcard_count(auth_engine) == 2
    assert transcript_id is not None


def test_invalid_json_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-invalid-json@example.edu",
    )
    provider = RecordingFlashcardAIProvider(content="not json at all")

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda c: c.pop("front"), id="missing_front"),
        pytest.param(lambda c: c.pop("back"), id="missing_back"),
        pytest.param(
            lambda c: c.update(source_refs=[]),
            id="missing_source_refs",
        ),
        pytest.param(
            lambda c: c.update(source_refs="0-2"),
            id="malformed_source_refs",
        ),
        pytest.param(
            lambda c: c.update(
                source_refs=[{"start_seconds": 2.0, "end_seconds": 2.0}]
            ),
            id="empty_source_ref_range",
        ),
        pytest.param(
            lambda c: c.update(
                source_refs=[
                    {
                        "start_seconds": 0.0,
                        "end_seconds": 2.0,
                        "extra": True,
                    }
                ]
            ),
            id="extra_source_ref_key",
        ),
        pytest.param(lambda c: c.update(front="x" * 501), id="front_too_long"),
        pytest.param(lambda c: c.update(back="x" * 2001), id="back_too_long"),
        pytest.param(lambda c: c.update(extra_field="unexpected"), id="extra_key"),
    ],
)
def test_invalid_schema_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
    mutate,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-invalid-schema-{uuid4()}@example.edu",
    )
    payload = _valid_payload(2)
    first_card = payload["cards"][0]
    assert isinstance(first_card, dict)
    mutate(first_card)
    provider = RecordingFlashcardAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda c: c.update(front=""), id="empty_front"),
        pytest.param(lambda c: c.update(front="   "), id="blank_front"),
        pytest.param(lambda c: c.update(back=""), id="empty_back"),
        pytest.param(lambda c: c.update(back="   "), id="blank_back"),
    ],
)
def test_empty_front_or_back_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
    mutate,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-empty-{uuid4()}@example.edu",
    )
    payload = _valid_payload(2)
    first_card = payload["cards"][0]
    assert isinstance(first_card, dict)
    mutate(first_card)
    provider = RecordingFlashcardAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_duplicate_cards_are_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-duplicate@example.edu",
    )
    payload = _valid_payload(2)
    duplicate = dict(payload["cards"][1])
    duplicate["front"] = " what is the basic unit of life "
    payload["cards"] = [payload["cards"][0], duplicate]
    provider = RecordingFlashcardAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_unsupported_content_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-ungrounded@example.edu",
    )
    payload = _valid_payload(1)
    card = payload["cards"][0]
    assert isinstance(card, dict)
    card.update(
        {
            "front": "Which planet is the largest?",
            "back": "Jupiter is the largest planet.",
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}],
        }
    )
    provider = RecordingFlashcardAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=1,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    ("ref_start", "ref_end"),
    [
        pytest.param(0.0, 2.5, id="spans_two_segments"),
        pytest.param(5.5, 6.5, id="past_last_segment"),
        pytest.param(5.1, 5.5, id="outside_transcript"),
        pytest.param(2.02, 2.08, id="inside_transcript_gap"),
    ],
)
def test_invalid_source_references_are_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
    ref_start: float,
    ref_end: float,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-source-ref-{uuid4()}@example.edu",
    )
    with Session(auth_engine) as db:
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert transcript is not None
        transcript.segments = [
            {
                "start_seconds": 0.0,
                "end_seconds": 2.0,
                "text": "The cell is the basic unit of life.",
            },
            {
                "start_seconds": 2.1,
                "end_seconds": 4.0,
                "text": "The cell membrane surrounds the cell.",
            },
        ]
        db.commit()
    payload = _valid_payload(1)
    card = payload["cards"][0]
    assert isinstance(card, dict)
    card["source_refs"] = [
        {"start_seconds": ref_start, "end_seconds": ref_end}
    ]
    provider = RecordingFlashcardAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=1,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_validate_generated_flashcards_rejects_no_valid_segments() -> None:
    generated = GeneratedFlashcards.model_validate(_valid_payload(1))
    with pytest.raises(AIInvalidOutput):
        validate_generated_flashcards(
            generated,
            [],
            expected_card_count=1,
        )


def test_wrong_card_count_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-wrong-count@example.edu",
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(2))

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=3,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_failed_persistence_rolls_back_partial_flashcard_batch(
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-persistence-failure@example.edu",
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(2))

    with Session(auth_engine) as db:
        def fail_commit() -> None:
            raise SQLAlchemyError("simulated database failure")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(FlashcardPersistenceError):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _flashcard_count(auth_engine) == 0


def test_external_processing_privacy_gate_is_respected(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-privacy-gate@example.edu",
    )
    settings = auth_settings.model_copy(
        update={
            "ai_provider": "groq",
            "groq_api_key": "fake-secret-key",
            "transcription_external_processing_enabled": False,
        }
    )

    with Session(auth_engine) as db:
        with pytest.raises(AIExternalProcessingDisabled) as error:
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                settings,
                count=2,
            )

    assert "fake-secret-key" not in str(error.value)
    assert _flashcard_count(auth_engine) == 0


def test_lecture_ownership_is_enforced(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, existing_flashcard_id = _create_owned_lecture(
        auth_engine,
        "flashcard-owner@example.edu",
        with_existing_flashcard=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "flashcard-other-user@example.edu",
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(FlashcardLectureNotFound):
            generate_flashcards(
                db,
                other.id,
                lecture_id,
                auth_settings,
                count=1,
                provider=provider,
            )

    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 1
    with Session(auth_engine) as db:
        existing = db.get(Flashcard, existing_flashcard_id)
        assert existing is not None
        assert existing.user_id == owner.id
        assert existing.front == "Existing front"


def test_existing_flashcards_are_preserved_when_generating_more(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, existing_flashcard_id = _create_owned_lecture(
        auth_engine,
        "flashcard-preserve-existing@example.edu",
        with_existing_flashcard=True,
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(2))

    with Session(auth_engine) as db:
        created = generate_flashcards(
            db,
            owner.id,
            lecture_id,
            auth_settings,
            count=2,
            provider=provider,
        )
        created_ids = [card.id for card in created]

    assert provider.calls == 1
    assert len(created_ids) == 2
    assert existing_flashcard_id not in created_ids
    assert _flashcard_count(auth_engine) == 3
    with Session(auth_engine) as db:
        existing = db.get(Flashcard, existing_flashcard_id)
        assert existing is not None
        assert existing.user_id == owner.id
        assert existing.lecture_id == lecture_id
        assert existing.front == "Existing front"
        assert existing.back == "Existing back"
        assert existing.source_refs == [
            {"start_seconds": 0.0, "end_seconds": 2.0}
        ]
        assert existing.interval_days == 0
        assert existing.ease_factor == Decimal("2.50")


@pytest.mark.parametrize(
    (
        "status",
        "lecture_version",
        "transcript_version",
        "with_transcript",
    ),
    [
        pytest.param("ready", 2, 1, True, id="stale_transcript_version"),
        pytest.param("failed", 1, 1, True, id="lecture_not_ready"),
        pytest.param("generating_notes", 1, 1, True, id="active_processing"),
        pytest.param("ready", 1, 1, False, id="missing_transcript"),
    ],
)
def test_flashcard_generation_requires_ready_current_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
    status: str,
    lecture_version: int,
    transcript_version: int,
    with_transcript: bool,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-source-version-{uuid4()}@example.edu",
        status=status,
        processing_version=lecture_version,
        transcript_version=transcript_version,
        with_transcript=with_transcript,
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(FlashcardSourceNotReady):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=1,
                provider=provider,
            )

    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 0


@pytest.mark.parametrize(
    "count",
    [
        pytest.param(0, id="zero_cards"),
        pytest.param(21, id="too_many_cards"),
        pytest.param(True, id="boolean_count"),
    ],
)
def test_invalid_generation_request_is_rejected(
    auth_engine: Engine,
    auth_settings: Settings,
    count: int,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"flashcard-request-validation-{uuid4()}@example.edu",
    )
    provider = RecordingFlashcardAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(FlashcardRequestError):
            generate_flashcards(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                count=count,
                provider=provider,
            )

    assert provider.calls == 0
    assert _flashcard_count(auth_engine) == 0
