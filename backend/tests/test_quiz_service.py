import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Lecture, Question, Quiz, Subject, Transcript, User
from app.schemas.quiz import GeneratedQuiz, QuizResponse
from app.services.ai_service import (
    AIExternalProcessingDisabled,
    AIInvalidOutput,
    AIProviderUnavailable,
    AIResult,
)
from app.services.quiz_service import (
    QuizLectureNotFound,
    QuizPersistenceError,
    QuizRequestError,
    QuizSourceNotReady,
    generate_quiz,
    validate_generated_quiz,
)


class RecordingQuizAIProvider:
    provider_name = "test-quiz-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        content: str | None = None,
        errors: list[Exception | None] | None = None,
    ) -> None:
        self.payload = payload
        self.content = content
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
        content = (
            self.content
            if self.content is not None
            else json.dumps(self.payload or {"questions": []})
        )
        return AIResult(
            content=content,
            provider=self.provider_name,
            model="test-quiz-v1",
        )


def _valid_questions(count: int = 2) -> list[dict[str, object]]:
    questions = [
        {
            "prompt": "What is the basic unit of life?",
            "options": ["Cell", "Organ", "Tissue", "Molecule"],
            "correct_answer": "Cell",
            "explanation": "The transcript identifies the cell as the basic unit of life.",
            "source_refs": [{"start_seconds": 0.0, "end_seconds": 2.0}],
        },
        {
            "prompt": "What surrounds the cell?",
            "options": ["Cell membrane", "Ribosome", "Nucleus", "Molecule"],
            "correct_answer": "Cell membrane",
            "explanation": "The transcript says the cell membrane surrounds the cell.",
            "source_refs": [{"start_seconds": 2.0, "end_seconds": 4.0}],
        },
        {
            "prompt": "What do cells contain?",
            "options": ["Specialized structures", "Only water", "Only salts", "No organelles"],
            "correct_answer": "Specialized structures",
            "explanation": "The transcript says cells contain specialized structures.",
            "source_refs": [{"start_seconds": 4.0, "end_seconds": 6.0}],
        },
    ]
    return questions[:count]


def _valid_payload(count: int = 2) -> dict[str, object]:
    return {"questions": _valid_questions(count)}


def _create_owned_lecture(
    engine: Engine,
    email: str,
    *,
    status: str = "ready",
    processing_version: int = 1,
    transcript_version: int | None = None,
    with_transcript: bool = True,
    with_existing_quiz: bool = False,
) -> tuple[User, UUID, UUID | None, UUID | None]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Quiz test user",
    )
    transcript_id: UUID | None = None
    quiz_id: UUID | None = None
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
        if with_existing_quiz:
            existing_quiz = Quiz(
                user_id=user.id,
                lecture_id=lecture.id,
                title="Existing quiz",
                status="ready",
                generation_version=1,
            )
            existing_quiz.questions = [
                Question(
                    position=0,
                    question_type="multiple_choice",
                    prompt="Existing question?",
                    options=["Existing answer", "Other"],
                    correct_answer={"option": "Existing answer"},
                    explanation="Existing explanation.",
                    source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
                )
            ]
            db.add(existing_quiz)
            db.flush()
            quiz_id = existing_quiz.id
        db.commit()
        db.refresh(user)
        return user, lecture.id, transcript_id, quiz_id


def _quiz_count(engine: Engine) -> tuple[int, int]:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(Quiz)) or 0,
            db.scalar(select(func.count()).select_from(Question)) or 0,
        )


