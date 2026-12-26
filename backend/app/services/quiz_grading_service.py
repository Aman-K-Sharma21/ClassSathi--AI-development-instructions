from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Question, QuizAnswer, QuizAttempt

POINTS_PER_QUESTION = Decimal("1.00")
ZERO_POINTS = Decimal("0.00")


class QuizGradingError(Exception):
    pass


@dataclass(frozen=True)
class QuestionGradingData:
    options: object
    correct_answer: object


def load_question_grading_data(
    db: Session,
    quiz_id: UUID,
) -> dict[UUID, QuestionGradingData]:
    rows = db.execute(
        select(
            Question.id,
            Question.options,
            Question.correct_answer,
        ).where(Question.quiz_id == quiz_id)
    ).all()
    return {
        question_id: QuestionGradingData(
            options=options,
            correct_answer=correct_answer,
        )
        for question_id, options, correct_answer in rows
    }


def extract_option(value: object) -> str | None:
    if isinstance(value, dict):
        option = value.get("option")
        return option if isinstance(option, str) else None
    if isinstance(value, str):
        return value
    return None


def attempt_has_graded_result(attempt: QuizAttempt) -> bool:
    return attempt.score is not None or attempt.correct_count is not None


def grade_attempt_answers(
    *,
    attempt: QuizAttempt,
    answers: list[QuizAnswer],
    grading_data: dict[UUID, QuestionGradingData],
) -> None:
    if not answers:
        raise QuizGradingError
    answer_question_ids = [answer.question_id for answer in answers]
    if len(set(answer_question_ids)) != len(answer_question_ids):
        raise QuizGradingError
    if set(answer_question_ids) != set(grading_data):
        raise QuizGradingError

    correct_count = 0
    for answer in answers:
        data = grading_data.get(answer.question_id)
        if data is None:
            raise QuizGradingError
        expected = extract_option(data.correct_answer)
        selected = extract_option(answer.answer)
        if expected is None or selected is None:
            raise QuizGradingError
        is_correct = selected == expected
        answer.is_correct = is_correct
        answer.points_awarded = (
            POINTS_PER_QUESTION if is_correct else ZERO_POINTS
        )
        if is_correct:
            correct_count += 1

    attempt.score = POINTS_PER_QUESTION * correct_count
    attempt.correct_count = correct_count
    attempt.question_count = len(answers)
