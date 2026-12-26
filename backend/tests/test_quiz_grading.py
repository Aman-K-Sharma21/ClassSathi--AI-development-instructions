from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine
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
from app.routes.quizzes import _student_attempt_response
from app.schemas.quiz import QuizAttemptSubmitRequest
from app.services import quiz_service
from app.services.quiz_grading_service import QuizGradingError
from app.services.quiz_service import (
    get_quiz_attempt,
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
) -> tuple[User, UUID, list[UUID]]:
    user = User(
        email=email,
        password_hash="unused-test-password-hash",
        display_name="Quiz grading test user",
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
            status="ready",
            generation_version=1,
        )
        db.add(quiz)
        db.flush()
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
        ]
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
    return {
        "answers": [
            {"question_id": str(question_ids[0]), "answer": first_answer},
            {"question_id": str(question_ids[1]), "answer": second_answer},
        ]
    }


def _start_attempt(
    client: TestClient,
    user: User,
    settings: Settings,
    quiz_id: UUID,
) -> UUID:
    response = client.post(
        f"/api/v1/quizzes/{quiz_id}/attempts",
        headers=_headers(user, settings),
        json={},
    )
    assert response.status_code == 201
    return UUID(response.json()["data"]["id"])


def _seed_legacy_ungraded_attempt(
    engine: Engine,
    owner: User,
    quiz_id: UUID,
    question_ids: list[UUID],
    *,
    submitted_at: datetime,
    first_answer: str = "Cell",
    second_answer: str | None = "Cell membrane",
) -> UUID:
    with Session(engine) as db:
        attempt = QuizAttempt(
            quiz_id=quiz_id,
            user_id=owner.id,
            status="submitted",
            started_at=submitted_at - timedelta(minutes=5),
            submitted_at=submitted_at,
            score=None,
            correct_count=None,
            question_count=2,
        )
        answers = [
            QuizAnswer(
                question_id=question_ids[0],
                answer={"option": first_answer},
                is_correct=None,
                points_awarded=None,
                answered_at=submitted_at,
            )
        ]
        if second_answer is not None:
            answers.append(
                QuizAnswer(
                    question_id=question_ids[1],
                    answer={"option": second_answer},
                    is_correct=None,
                    points_awarded=None,
                    answered_at=submitted_at,
                )
            )
        attempt.answers = answers
        db.add(attempt)
        db.commit()
        return attempt.id


def _answer_rows(engine: Engine, attempt_id: UUID) -> list[QuizAnswer]:
    with Session(engine) as db:
        return list(
            db.scalars(
                select(QuizAnswer)
                .where(QuizAnswer.attempt_id == attempt_id)
                .order_by(QuizAnswer.question_id)
            )
        )