def test_generate_quiz_persists_valid_quiz_and_private_answer_keys(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, transcript_id, _ = _create_owned_lecture(
        auth_engine,
        "quiz-success@example.edu",
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(2))
    generated_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    with Session(auth_engine) as db:
        quiz = generate_quiz(
            db,
            owner.id,
            lecture_id,
            auth_settings,
            title="Cell review",
            question_count=2,
            difficulty="medium",
            provider=provider,
            now=generated_at,
        )

    assert provider.calls == 1
    assert "Create exactly 2 questions." in provider.prompts[0]
    assert "Target difficulty: medium." in provider.prompts[0]
    assert "The cell is the basic unit of life." in provider.prompts[0]
    assert quiz.id is not None
    assert quiz.user_id == owner.id
    assert quiz.lecture_id == lecture_id
    assert quiz.title == "Cell review"
    assert quiz.status == "ready"
    assert quiz.generation_version == 1
    assert quiz.created_at == generated_at
    assert len(quiz.questions) == 2
    first, second = sorted(quiz.questions, key=lambda question: question.position)
    assert [question.position for question in quiz.questions] == [0, 1]
    assert first.question_type == "multiple_choice"
    assert first.prompt == "What is the basic unit of life?"
    assert first.options == ["Cell", "Organ", "Tissue", "Molecule"]
    assert first.correct_answer == {"option": "Cell"}
    assert first.explanation is not None
    assert first.source_refs == [{"start_seconds": 0.0, "end_seconds": 2.0}]
    assert second.correct_answer == {"option": "Cell membrane"}
    assert _quiz_count(auth_engine) == (1, 2)

    safe_response = QuizResponse.model_validate(quiz).model_dump(mode="json")
    assert safe_response["title"] == "Cell review"
    assert len(safe_response["questions"]) == 2
    assert "correct_answer" not in safe_response["questions"][0]
    assert transcript_id is not None


def test_invalid_json_is_rejected_without_partial_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-invalid-json@example.edu",
    )
    provider = RecordingQuizAIProvider(content="not json at all")

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda q: q.update(options=["Cell"]), id="too_few_options"),
        pytest.param(
            lambda q: q.update(options=["Cell", "Cell", "Tissue"]),
            id="duplicate_options",
        ),
        pytest.param(
            lambda q: q.update(correct_answer=["Cell", "Organ"]),
            id="multiple_correct_answers",
        ),
        pytest.param(
            lambda q: q.update(correct_answer="Not an option"),
            id="answer_not_in_options",
        ),
        pytest.param(lambda q: q.update(prompt="   "), id="blank_prompt"),
        pytest.param(lambda q: q.update(source_refs=[]), id="missing_source_refs"),
    ],
)
def test_invalid_question_structure_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
    mutate,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-invalid-structure-{uuid4()}@example.edu",
    )
    payload = _valid_payload(2)
    first_question = payload["questions"][0]
    assert isinstance(first_question, dict)
    mutate(first_question)
    provider = RecordingQuizAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


def test_duplicate_questions_are_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-duplicate-questions@example.edu",
    )
    payload = _valid_payload(2)
    duplicate = dict(payload["questions"][1])
    duplicate["prompt"] = " what is the basic unit of life "
    payload["questions"] = [payload["questions"][0], duplicate]
    provider = RecordingQuizAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


@pytest.mark.parametrize(
    ("ref_start", "ref_end"),
    [
        pytest.param(0.0, 2.5, id="spans_two_segments"),
        pytest.param(5.5, 6.5, id="past_last_segment"),
        pytest.param(6.1, 6.5, id="outside_transcript"),
        pytest.param(2.02, 2.08, id="inside_transcript_gap"),
    ],
)
def test_ungrounded_source_references_are_rejected(
    auth_engine: Engine,
    auth_settings: Settings,
    ref_start: float,
    ref_end: float,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-source-ref-{uuid4()}@example.edu",
    )
    with Session(auth_engine) as db:
        transcript = db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id)
        )
        assert transcript is not None
        transcript.segments = [
            {"start_seconds": 0.0, "end_seconds": 2.0, "text": "First."},
            {"start_seconds": 2.1, "end_seconds": 4.0, "text": "Second."},
        ]
        db.commit()
    payload = _valid_payload(1)
    payload["questions"][0]["source_refs"] = [
        {"start_seconds": ref_start, "end_seconds": ref_end}
    ]
    provider = RecordingQuizAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=1,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


def test_wrong_question_count_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-wrong-count@example.edu",
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(2))
    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=3,
                provider=provider,
            )
    assert _quiz_count(auth_engine) == (0, 0)


def test_unsupported_question_content_is_rejected_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-ungrounded-content@example.edu",
    )
    payload = _valid_payload(1)
    payload["questions"][0].update(
        {
            "prompt": "Which planet is the largest?",
            "options": ["Jupiter", "Mars", "Venus", "Mercury"],
            "correct_answer": "Jupiter",
            "explanation": "Jupiter is the largest planet.",
        }
    )
    provider = RecordingQuizAIProvider(payload=payload)

    with Session(auth_engine) as db:
        with pytest.raises(AIInvalidOutput):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=1,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


def test_validate_generated_quiz_rejects_no_valid_segments() -> None:
    generated = GeneratedQuiz.model_validate(_valid_payload(1))
    with pytest.raises(AIInvalidOutput):
        validate_generated_quiz(
            generated,
            [],
            expected_question_count=1,
        )


