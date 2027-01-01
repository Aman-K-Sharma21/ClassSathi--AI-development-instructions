import json
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import Lecture, Question, Quiz, Subject, Transcript, User
from app.services.ai_service import (
    AIExternalProcessingDisabled,
    AIInvalidOutput,
    AIProviderRejected,
    AIProviderUnavailable,
    AIRateLimited,
    AITimeout,
    AIResult,
)
from app.services.quiz_service import QuizPersistenceError


class StaticQuizAIProvider:
    provider_name = "test-quiz-ai"

    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        errors: list[Exception | None] | None = None,
    ) -> None:
        self.payload = payload
        self.errors = list(errors or [])
        self.calls = 0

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
        self.calls += 1
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        return AIResult(
            content=json.dumps(self.payload or {"questions": []}),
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
    ]
    return questions[:count]


def _valid_payload(count: int = 2) -> dict[str, object]:
    return {"questions": _valid_questions(count)}


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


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
        display_name="Quiz route test user",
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
                    "The cell membrane surrounds the cell."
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


def _install_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider: object,
) -> None:
    monkeypatch.setattr(
        "app.services.quiz_service.get_ai_provider",
        lambda _settings: provider,
    )


def _quiz_counts(engine: Engine) -> tuple[int, int]:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(Quiz)) or 0,
            db.scalar(select(func.count()).select_from(Question)) or 0,
        )


def _assert_no_correct_answer_keys(value: object) -> None:
    if isinstance(value, dict):
        assert "correct_answer" not in value
        for child in value.values():
            _assert_no_correct_answer_keys(child)
    elif isinstance(value, list):
        for child in value:
            _assert_no_correct_answer_keys(child)


def _assert_no_explanation_fields(value: object) -> None:
    if isinstance(value, dict):
        assert "explanation" not in value
        for child in value.values():
            _assert_no_explanation_fields(child)
    elif isinstance(value, list):
        for child in value:
            _assert_no_explanation_fields(child)


def test_generate_quiz_route_returns_student_safe_quiz(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-route-generate@example.edu",
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(2))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(owner, auth_settings),
        json={
            "title": "Cell review",
            "question_count": 2,
            "difficulty": "medium",
            "question_types": ["multiple_choice"],
        },
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert set(data) == {"id", "title", "questions"}
    assert data["title"] == "Cell review"
    assert len(data["questions"]) == 2
    assert set(data["questions"][0]) == {
        "id",
        "position",
        "question_type",
        "prompt",
        "options",
    }
    assert [question["position"] for question in data["questions"]] == [0, 1]
    assert data["questions"][0]["prompt"] == "What is the basic unit of life?"
    assert data["questions"][0]["options"] == [
        "Cell",
        "Organ",
        "Tissue",
        "Molecule",
    ]
    _assert_no_correct_answer_keys(response.json())
    _assert_no_explanation_fields(response.json())
    assert "correct_answer" not in response.text
    assert "explanation" not in response.text
    assert "The transcript identifies the cell as the basic unit of life." not in (
        response.text
    )
    assert provider.calls == 1

    with Session(auth_engine) as db:
        quiz = db.scalar(select(Quiz).where(Quiz.lecture_id == lecture_id))
        questions = list(
            db.scalars(
                select(Question)
                .join(Quiz, Question.quiz_id == Quiz.id)
                .where(Quiz.lecture_id == lecture_id)
                .order_by(Question.position)
            )
        )
        assert quiz is not None
        assert quiz.user_id == owner.id
        assert quiz.generation_version == 1
        assert quiz.status == "ready"
        assert [question.correct_answer for question in questions] == [
            {"option": "Cell"},
            {"option": "Cell membrane"},
        ]
        assert [question.explanation for question in questions] == [
            "The transcript identifies the cell as the basic unit of life.",
            "The transcript says the cell membrane surrounds the cell.",
        ]