def _attempt_snapshot(engine: Engine, attempt_id: UUID) -> tuple[object, ...]:
    with Session(engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        answers = list(
            db.scalars(
                select(QuizAnswer)
                .where(QuizAnswer.attempt_id == attempt_id)
                .order_by(QuizAnswer.id)
            )
        )
        return (
            attempt.status,
            attempt.started_at,
            attempt.submitted_at,
            attempt.score,
            attempt.correct_count,
            attempt.question_count,
            tuple(
                (
                    answer.id,
                    answer.question_id,
                    dict(answer.answer)
                    if isinstance(answer.answer, dict)
                    else answer.answer,
                    answer.is_correct,
                    answer.points_awarded,
                    answer.answered_at,
                )
                for answer in answers
            ),
        )


@contextmanager
def _capture_session_writes() -> Iterator[list[str]]:
    writes: list[str] = []

    def before_commit(_session: Session) -> None:
        writes.append("commit")

    def before_flush(
        _session: Session,
        _flush_context: object,
        _instances: object,
    ) -> None:
        writes.append("flush")

    event.listen(Session, "before_commit", before_commit)
    event.listen(Session, "before_flush", before_flush)
    try:
        yield writes
    finally:
        event.remove(Session, "before_commit", before_commit)
        event.remove(Session, "before_flush", before_flush)


def test_grading_all_answers_correct(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-all-correct@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(question_ids),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "submitted"
    assert data["score"] == 2.0
    assert data["correct_count"] == 2
    assert data["question_count"] == 2
    assert data["submitted_at"] is not None
    assert [answer["is_correct"] for answer in data["answers"]] == [True, True]
    assert [answer["points_awarded"] for answer in data["answers"]] == [1.0, 1.0]
    assert [answer["explanation"] for answer in data["answers"]] == [
        "The cell is the basic unit of life.",
        "The cell membrane surrounds the cell.",
    ]
    assert "correct_answer" not in response.text
    assert '"option"' not in response.text

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        answers = list(
            db.scalars(
                select(QuizAnswer).where(QuizAnswer.attempt_id == attempt_id)
            )
        )
        assert attempt is not None
        assert attempt.score == Decimal("2.00")
        assert attempt.correct_count == 2
        assert len(answers) == 2
        assert all(answer.is_correct is True for answer in answers)
        assert all(
            answer.points_awarded == Decimal("1.00") for answer in answers
        )


def test_grading_all_answers_incorrect(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-all-incorrect@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(
            question_ids,
            first_answer="Organ",
            second_answer="Ribosome",
        ),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["score"] == 0.0
    assert data["correct_count"] == 0
    assert data["question_count"] == 2
    assert [answer["is_correct"] for answer in data["answers"]] == [False, False]
    assert [answer["points_awarded"] for answer in data["answers"]] == [0.0, 0.0]
    assert all(answer["explanation"] is not None for answer in data["answers"])
    assert "correct_answer" not in response.text

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        answers = list(
            db.scalars(
                select(QuizAnswer).where(QuizAnswer.attempt_id == attempt_id)
            )
        )
        assert attempt is not None
        assert attempt.score == Decimal("0.00")
        assert attempt.correct_count == 0
        assert all(answer.is_correct is False for answer in answers)
        assert all(
            answer.points_awarded == Decimal("0.00") for answer in answers
        )


def test_grading_mixed_answers_uses_points_not_percentage(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-mixed@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(
            question_ids,
            first_answer="Cell",
            second_answer="Ribosome",
        ),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["score"] == 1.0
    assert data["correct_count"] == 1
    assert data["question_count"] == 2
    answers = data["answers"]
    assert [answer["is_correct"] for answer in answers] == [True, False]
    assert [answer["points_awarded"] for answer in answers] == [1.0, 0.0]
    assert data["score"] != 50.0
    assert "correct_answer" not in response.text

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.score == Decimal("1.00")
        assert attempt.correct_count == 1


def test_grading_reads_private_database_answer_keys_not_client_values(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-db-key@example.edu",
    )
    with Session(auth_engine) as db:
        question = db.get(Question, question_ids[0])
        assert question is not None
        question.correct_answer = {"option": "Organ"}
        db.commit()
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(
            question_ids,
            first_answer="Cell",
            second_answer="Cell membrane",
        ),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["score"] == 1.0
    assert data["correct_count"] == 1
    assert [answer["is_correct"] for answer in data["answers"]] == [False, True]
    assert [answer["points_awarded"] for answer in data["answers"]] == [0.0, 1.0]


def test_client_scoring_fields_are_rejected_without_grading(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-client-manipulation@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    payload = _answer_payload(question_ids)
    payload.update(
        {
            "score": 2.0,
            "correct_count": 2,
            "is_correct": True,
            "points_awarded": 1.0,
        }
    )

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
        assert attempt.score is None
        assert attempt.correct_count is None
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0


def test_explanations_only_after_grading_and_answer_key_never_exposed(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-feedback@example.edu",
    )
    headers = _headers(owner, auth_settings)
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    before = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=headers,
    )
    assert before.status_code == 200
    before_data = before.json()["data"]
    assert before_data["answers"] == []
    assert before_data["score"] is None
    assert before_data["correct_count"] is None
    assert "correct_answer" not in before.text
    assert "The cell is the basic unit of life." not in before.text

    submitted = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=_answer_payload(question_ids),
    )
    assert submitted.status_code == 200
    submitted_data = submitted.json()["data"]
    assert submitted_data["score"] == 2.0
    assert submitted_data["correct_count"] == 2
    assert submitted_data["answers"][0]["explanation"] == (
        "The cell is the basic unit of life."
    )
    assert submitted_data["answers"][1]["explanation"] == (
        "The cell membrane surrounds the cell."
    )
    assert "correct_answer" not in submitted.text
    assert '"option"' not in submitted.text

    after = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=headers,
    )
    assert after.status_code == 200
    assert after.json()["data"]["score"] == 2.0
    assert after.json()["data"]["correct_count"] == 2
    assert "correct_answer" not in after.text
    assert '"option"' not in after.text


def test_identical_resubmission_is_idempotent_and_graded_result_not_overwritten(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-idempotent@example.edu",
    )
    headers = _headers(owner, auth_settings)
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    payload = _answer_payload(question_ids)

    first = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=payload,
    )
    assert first.status_code == 200
    first_data = first.json()["data"]
    assert first_data["score"] == 2.0
    assert first_data["correct_count"] == 2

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
        attempt.score = Decimal("1.50")
        attempt.correct_count = 1
        lowest = next(
            answer
            for answer in answers
            if answer.question_id == question_ids[0]
        )
        lowest.is_correct = False
        lowest.points_awarded = Decimal("0.00")
        db.commit()
        submitted_at = attempt.submitted_at

    repeated = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=payload,
    )

    assert repeated.status_code == 200
    repeated_data = repeated.json()["data"]
    assert repeated_data["submitted_at"] == first_data["submitted_at"]
    assert repeated_data["score"] == 1.5
    assert repeated_data["correct_count"] == 1
    assert repeated_data["answers"][0]["is_correct"] is False
    assert repeated_data["answers"][0]["points_awarded"] == 0.0
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.submitted_at == submitted_at
        assert attempt.score == Decimal("1.50")
        assert attempt.correct_count == 1
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 2

    conflict = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=_answer_payload(question_ids, first_answer="Organ"),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "attempt_already_submitted"