def test_failed_persistence_rolls_back_partial_quiz(
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-persistence-failure@example.edu",
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(2))

    with Session(auth_engine) as db:
        def fail_commit() -> None:
            raise SQLAlchemyError("simulated database failure")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(QuizPersistenceError):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=2,
                provider=provider,
            )

    assert provider.calls == 1
    assert _quiz_count(auth_engine) == (0, 0)


def test_provider_failure_is_propagated_without_persistence(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-provider-failure@example.edu",
    )
    provider = RecordingQuizAIProvider(
        errors=[AIProviderUnavailable("raw provider response secret=raw-secret")]
    )

    with Session(auth_engine) as db:
        with pytest.raises(AIProviderUnavailable):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=2,
                provider=provider,
            )

    assert _quiz_count(auth_engine) == (0, 0)


def test_external_processing_privacy_gate_is_respected(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-privacy-gate@example.edu",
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
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                settings,
                question_count=2,
            )

    assert "fake-secret-key" not in str(error.value)
    assert _quiz_count(auth_engine) == (0, 0)


def test_ownership_and_existing_quiz_data_are_preserved(
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, lecture_id, _, existing_quiz_id = _create_owned_lecture(
        auth_engine,
        "quiz-owner@example.edu",
        with_existing_quiz=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-other-user@example.edu",
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(QuizLectureNotFound):
            generate_quiz(
                db,
                other.id,
                lecture_id,
                auth_settings,
                question_count=1,
                provider=provider,
            )
    assert provider.calls == 0
    assert _quiz_count(auth_engine) == (1, 1)

    with Session(auth_engine) as db:
        new_quiz = generate_quiz(
            db,
            owner.id,
            lecture_id,
            auth_settings,
            question_count=1,
            provider=provider,
        )
        new_quiz_id = new_quiz.id

    assert provider.calls == 1
    assert new_quiz_id != existing_quiz_id
    assert _quiz_count(auth_engine) == (2, 2)
    with Session(auth_engine) as db:
        existing = db.get(Quiz, existing_quiz_id)
        created = db.get(Quiz, new_quiz_id)
        assert existing is not None
        assert existing.title == "Existing quiz"
        assert existing.generation_version == 1
        assert len(existing.questions) == 1
        assert existing.questions[0].prompt == "Existing question?"
        assert existing.questions[0].correct_answer == {"option": "Existing answer"}
        assert existing.questions[0].id is not None
        assert created is not None
        assert created.generation_version == 2
        assert created.user_id == owner.id


@pytest.mark.parametrize(
    ("status", "lecture_version", "transcript_version"),
    [
        pytest.param("ready", 2, 1, id="stale_transcript_version"),
        pytest.param("failed", 1, 1, id="lecture_not_ready"),
        pytest.param("generating_notes", 1, 1, id="active_processing"),
    ],
)
def test_quiz_generation_requires_ready_current_version_transcript(
    auth_engine: Engine,
    auth_settings: Settings,
    status: str,
    lecture_version: int,
    transcript_version: int,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-source-version-{uuid4()}@example.edu",
        status=status,
        processing_version=lecture_version,
        transcript_version=transcript_version,
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(QuizSourceNotReady):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                question_count=1,
                provider=provider,
            )

    assert provider.calls == 0
    assert _quiz_count(auth_engine) == (0, 0)


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"question_count": 0}, id="zero_questions"),
        pytest.param({"question_count": 21}, id="too_many_questions"),
        pytest.param({"question_count": True}, id="boolean_question_count"),
        pytest.param({"difficulty": "extreme"}, id="invalid_difficulty"),
        pytest.param({"title": "   "}, id="blank_title"),
        pytest.param({"title": "x" * 201}, id="title_too_long"),
        pytest.param(
            {"question_types": ["multiple_choice", "short_answer"]},
            id="unsupported_question_type",
        ),
    ],
)
def test_invalid_generation_request_is_rejected(
    auth_engine: Engine,
    auth_settings: Settings,
    kwargs: dict[str, object],
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-request-validation-{uuid4()}@example.edu",
    )
    provider = RecordingQuizAIProvider(payload=_valid_payload(1))

    with Session(auth_engine) as db:
        with pytest.raises(QuizRequestError):
            generate_quiz(
                db,
                owner.id,
                lecture_id,
                auth_settings,
                provider=provider,
                **kwargs,
            )

    assert provider.calls == 0
    assert _quiz_count(auth_engine) == (0, 0)
