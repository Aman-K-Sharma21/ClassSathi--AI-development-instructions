from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import create_access_token
from app.models import (
    Lecture,
    Question,
    Quiz,
    QuizAnswer,
    QuizAttempt,
    Subject,
    User,
)
from app.schemas.quiz import QuizAttemptSubmitRequest
from app.services.quiz_service import (
    QuizPersistenceError,
    start_quiz_attempt,
    submit_quiz_attempt,
)


def _headers(user: User, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, settings)}",
    }


def _create_owned_quiz(
    engine: Engine,
    email: str,
    *,
    quiz_status: str = "ready",
    question_count: int = 2,
) -> tuple[User, UUID, list[UUID]]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Quiz attempt test user",
    )
    question_data = [
        (
            "What is the basic unit of life?",
            ["Cell", "Organ", "Tissue"],
            "Cell",
            "The cell is the basic unit of life.",
        ),
        (
            "What surrounds the cell?",
            ["Cell membrane", "Ribosome", "Nucleus"],
            "Cell membrane",
            "The cell membrane surrounds the cell.",
        ),
    ][:question_count]
    with Session(engine) as db:
        db.add(user)
        db.flush()
        subject = Subject(user_id=user.id, name=f"Subject {uuid4()}")
        db.add(subject)
        db.flush()
        lecture = Lecture(
            subject_id=subject.id,
            title="Cell structure",
            processing_status="ready",
            processing_stage="notes_complete",
            processing_attempt=1,
            processing_version=1,
        )
        db.add(lecture)
        db.flush()
        quiz = Quiz(
            user_id=user.id,
            lecture_id=lecture.id,
            title="Cell review",
            status=quiz_status,
            generation_version=1,
        )
        db.add(quiz)
        db.flush()
        question_ids: list[UUID] = []
        for position, (prompt, options, correct, explanation) in enumerate(
            question_data
        ):
            question = Question(
                quiz_id=quiz.id,
                position=position,
                question_type="multiple_choice",
                prompt=prompt,
                options=options,
                correct_answer={"option": correct},
                explanation=explanation,
                source_refs=[{"start_seconds": 0.0, "end_seconds": 2.0}],
            )
            db.add(question)
            db.flush()
            question_ids.append(question.id)
        db.commit()
        db.refresh(user)
        return user, quiz.id, question_ids


def _answer_payload(
    question_ids: list[UUID],
    *,
    first_answer: str = "Cell",
    second_answer: str = "Cell membrane",
) -> dict[str, object]:
    answers = [
        {"question_id": str(question_ids[0]), "answer": first_answer},
    ]
    if len(question_ids) > 1:
        answers.append(
            {"question_id": str(question_ids[1]), "answer": second_answer}
        )
    return {"answers": answers}


def _start_attempt(
    client: TestClient,
    user: User,
    settings: Settings,
    quiz_id: UUID,
) -> dict[str, object]:
    response = client.post(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(user, settings),
        json={},
    )
    assert response.status_code == 201
    return response.json()["data"]


def _attempt_counts(engine: Engine) -> tuple[int, int]:
    with Session(engine) as db:
        return (
            db.scalar(select(func.count()).select_from(QuizAttempt)) or 0,
            db.scalar(select(func.count()).select_from(QuizAnswer)) or 0,
        )


def test_start_attempt_creates_in_progress_attempt(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-start@example.edu",
    )

    response = auth_client.post(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(owner, auth_settings),
        json={},
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert set(data) == {
        "id",
        "quiz_id",
        "status",
        "started_at",
        "question_count",
    }
    assert data["quiz_id"] == str(quiz_id)
    assert data["status"] == "in_progress"
    assert data["question_count"] == 2
    assert "correct_answer" not in response.text
    assert "score" not in data

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, UUID(data["id"]))
        assert attempt is not None
        assert attempt.user_id == owner.id
        assert attempt.quiz_id == quiz_id
        assert attempt.status == "in_progress"
        assert attempt.submitted_at is None
        assert attempt.score is None
        assert attempt.correct_count is None
        assert attempt.question_count == 2
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt.id)
        ) == 0
    assert len(question_ids) == 2