def test_legacy_ungraded_submission_recovers_grading_on_identical_resubmit(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-legacy-resubmit@example.edu",
    )
    submitted_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    attempt_id = _seed_legacy_ungraded_attempt(
        auth_engine,
        owner,
        quiz_id,
        question_ids,
        submitted_at=submitted_at,
    )

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(question_ids),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "submitted"
    assert data["score"] == 2.0
    assert data["correct_count"] == 2
    assert data["submitted_at"] == submitted_at.isoformat().replace(
        "+00:00",
        "Z",
    )
    assert [answer["is_correct"] for answer in data["answers"]] == [True, True]
    assert [answer["points_awarded"] for answer in data["answers"]] == [1.0, 1.0]
    assert all(answer["explanation"] is not None for answer in data["answers"])
    assert "correct_answer" not in response.text

    rows = _answer_rows(auth_engine, attempt_id)
    assert len(rows) == 2
    assert all(row.is_correct is True for row in rows)
    assert all(row.points_awarded == Decimal("1.00") for row in rows)
    assert all(row.answered_at == submitted_at for row in rows)
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.submitted_at == submitted_at
        assert attempt.score == Decimal("2.00")
        assert attempt.correct_count == 2


def test_submitted_ungraded_attempt_response_hides_explanations(
    auth_engine: Engine,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-ungraded-response@example.edu",
    )
    submitted_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    attempt_id = _seed_legacy_ungraded_attempt(
        auth_engine,
        owner,
        quiz_id,
        question_ids,
        submitted_at=submitted_at,
    )

    with Session(auth_engine) as db:
        attempt = get_quiz_attempt(db, owner.id, attempt_id)
        response = _student_attempt_response(attempt)

    assert response.status == "submitted"
    assert response.score is None
    assert response.correct_count is None
    assert len(response.answers) == 2
    for answer in response.answers:
        assert answer.is_correct is None
        assert answer.points_awarded is None
        assert answer.explanation is None
    serialized = response.model_dump_json()
    assert "The cell is the basic unit of life." not in serialized
    assert "The cell membrane surrounds the cell." not in serialized
    assert "correct_answer" not in serialized

    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.score is None
        assert attempt.correct_count is None