def test_list_and_retrieve_quizzes_preserve_existing_data(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, existing_quiz_id = _create_owned_lecture(
        auth_engine,
        "quiz-route-list-get@example.edu",
        with_existing_quiz=True,
    )
    headers = _headers(owner, auth_settings)
    provider = StaticQuizAIProvider(payload=_valid_payload(2))
    _install_provider(monkeypatch, provider)

    generated = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=headers,
        json={"title": "New quiz", "question_count": 2},
    )
    assert generated.status_code == 201
    _assert_no_explanation_fields(generated.json())
    new_quiz_id = generated.json()["data"]["id"]
    assert new_quiz_id != str(existing_quiz_id)

    listing = auth_client.get(
        f"/api/v1/quizzes?lecture_id={lecture_id}",
        headers=headers,
    )
    assert listing.status_code == 200
    list_data = listing.json()["data"]
    assert list_data["pagination"] == {"limit": 20, "offset": 0, "total": 2}
    assert len(list_data["items"]) == 2
    items_by_id = {item["id"]: item for item in list_data["items"]}
    assert set(items_by_id) == {str(existing_quiz_id), new_quiz_id}
    assert set(items_by_id[new_quiz_id]) == {
        "id",
        "lecture_id",
        "title",
        "question_count",
        "created_at",
    }
    assert items_by_id[new_quiz_id]["lecture_id"] == str(lecture_id)
    assert items_by_id[new_quiz_id]["title"] == "New quiz"
    assert items_by_id[new_quiz_id]["question_count"] == 2
    assert items_by_id[str(existing_quiz_id)]["title"] == "Existing quiz"
    assert items_by_id[str(existing_quiz_id)]["question_count"] == 1
    _assert_no_correct_answer_keys(listing.json())
    _assert_no_explanation_fields(listing.json())

    existing = auth_client.get(
        f"/api/v1/quizzes/{existing_quiz_id}",
        headers=headers,
    )
    assert existing.status_code == 200
    existing_data = existing.json()["data"]
    assert existing_data["id"] == str(existing_quiz_id)
    assert existing_data["title"] == "Existing quiz"
    assert existing_data["questions"][0]["prompt"] == "Existing question?"
    _assert_no_correct_answer_keys(existing.json())
    _assert_no_explanation_fields(existing.json())
    assert "Existing explanation." not in existing.text

    created = auth_client.get(
        f"/api/v1/quizzes/{new_quiz_id}",
        headers=headers,
    )
    assert created.status_code == 200
    created_data = created.json()["data"]
    assert created_data["id"] == new_quiz_id
    assert created_data["title"] == "New quiz"
    assert [question["position"] for question in created_data["questions"]] == [0, 1]
    _assert_no_correct_answer_keys(created.json())
    _assert_no_explanation_fields(created.json())
    assert "explanation" not in created.text
    assert "The transcript identifies the cell as the basic unit of life." not in (
        created.text
    )

    paginated = auth_client.get(
        f"/api/v1/quizzes?lecture_id={lecture_id}&limit=1&offset=1",
        headers=headers,
    )
    assert paginated.status_code == 200
    assert paginated.json()["data"]["pagination"] == {
        "limit": 1,
        "offset": 1,
        "total": 2,
    }
    assert len(paginated.json()["data"]["items"]) == 1

    with Session(auth_engine) as db:
        old_quiz = db.get(Quiz, existing_quiz_id)
        assert old_quiz is not None
        assert old_quiz.generation_version == 1
        assert len(old_quiz.questions) == 1
        assert old_quiz.questions[0].correct_answer == {
            "option": "Existing answer"
        }


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/quizzes", None),
        ("GET", f"/api/v1/quizzes/{uuid4()}", None),
        ("POST", f"/api/v1/lectures/{uuid4()}/quizzes", {"title": "Cell review"}),
    ],
)
def test_quiz_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    response = auth_client.request(method, path, json=body)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_cross_user_lecture_and_quiz_access_returns_not_found(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, quiz_id = _create_owned_lecture(
        auth_engine,
        "quiz-route-owner@example.edu",
        with_existing_quiz=True,
    )
    other, _, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-route-other@example.edu",
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    other_generate = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(other, auth_settings),
        json={"title": "Other quiz", "question_count": 1},
    )
    other_filter = auth_client.get(
        f"/api/v1/quizzes?lecture_id={lecture_id}",
        headers=_headers(other, auth_settings),
    )
    other_quiz = auth_client.get(
        f"/api/v1/quizzes/{quiz_id}",
        headers=_headers(other, auth_settings),
    )
    other_list = auth_client.get(
        "/api/v1/quizzes",
        headers=_headers(other, auth_settings),
    )
    owner_list = auth_client.get(
        "/api/v1/quizzes",
        headers=_headers(owner, auth_settings),
    )

    assert other_generate.status_code == 404
    assert other_generate.json()["error"]["code"] == "not_found"
    assert other_filter.status_code == 404
    assert other_filter.json()["error"]["code"] == "not_found"
    assert other_quiz.status_code == 404
    assert other_quiz.json()["error"]["code"] == "not_found"
    assert other_list.status_code == 200
    assert other_list.json()["data"]["pagination"]["total"] == 0
    assert other_list.json()["data"]["items"] == []
    assert owner_list.status_code == 200
    assert owner_list.json()["data"]["pagination"]["total"] == 1
    assert provider.calls == 0
    assert _quiz_counts(auth_engine) == (1, 1)


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({}, id="missing_title"),
        pytest.param({"title": "   "}, id="blank_title"),
        pytest.param({"title": "x" * 201}, id="title_too_long"),
        pytest.param({"title": "Cell review", "question_count": 0}, id="zero_questions"),
        pytest.param({"title": "Cell review", "question_count": 21}, id="too_many_questions"),
        pytest.param(
            {"title": "Cell review", "question_count": True},
            id="boolean_question_count",
        ),
        pytest.param({"title": "Cell review", "difficulty": "extreme"}, id="invalid_difficulty"),
        pytest.param(
            {"title": "Cell review", "question_types": ["short_answer"]},
            id="unsupported_question_type",
        ),
        pytest.param(
            {"title": "Cell review", "unexpected": True},
            id="unknown_field",
        ),
    ],
)
def test_quiz_generate_rejects_invalid_request(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-route-validation-{uuid4()}@example.edu",
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(owner, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert provider.calls == 0
    assert _quiz_counts(auth_engine) == (0, 0)


@pytest.mark.parametrize(
    ("status", "lecture_version", "transcript_version", "with_transcript"),
    [
        pytest.param("failed", 1, 1, True, id="lecture_failed"),
        pytest.param("generating_notes", 1, 1, True, id="lecture_active"),
        pytest.param("ready", 2, 1, True, id="stale_transcript_version"),
        pytest.param("ready", 1, None, False, id="missing_transcript"),
    ],
)
def test_quiz_generate_returns_source_not_ready(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    lecture_version: int,
    transcript_version: int | None,
    with_transcript: bool,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-route-source-{uuid4()}@example.edu",
        status=status,
        processing_version=lecture_version,
        transcript_version=transcript_version,
        with_transcript=with_transcript,
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(owner, auth_settings),
        json={"title": "Cell review", "question_count": 1},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_not_ready"
    assert provider.calls == 0
    assert _quiz_counts(auth_engine) == (0, 0)


def test_quiz_generate_returns_not_found_for_missing_lecture(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, _, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-route-missing@example.edu",
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{uuid4()}/quizzes",
        headers=_headers(owner, auth_settings),
        json={"title": "Cell review", "question_count": 1},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert provider.calls == 0


@pytest.mark.parametrize(
    ("provider_error", "status_code", "error_code", "retry_after"),
    [
        pytest.param(
            AIInvalidOutput("raw provider response secret=raw-secret"),
            502,
            "provider_invalid_response",
            None,
            id="invalid_output",
        ),
        pytest.param(
            AIProviderUnavailable("raw provider response secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="unavailable",
        ),
        pytest.param(
            AIExternalProcessingDisabled("secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="privacy_disabled",
        ),
        pytest.param(
            AIRateLimited("secret=raw-secret", retry_after_seconds=7),
            429,
            "rate_limited",
            "7",
            id="rate_limited",
        ),
        pytest.param(
            AITimeout("secret=raw-secret"),
            504,
            "provider_timeout",
            None,
            id="timeout",
        ),
        pytest.param(
            AIProviderRejected("secret=raw-secret"),
            503,
            "provider_unavailable",
            None,
            id="provider_rejected",
        ),
    ],
)
def test_quiz_generate_maps_provider_errors_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    provider_error: Exception,
    status_code: int,
    error_code: str,
    retry_after: str | None,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        f"quiz-route-provider-error-{uuid4()}@example.edu",
    )
    provider = StaticQuizAIProvider(errors=[provider_error])
    _install_provider(monkeypatch, provider)

    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(owner, auth_settings),
        json={"title": "Cell review", "question_count": 1},
    )

    assert response.status_code == status_code
    error = response.json()["error"]
    assert error["code"] == error_code
    assert set(error) == {"code", "message", "details", "request_id"}
    if retry_after is not None:
        assert response.headers["retry-after"] == retry_after
    else:
        assert "retry-after" not in response.headers
    for forbidden in (
        "raw-secret",
        "raw provider response",
        "fake-secret-key",
        "A test transcript about cells.",
        "traceback",
    ):
        assert forbidden not in response.text
    assert provider.calls == 1
    assert _quiz_counts(auth_engine) == (0, 0)


def test_quiz_generate_maps_persistence_errors_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, lecture_id, _, _ = _create_owned_lecture(
        auth_engine,
        "quiz-route-persistence-error@example.edu",
    )
    provider = StaticQuizAIProvider(payload=_valid_payload(1))
    _install_provider(monkeypatch, provider)

    def fail_persist(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise QuizPersistenceError

    monkeypatch.setattr(
        "app.services.quiz_service.persist_generated_quiz",
        fail_persist,
    )
    response = auth_client.post(
        f"/api/v1/lectures/{lecture_id}/quizzes",
        headers=_headers(owner, auth_settings),
        json={"title": "Cell review", "question_count": 1},
    )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == "The quiz operation failed."
    for forbidden in ("raw-secret", "fake-secret-key", "traceback"):
        assert forbidden not in response.text
    assert _quiz_counts(auth_engine) == (0, 0)