def test_multiple_independent_attempts_are_listed_for_owner(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, _ = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-multiple@example.edu",
    )
    headers = _headers(owner, auth_settings)

    first = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    second = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    assert first["id"] != second["id"]

    listing = auth_client.get(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=headers,
    )
    assert listing.status_code == 200
    list_data = listing.json()["data"]
    assert list_data["pagination"] == {"limit": 20, "offset": 0, "total": 2}
    assert len(list_data["items"]) == 2
    assert {item["id"] for item in list_data["items"]} == {
        first["id"],
        second["id"],
    }
    for item in list_data["items"]:
        assert set(item) == {
            "id",
            "quiz_id",
            "status",
            "score",
            "correct_count",
            "question_count",
            "started_at",
            "submitted_at",
        }
        assert item["status"] == "in_progress"
        assert item["score"] is None
        assert item["correct_count"] is None
        assert item["question_count"] == 2
        assert item["submitted_at"] is None
    assert "correct_answer" not in listing.text

    paginated = auth_client.get(
        f"/api/v1/quizzes/{quiz_id}/attempts?limit=1&offset=1",
        headers=headers,
    )
    assert paginated.status_code == 200
    assert paginated.json()["data"]["pagination"] == {
        "limit": 1,
        "offset": 1,
        "total": 2,
    }
    assert len(paginated.json()["data"]["items"]) == 1
    assert _attempt_counts(auth_engine) == (2, 0)


def test_submit_attempt_grades_and_is_idempotent_and_conflict_safe(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-submit@example.edu",
    )
    headers = _headers(owner, auth_settings)
    attempt_data = _start_attempt(
        auth_client,
        owner,
        auth_settings,
        quiz_id,
    )
    attempt_id = UUID(str(attempt_data["id"]))
    payload = _answer_payload(question_ids)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == str(attempt_id)
    assert data["quiz_id"] == str(quiz_id)
    assert data["status"] == "submitted"
    assert data["score"] == 2.0
    assert data["correct_count"] == 2
    assert data["question_count"] == 2
    assert data["submitted_at"] is not None
    assert len(data["answers"]) == 2
    assert [answer["question_id"] for answer in data["answers"]] == [
        str(question_ids[0]),
        str(question_ids[1]),
    ]
    assert [answer["answer"] for answer in data["answers"]] == [
        "Cell",
        "Cell membrane",
    ]
    for answer in data["answers"]:
        assert set(answer) == {
            "question_id",
            "answer",
            "is_correct",
            "points_awarded",
            "explanation",
        }
        assert answer["is_correct"] is True
        assert answer["points_awarded"] == 1.0
        assert answer["explanation"] in {
            "The cell is the basic unit of life.",
            "The cell membrane surrounds the cell.",
        }
    assert "correct_answer" not in response.text
    assert '"option"' not in response.text

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        answers = list(
            db.scalars(
                select(QuizAnswer)
                .where(QuizAnswer.attempt_id == attempt_id)
                .order_by(QuizAnswer.question_id)
            )
        )
        assert attempt is not None
        assert attempt.status == "submitted"
        assert attempt.submitted_at is not None
        assert attempt.score == Decimal("2.00")
        assert attempt.correct_count == 2
        assert len(answers) == 2
        for answer in answers:
            assert answer.is_correct is True
            assert answer.points_awarded == Decimal("1.00")
            assert isinstance(answer.answer, dict)
            assert "option" in answer.answer

    reversed_payload = {
        "answers": list(reversed(payload["answers"])),
    }
    repeated = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=reversed_payload,
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["status"] == "submitted"
    assert repeated.json()["data"]["submitted_at"] == data["submitted_at"]
    assert _attempt_counts(auth_engine) == (1, 2)

    conflicting_payload = _answer_payload(
        question_ids,
        first_answer="Organ",
    )
    conflict = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=conflicting_payload,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "attempt_already_submitted"
    with Session(auth_engine) as db:
        answers = list(
            db.scalars(
                select(QuizAnswer).where(QuizAnswer.attempt_id == attempt_id)
            )
        )
        assert len(answers) == 2
        assert {
            answer.question_id: answer.answer for answer in answers
        }[question_ids[0]] == {"option": "Cell"}