def test_get_active_attempt_is_strictly_read_only(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, quiz_id, _ = _create_owned_quiz(
        auth_engine,
        "quiz-grading-active-get@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    headers = _headers(owner, auth_settings)
    before = _attempt_snapshot(auth_engine, attempt_id)

    def fail_grading(**_kwargs: object) -> None:
        raise AssertionError("GET must not run grading")

    monkeypatch.setattr(quiz_service, "grade_attempt_answers", fail_grading)
    with _capture_session_writes() as writes:
        detail = auth_client.get(
            f"/api/v1/quiz-attempts/{attempt_id}",
            headers=headers,
        )
        listing = auth_client.get(
            f"/api/v1/quizzes/{quiz_id}/attempts",
            headers=headers,
        )

    assert detail.status_code == 200
    assert listing.status_code == 200
    assert writes == []
    assert _attempt_snapshot(auth_engine, attempt_id) == before
    detail_data = detail.json()["data"]
    assert detail_data["status"] == "in_progress"
    assert detail_data["score"] is None
    assert detail_data["correct_count"] is None
    assert detail_data["answers"] == []
    assert listing.json()["data"]["items"][0]["score"] is None
    assert listing.json()["data"]["items"][0]["correct_count"] is None
    assert "correct_answer" not in detail.text
    assert "explanation" not in detail.text
    assert "The cell is the basic unit of life." not in detail.text


def test_get_graded_attempt_is_strictly_read_only(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-graded-get@example.edu",
    )
    headers = _headers(owner, auth_settings)
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)
    submitted = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers,
        json=_answer_payload(question_ids),
    )
    assert submitted.status_code == 200
    before = _attempt_snapshot(auth_engine, attempt_id)

    def fail_grading(**_kwargs: object) -> None:
        raise AssertionError("GET must not regrade an attempt")

    monkeypatch.setattr(quiz_service, "grade_attempt_answers", fail_grading)
    with _capture_session_writes() as writes:
        detail = auth_client.get(
            f"/api/v1/quiz-attempts/{attempt_id}",
            headers=headers,
        )
        listing = auth_client.get(
            f"/api/v1/quizzes/{quiz_id}/attempts",
            headers=headers,
        )

    assert detail.status_code == 200
    assert listing.status_code == 200
    assert writes == []
    assert _attempt_snapshot(auth_engine, attempt_id) == before
    detail_data = detail.json()["data"]
    assert detail_data["score"] == 2.0
    assert detail_data["correct_count"] == 2
    assert [answer["explanation"] for answer in detail_data["answers"]] == [
        "The cell is the basic unit of life.",
        "The cell membrane surrounds the cell.",
    ]
    assert listing.json()["data"]["items"][0]["score"] == 2.0
    assert "correct_answer" not in detail.text
    assert '"option"' not in detail.text