@pytest.mark.parametrize(
    "case",
    [
        "question_from_another_quiz",
        "fabricated_question_id",
        "invalid_option",
        "missing_question",
        "duplicate_question_id",
        "client_score",
        "client_correctness",
        "client_answer_key",
    ],
)
def test_invalid_submission_rolls_back_without_answers(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    case: str,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        f"quiz-attempt-invalid-{uuid4()}@example.edu",
    )
    other_owner, _, other_question_ids = _create_owned_quiz(
        auth_engine,
        f"quiz-attempt-other-quiz-{uuid4()}@example.edu",
    )
    attempt_data = _start_attempt(
        auth_client,
        owner,
        auth_settings,
        quiz_id,
    )
    attempt_id = UUID(str(attempt_data["id"]))
    payload = _answer_payload(question_ids)
    answers = payload["answers"]
    assert isinstance(answers, list)

    if case == "question_from_another_quiz":
        answers[1] = {
            "question_id": str(other_question_ids[0]),
            "answer": "Cell",
        }
    elif case == "fabricated_question_id":
        answers[1] = {
            "question_id": str(uuid4()),
            "answer": "Cell",
        }
    elif case == "invalid_option":
        answers[0]["answer"] = "Not an option"
    elif case == "missing_question":
        payload["answers"] = answers[:1]
    elif case == "duplicate_question_id":
        answers[1] = {
            "question_id": str(question_ids[0]),
            "answer": "Cell",
        }
    elif case == "client_score":
        payload["score"] = 100
    elif case == "client_correctness":
        answers[0]["is_correct"] = True
    elif case == "client_answer_key":
        answers[0]["correct_answer"] = "Cell"

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=payload,
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "in_progress"
        assert attempt.submitted_at is None
        assert attempt.score is None
        assert attempt.correct_count is None
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0
    assert other_owner.id != owner.id


def test_submit_rejects_unowned_or_missing_attempt(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-owner-submit@example.edu",
    )
    other, _, _ = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-other-submit@example.edu",
    )
    attempt_data = _start_attempt(
        auth_client,
        owner,
        auth_settings,
        quiz_id,
    )
    attempt_id = UUID(str(attempt_data["id"]))
    payload = _answer_payload(question_ids)

    other_submit = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(other, auth_settings),
        json=payload,
    )
    other_get = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=_headers(other, auth_settings),
    )
    other_list = auth_client.get(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(other, auth_settings),
    )
    other_start = auth_client.post(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(other, auth_settings),
        json={},
    )
    missing_submit = auth_client.post(
        f"/api/v1/quiz-attempts/{uuid4()}/submit",
        headers=_headers(owner, auth_settings),
        json=payload,
    )
    missing_get = auth_client.get(
        f"/api/v1/quiz-attempts/{uuid4()}",
        headers=_headers(owner, auth_settings),
    )

    assert other_submit.status_code == 404
    assert other_submit.json()["error"]["code"] == "not_found"
    assert other_get.status_code == 404
    assert other_get.json()["error"]["code"] == "not_found"
    assert other_list.status_code == 404
    assert other_list.json()["error"]["code"] == "not_found"
    assert other_start.status_code == 404
    assert other_start.json()["error"]["code"] == "not_found"
    assert missing_submit.status_code == 404
    assert missing_get.status_code == 404
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "in_progress"
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0


def test_submit_rejects_expired_closed_attempt(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-expired@example.edu",
    )
    attempt_data = _start_attempt(
        auth_client,
        owner,
        auth_settings,
        quiz_id,
    )
    attempt_id = UUID(str(attempt_data["id"]))
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        attempt.status = "expired"
        db.commit()

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(question_ids),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "attempt_already_submitted"
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "expired"
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0


def test_retrieve_attempt_owner_only_and_without_answer_key_leak(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-retrieve-owner@example.edu",
    )
    other, _, _ = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-retrieve-other@example.edu",
    )
    headers = _headers(owner, auth_settings)
    attempt_data = _start_attempt(
        auth_client,
        owner,
        auth_settings,
        quiz_id,
    )
    attempt_id = UUID(str(attempt_data["id"]))

    active = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=headers,
    )
    assert active.status_code == 200
    active_data = active.json()["data"]
    assert active_data["status"] == "in_progress"
    assert active_data["score"] is None
    assert active_data["correct_count"] is None
    assert active_data["answers"] == []
    assert "correct_answer" not in active.text
    assert "explanation" not in active.text
    assert "The cell is the basic unit of life." not in active.text
    assert "The cell membrane surrounds the cell." not in active.text

    denied = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=_headers(other, auth_settings),
    )
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"

    submitted = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=_answer_payload(question_ids),
    )
    assert submitted.status_code == 200
    retrieved = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=headers,
    )
    assert retrieved.status_code == 200
    retrieved_data = retrieved.json()["data"]
    assert retrieved_data["id"] == str(attempt_id)
    assert retrieved_data["status"] == "submitted"
    assert retrieved_data["score"] == 2.0
    assert retrieved_data["correct_count"] == 2
    assert retrieved_data["submitted_at"] is not None
    assert [answer["question_id"] for answer in retrieved_data["answers"]] == [
        str(question_ids[0]),
        str(question_ids[1]),
    ]
    for answer in retrieved_data["answers"]:
        assert answer["is_correct"] is True
        assert answer["points_awarded"] == 1.0
        assert answer["explanation"] is not None
    assert "correct_answer" not in retrieved.text
    assert '"option"' not in retrieved.text


def test_start_attempt_rejects_unavailable_quiz(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, _ = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-unavailable@example.edu",
        quiz_status="draft",
    )
    empty_owner, empty_quiz_id, _ = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-empty@example.edu",
        question_count=0,
    )

    unavailable = auth_client.post(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(owner, auth_settings),
        json={},
    )
    empty = auth_client.post(
        f"/api/v1/quizzes/{empty_quiz_id}/attempts",
        headers=_headers(empty_owner, auth_settings),
        json={},
    )
    missing = auth_client.post(
        f"/api/v1/quizzes/{uuid4()}/attempts",
        headers=_headers(owner, auth_settings),
        json={},
    )

    assert unavailable.status_code == 409
    assert unavailable.json()["error"]["code"] == "quiz_unavailable"
    assert empty.status_code == 409
    assert empty.json()["error"]["code"] == "quiz_unavailable"
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert _attempt_counts(auth_engine) == (0, 0)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", f"/api/v1/quizzes/{uuid4()}/attempts", None),
        ("POST", f"/api/v1/quizzes/{uuid4()}/attempts", {}),
        ("GET", f"/api/v1/quiz-attempts/{uuid4()}", None),
        (
            "POST",
            f"/api/v1/quiz-attempts/{uuid4()}/submit",
            {
                "answers": [
                    {"question_id": str(uuid4()), "answer": "Cell"}
                ]
            },
        ),
    ],
)
def test_quiz_attempt_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    response = auth_client.request(method, path, json=body)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_submission_persistence_failure_rolls_back(
    auth_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-attempt-persistence-failure@example.edu",
    )
    submission = QuizAttemptSubmitRequest.model_validate(
        _answer_payload(question_ids)
    )
    with Session(auth_engine) as db:
        attempt = start_quiz_attempt(db, owner.id, quiz_id)
        attempt_id = attempt.id

        def fail_commit() -> None:
            raise SQLAlchemyError("simulated database failure")

        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(QuizPersistenceError):
            submit_quiz_attempt(db, owner.id, attempt_id, submission)

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "in_progress"
        assert attempt.submitted_at is None
        assert attempt.score is None
        assert attempt.correct_count is None
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0