def test_get_legacy_ungraded_attempt_is_strictly_read_only(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-legacy-get@example.edu",
    )
    submitted_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    attempt_id = _seed_legacy_ungraded_attempt(
        auth_engine,
        owner,
        quiz_id,
        question_ids,
        submitted_at=submitted_at,
    )
    headers = _headers(owner, auth_settings)
    before = _attempt_snapshot(auth_engine, attempt_id)

    def fail_grading(**_kwargs: object) -> None:
        raise AssertionError("GET must not recover legacy attempts")

    monkeypatch.setattr(quiz_service, "grade_attempt_answers", fail_grading)
    with _capture_session_writes() as writes:
        detail = auth_client.get(
            f"/api/v1/quiz-attempts/{attempt_id}",
            headers=headers,
        )
        listing = auth_client.get(
            f"/api/v1/quizzes/{quiz_id}/attempts",
            headers=headers,
        )

    assert detail.status_code == 200
    assert listing.status_code == 200
    assert writes == []
    assert _attempt_snapshot(auth_engine, attempt_id) == before
    detail_data = detail.json()["data"]
    assert detail_data["status"] == "submitted"
    assert detail_data["score"] is None
    assert detail_data["correct_count"] is None
    assert len(detail_data["answers"]) == 2
    for answer in detail_data["answers"]:
        assert answer["is_correct"] is None
        assert answer["points_awarded"] is None
        assert answer["explanation"] is None
    listing_item = listing.json()["data"]["items"][0]
    assert listing_item["status"] == "submitted"
    assert listing_item["score"] is None
    assert listing_item["correct_count"] is None
    assert "correct_answer" not in detail.text
    assert '"option"' not in detail.text
    assert "The cell is the basic unit of life." not in detail.text
    assert "The cell membrane surrounds the cell." not in detail.text


def test_legacy_recovery_rejects_incomplete_stored_answers(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-legacy-incomplete@example.edu",
    )
    submitted_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    attempt_id = _seed_legacy_ungraded_attempt(
        auth_engine,
        owner,
        quiz_id,
        question_ids,
        submitted_at=submitted_at,
        second_answer=None,
    )
    before = _attempt_snapshot(auth_engine, attempt_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json={
            "answers": [
                {
                    "question_id": str(question_ids[0]),
                    "answer": "Cell",
                }
            ]
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert _attempt_snapshot(auth_engine, attempt_id) == before


def test_legacy_recovery_rejects_invalid_stored_answer_option(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-legacy-invalid-option@example.edu",
    )
    submitted_at = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
    attempt_id = _seed_legacy_ungraded_attempt(
        auth_engine,
        owner,
        quiz_id,
        question_ids,
        submitted_at=submitted_at,
        first_answer="Not an option",
    )
    before = _attempt_snapshot(auth_engine, attempt_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(owner, auth_settings),
        json=_answer_payload(question_ids, first_answer="Not an option"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert _attempt_snapshot(auth_engine, attempt_id) == before


def test_grading_failure_rolls_back_all_submission_changes(
    auth_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-rollback@example.edu",
    )
    submission = QuizAttemptSubmitRequest.model_validate(
        _answer_payload(question_ids)
    )
    with Session(auth_engine) as db:
        attempt = start_quiz_attempt(db, owner.id, quiz_id)
        attempt_id = attempt.id

        def fail_grading(**_kwargs: object) -> None:
            raise QuizGradingError("simulated grading failure")

        monkeypatch.setattr(
            quiz_service,
            "grade_attempt_answers",
            fail_grading,
        )
        with pytest.raises(QuizGradingError):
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


def test_cross_user_grading_attempt_is_rejected(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner, quiz_id, question_ids = _create_owned_quiz(
        auth_engine,
        "quiz-grading-owner@example.edu",
    )
    other, _, _ = _create_owned_quiz(
        auth_engine,
        "quiz-grading-other@example.edu",
    )
    attempt_id = _start_attempt(auth_client, owner, auth_settings, quiz_id)

    response = auth_client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=_headers(other, auth_settings),
        json=_answer_payload(question_ids),
    )
    retrieval = auth_client.get(
        f"/api/v1/quiz-attempts/{attempt_id}",
        headers=_headers(other, auth_settings),
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert retrieval.status_code == 404
    assert retrieval.json()["error"]["code"] == "not_found"
    with Session(auth_engine) as db:
        attempt = db.get(QuizAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "in_progress"
        assert attempt.score is None
        assert db.scalar(
            select(func.count())
            .select_from(QuizAnswer)
            .where(QuizAnswer.attempt_id == attempt_id)
        ) == 0
