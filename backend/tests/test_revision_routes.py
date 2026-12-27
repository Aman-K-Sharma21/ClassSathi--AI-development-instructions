from datetime import date, datetime, timedelta, timezone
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
    Flashcard,
    Lecture,
    RevisionPlan,
    RevisionTask,
    Subject,
    TopicPerformance,
    User,
)
from app.services.gap_detector import lecture_topic_key
from app.services.revision_planner import (
    RevisionPlannerPersistenceError,
    generate_revision_plan as real_generate_revision_plan,
    update_revision_task_status,
)

FIXED_NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
PLAN_SUMMARY_KEYS = {
    "id",
    "subject_id",
    "title",
    "start_date",
    "end_date",
    "target_date",
    "status",
    "total_tasks",
    "pending_tasks",
    "completed_tasks",
    "created_at",
    "updated_at",
}
PLAN_DETAIL_KEYS = PLAN_SUMMARY_KEYS | {"tasks"}
PLAN_GENERATED_KEYS = PLAN_DETAIL_KEYS | {"created_tasks"}
TASK_KEYS = {
    "id",
    "title",
    "task_type",
    "priority",
    "description",
    "scheduled_for",
    "status",
    "position",
    "completed_at",
    "lecture_id",
    "lecture_title",
    "topic_key",
}


def _headers(user_id: UUID, settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user_id, settings)}",
    }


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_user(engine: Engine, email: str) -> UUID:
    with Session(engine) as db:
        user = User(
            email=email,
            password_hash="unused-test-password-hash",
            display_name="Revision route test user",
        )
        db.add(user)
        db.commit()
        return user.id


def _create_subject(
    engine: Engine,
    user_id: UUID,
    name: str | None = None,
) -> UUID:
    with Session(engine) as db:
        subject = Subject(
            user_id=user_id,
            name=name or f"Subject {uuid4()}",
        )
        db.add(subject)
        db.commit()
        return subject.id


def _create_lecture(
    engine: Engine,
    subject_id: UUID,
    title: str = "Cell structure",
) -> UUID:
    with Session(engine) as db:
        lecture = Lecture(
            subject_id=subject_id,
            title=title,
            processing_status="ready",
            processing_version=1,
        )
        db.add(lecture)
        db.commit()
        return lecture.id


def _add_topic(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID,
    lecture_id: UUID,
    mastery_score: str = "0.400",
    evidence_count: int = 3,
) -> UUID:
    with Session(engine) as db:
        row = TopicPerformance(
            user_id=user_id,
            subject_id=subject_id,
            scope_key=subject_id,
            topic_key=lecture_topic_key(lecture_id),
            mastery_score=Decimal(mastery_score),
            evidence_count=evidence_count,
            weak_reason="low_quiz_accuracy",
            last_assessed_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(row)
        db.commit()
        return row.id


def _add_plan(
    engine: Engine,
    *,
    user_id: UUID,
    subject_id: UUID | None,
    title: str = "Revision plan",
    start_date: date = FIXED_NOW.date(),
    end_date: date = date(2027, 1, 2),
    status: str = "active",
    created_at: datetime = FIXED_NOW,
    updated_at: datetime = FIXED_NOW,
) -> UUID:
    with Session(engine) as db:
        plan = RevisionPlan(
            user_id=user_id,
            subject_id=subject_id,
            title=title,
            start_date=start_date,
            end_date=end_date,
            target_date=None,
            status=status,
            created_at=created_at,
            updated_at=updated_at,
        )
        db.add(plan)
        db.commit()
        return plan.id


def _add_task(
    engine: Engine,
    *,
    plan_id: UUID,
    title: str = "Revision task",
    task_type: str = "review_weak_topic",
    lecture_id: UUID | None = None,
    topic_performance_id: UUID | None = None,
    scheduled_for: date = FIXED_NOW.date(),
    status: str = "pending",
    position: int = 0,
    completed_at: datetime | None = None,
) -> UUID:
    with Session(engine) as db:
        task = RevisionTask(
            revision_plan_id=plan_id,
            topic_performance_id=topic_performance_id,
            lecture_id=lecture_id,
            title=title,
            task_type=task_type,
            scheduled_for=scheduled_for,
            status=status,
            position=position,
            completed_at=completed_at,
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        db.add(task)
        db.commit()
        return task.id


def _snapshot(engine: Engine) -> list[tuple[object, ...]]:
    with Session(engine) as db:
        plans = list(
            db.scalars(select(RevisionPlan).order_by(RevisionPlan.id))
        )
        tasks = list(
            db.scalars(select(RevisionTask).order_by(RevisionTask.id))
        )
        return [
            (
                "plan",
                plan.id,
                plan.user_id,
                plan.subject_id,
                plan.title,
                plan.status,
                plan.updated_at,
            )
            for plan in plans
        ] + [
            (
                "task",
                task.id,
                task.revision_plan_id,
                task.title,
                task.task_type,
                task.scheduled_for,
                task.status,
                task.position,
                task.completed_at,
                task.updated_at,
            )
            for task in tasks
        ]


def _plan_count_for_user(engine: Engine, user_id: UUID) -> int:
    with Session(engine) as db:
        return (
            db.scalar(
                select(func.count())
                .select_from(RevisionPlan)
                .where(RevisionPlan.user_id == user_id)
            )
            or 0
        )


def _assert_safe_task(item: dict[str, object], owner_id: UUID) -> None:
    assert set(item) == TASK_KEYS
    assert "user_id" not in item
    assert str(owner_id) not in [str(value) for value in item.values()]


def test_generate_plan_returns_detail_and_reuses_plan(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "revision-generate@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    _add_topic(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_id,
        lecture_id=lecture_id,
    )
    headers = _headers(owner_id, auth_settings)
    url = "/api/v1/revision/plans/generate"

    response = auth_client.post(url, headers=headers, json={})
    assert response.status_code == 200
    assert set(response.json()) == {"data"}
    data = response.json()["data"]
    assert set(data) == PLAN_GENERATED_KEYS
    assert data["subject_id"] is None
    assert data["status"] == "active"
    assert data["total_tasks"] == 1
    assert data["created_tasks"] == 1
    assert data["pending_tasks"] == 1
    assert data["completed_tasks"] == 0
    assert _parse_timestamp(data["created_at"]).utcoffset() == timedelta(0)
    assert _parse_timestamp(data["updated_at"]).utcoffset() == timedelta(0)
    task = data["tasks"][0]
    _assert_safe_task(task, owner_id)
    assert task["task_type"] == "review_weak_topic"
    assert task["priority"] == "high"
    assert task["status"] == "pending"
    assert task["position"] == 0
    assert date.fromisoformat(task["scheduled_for"]) == date.fromisoformat(
        data["start_date"]
    )
    assert task["lecture_id"] == str(lecture_id)
    assert task["lecture_title"] == "Cell structure"
    assert task["topic_key"] == lecture_topic_key(lecture_id)
    assert task["completed_at"] is None
    assert task["description"]
    for forbidden in ("user_id", "scope_key", str(owner_id)):
        assert forbidden not in response.text
    assert _plan_count_for_user(auth_engine, owner_id) == 1

    repeated = auth_client.post(url, headers=headers, json={})
    assert repeated.status_code == 200
    repeated_data = repeated.json()["data"]
    assert repeated_data["id"] == data["id"]
    assert repeated_data["created_tasks"] == 0
    assert repeated_data["total_tasks"] == 1
    assert repeated_data["tasks"][0]["id"] == task["id"]
    assert _plan_count_for_user(auth_engine, owner_id) == 1


def test_generate_filters_horizon_validation_and_empty_history(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "revision-filters@example.edu")
    subject_a = _create_subject(auth_engine, owner_id, "Subject A")
    subject_b = _create_subject(auth_engine, owner_id, "Subject B")
    lecture_a = _create_lecture(auth_engine, subject_a, "Lecture A")
    lecture_b = _create_lecture(auth_engine, subject_b, "Lecture B")
    for subject_id, lecture_id in (
        (subject_a, lecture_a),
        (subject_b, lecture_b),
    ):
        _add_topic(
            auth_engine,
            user_id=owner_id,
            subject_id=subject_id,
            lecture_id=lecture_id,
        )
    other_id = _create_user(auth_engine, "revision-filters-other@example.edu")
    other_subject = _create_subject(auth_engine, other_id, "Other")
    other_lecture = _create_lecture(auth_engine, other_subject, "Other lecture")
    headers = _headers(owner_id, auth_settings)
    url = "/api/v1/revision/plans/generate"

    by_subject = auth_client.post(
        url,
        headers=headers,
        json={"subject_id": str(subject_a)},
    )
    assert by_subject.status_code == 200
    subject_data = by_subject.json()["data"]
    assert subject_data["subject_id"] == str(subject_a)
    assert [task["lecture_id"] for task in subject_data["tasks"]] == [
        str(lecture_a)
    ]

    one_day = auth_client.post(
        url,
        headers=headers,
        json={"lecture_id": str(lecture_b), "horizon_days": 1},
    )
    assert one_day.status_code == 200
    one_day_data = one_day.json()["data"]
    assert one_day_data["subject_id"] == str(subject_b)
    assert one_day_data["start_date"] == one_day_data["end_date"]
    assert [task["lecture_id"] for task in one_day_data["tasks"]] == [
        str(lecture_b)
    ]

    for payload in (
        {"horizon_days": 0},
        {"horizon_days": 31},
        {"horizon_days": True},
        {"horizon_days": "7"},
        {"user_id": str(owner_id)},
        {"subject_id": "not-a-uuid"},
        {"lecture_id": 123},
        {"unexpected": True},
    ):
        invalid = auth_client.post(url, headers=headers, json=payload)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"

    for payload in (
        {"subject_id": str(other_subject)},
        {"lecture_id": str(other_lecture)},
        {"subject_id": str(uuid4())},
        {"lecture_id": str(uuid4())},
        {"subject_id": str(subject_a), "lecture_id": str(lecture_b)},
    ):
        rejected = auth_client.post(url, headers=headers, json=payload)
        assert rejected.status_code == 404
        assert rejected.json()["error"]["code"] == "not_found"

    empty_user = _create_user(auth_engine, "revision-empty@example.edu")
    empty = auth_client.post(
        url,
        headers=_headers(empty_user, auth_settings),
        json={},
    )
    assert empty.status_code == 200
    empty_data = empty.json()["data"]
    assert empty_data["tasks"] == []
    assert empty_data["total_tasks"] == 0
    assert empty_data["created_tasks"] == 0
    assert empty_data["pending_tasks"] == 0
    assert empty_data["completed_tasks"] == 0
    assert _plan_count_for_user(auth_engine, empty_user) == 1


def test_generate_route_delegates_with_authenticated_user(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_id = _create_user(auth_engine, "revision-spy@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    _add_topic(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_id,
        lecture_id=lecture_id,
    )
    calls: list[tuple[UUID, dict[str, object]]] = []

    def spy(
        db: Session,
        user_id: UUID,
        **kwargs: object,
    ) -> object:
        calls.append((user_id, kwargs))
        return real_generate_revision_plan(db, user_id, **kwargs)

    monkeypatch.setattr(
        "app.routes.revision.generate_revision_plan",
        spy,
    )
    response = auth_client.post(
        "/api/v1/revision/plans/generate",
        headers=_headers(owner_id, auth_settings),
        json={"subject_id": str(subject_id), "horizon_days": 3},
    )
    assert response.status_code == 200
    assert calls == [
        (
            owner_id,
            {
                "horizon_days": 3,
                "subject_id": subject_id,
                "lecture_id": None,
            },
        )
    ]


def test_list_plans_is_owner_scoped_filtered_paginated_and_read_only(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "revision-list-owner@example.edu")
    subject_a = _create_subject(auth_engine, owner_id, "Subject A")
    subject_b = _create_subject(auth_engine, owner_id, "Subject B")
    other_id = _create_user(auth_engine, "revision-list-other@example.edu")
    other_subject = _create_subject(auth_engine, other_id, "Other")
    base = FIXED_NOW
    plan_one = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_a,
        title="Plan one",
        updated_at=base + timedelta(hours=1),
    )
    plan_two = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_b,
        title="Plan two",
        updated_at=base + timedelta(hours=3),
    )
    plan_three = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_a,
        title="Plan three",
        status="archived",
        updated_at=base + timedelta(hours=3),
    )
    plan_four = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_b,
        title="Plan four",
        status="completed",
        updated_at=base + timedelta(hours=2),
    )
    _add_plan(
        auth_engine,
        user_id=other_id,
        subject_id=other_subject,
        title="Other secret plan",
        updated_at=base + timedelta(hours=5),
    )
    _add_task(
        auth_engine,
        plan_id=plan_one,
        title="Task pending",
        task_type="review_weak_topic",
        position=0,
        status="pending",
    )
    _add_task(
        auth_engine,
        plan_id=plan_one,
        title="Task completed",
        task_type="review_flashcards_overdue",
        position=1,
        status="completed",
        completed_at=base,
    )
    headers = _headers(owner_id, auth_settings)
    before = _snapshot(auth_engine)
    tie = sorted([str(plan_two), str(plan_three)], reverse=True)
    expected_order = tie + [str(plan_four), str(plan_one)]

    response = auth_client.get("/api/v1/revision/plans", headers=headers)
    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == {"items", "pagination"}
    assert data["pagination"] == {"limit": 20, "offset": 0, "total": 4}
    assert [item["id"] for item in data["items"]] == expected_order
    for item in data["items"]:
        assert set(item) == PLAN_SUMMARY_KEYS
        assert "tasks" not in item
        assert "user_id" not in item
        assert str(owner_id) not in [str(value) for value in item.values()]
    one = next(
        item for item in data["items"] if item["id"] == str(plan_one)
    )
    assert one["total_tasks"] == 2
    assert one["pending_tasks"] == 1
    assert one["completed_tasks"] == 1
    assert "Other secret plan" not in response.text
    assert str(other_id) not in response.text

    active = auth_client.get(
        "/api/v1/revision/plans?status=active",
        headers=headers,
    )
    assert active.status_code == 200
    assert [item["id"] for item in active.json()["data"]["items"]] == [
        str(plan_two),
        str(plan_one),
    ]
    archived = auth_client.get(
        "/api/v1/revision/plans?status=archived",
        headers=headers,
    )
    assert [item["id"] for item in archived.json()["data"]["items"]] == [
        str(plan_three)
    ]
    completed = auth_client.get(
        "/api/v1/revision/plans?status=completed",
        headers=headers,
    )
    assert [item["id"] for item in completed.json()["data"]["items"]] == [
        str(plan_four)
    ]

    by_subject = auth_client.get(
        f"/api/v1/revision/plans?subject_id={subject_a}",
        headers=headers,
    )
    assert by_subject.status_code == 200
    assert [item["id"] for item in by_subject.json()["data"]["items"]] == [
        str(plan_three),
        str(plan_one),
    ]
    for subject_filter in (other_subject, uuid4()):
        missing = auth_client.get(
            f"/api/v1/revision/plans?subject_id={subject_filter}",
            headers=headers,
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "not_found"

    page_one = auth_client.get(
        "/api/v1/revision/plans?limit=2&offset=0",
        headers=headers,
    )
    page_two = auth_client.get(
        "/api/v1/revision/plans?limit=2&offset=2",
        headers=headers,
    )
    combined = [
        item["id"]
        for response in (page_one, page_two)
        for item in response.json()["data"]["items"]
    ]
    assert combined == expected_order
    assert page_one.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 0,
        "total": 4,
    }
    assert page_two.json()["data"]["pagination"] == {
        "limit": 2,
        "offset": 2,
        "total": 4,
    }

    for query in (
        "status=unknown",
        "limit=0",
        "limit=101",
        "offset=-1",
        "subject_id=not-a-uuid",
    ):
        invalid = auth_client.get(
            f"/api/v1/revision/plans?{query}",
            headers=headers,
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"

    assert _snapshot(auth_engine) == before

    fresh = _create_user(auth_engine, "revision-readonly@example.edu")
    fresh_subject = _create_subject(auth_engine, fresh, "Fresh")
    fresh_lecture = _create_lecture(auth_engine, fresh_subject, "Fresh lecture")
    _add_topic(
        auth_engine,
        user_id=fresh,
        subject_id=fresh_subject,
        lecture_id=fresh_lecture,
    )
    empty_list = auth_client.get(
        "/api/v1/revision/plans",
        headers=_headers(fresh, auth_settings),
    )
    assert empty_list.status_code == 200
    assert empty_list.json()["data"]["items"] == []
    assert empty_list.json()["data"]["pagination"]["total"] == 0
    assert _plan_count_for_user(auth_engine, fresh) == 0


def test_plan_detail_orders_tasks_and_hides_other_users_plans(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "revision-detail-owner@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    plan_id = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_id,
        title="Detail plan",
    )
    empty_plan_id = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_id,
        title="Empty plan",
    )
    first_by_position = _add_task(
        auth_engine,
        plan_id=plan_id,
        title="First by position",
        task_type="review_weak_topic",
        lecture_id=lecture_id,
        position=0,
        status="completed",
        completed_at=FIXED_NOW,
    )
    tie_a = _add_task(
        auth_engine,
        plan_id=plan_id,
        title="Tie task",
        task_type="review_developing_topic",
        lecture_id=lecture_id,
        position=1,
    )
    tie_b = _add_task(
        auth_engine,
        plan_id=plan_id,
        title="Custom task",
        task_type="review_notes",
        lecture_id=lecture_id,
        position=1,
    )
    other_id = _create_user(auth_engine, "revision-detail-other@example.edu")
    other_subject = _create_subject(auth_engine, other_id, "Other")
    other_plan = _add_plan(
        auth_engine,
        user_id=other_id,
        subject_id=other_subject,
        title="Other private plan",
    )
    _add_task(
        auth_engine,
        plan_id=other_plan,
        title="Other private task",
        task_type="review_weak_topic",
        position=0,
    )
    headers = _headers(owner_id, auth_settings)
    before = _snapshot(auth_engine)

    response = auth_client.get(
        f"/api/v1/revision/plans/{plan_id}",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data) == PLAN_DETAIL_KEYS
    assert data["id"] == str(plan_id)
    assert data["total_tasks"] == 3
    assert data["pending_tasks"] == 2
    assert data["completed_tasks"] == 1
    expected_order = [str(first_by_position)] + sorted(
        [str(tie_a), str(tie_b)]
    )
    assert [task["id"] for task in data["tasks"]] == expected_order
    by_id = {task["id"]: task for task in data["tasks"]}
    for task in data["tasks"]:
        _assert_safe_task(task, owner_id)
        assert task["lecture_id"] == str(lecture_id)
        assert task["lecture_title"] == "Cell structure"
    assert by_id[str(first_by_position)]["status"] == "completed"
    assert (
        _parse_timestamp(by_id[str(first_by_position)]["completed_at"])
        == FIXED_NOW
    )
    assert by_id[str(first_by_position)]["priority"] == "high"
    priorities = {task["task_type"]: task["priority"] for task in data["tasks"]}
    assert priorities["review_weak_topic"] == "high"
    assert priorities["review_developing_topic"] == "normal"
    assert priorities["review_notes"] == "normal"
    assert "Other private plan" not in response.text
    assert "Other private task" not in response.text
    assert "user_id" not in response.text

    empty = auth_client.get(
        f"/api/v1/revision/plans/{empty_plan_id}",
        headers=headers,
    )
    assert empty.status_code == 200
    assert empty.json()["data"]["tasks"] == []
    assert empty.json()["data"]["total_tasks"] == 0

    for target in (other_plan, uuid4()):
        rejected = auth_client.get(
            f"/api/v1/revision/plans/{target}",
            headers=headers,
        )
        assert rejected.status_code == 404
        assert rejected.json()["error"]["code"] == "not_found"
    assert _snapshot(auth_engine) == before


def test_task_status_transitions_preserve_other_fields(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
) -> None:
    owner_id = _create_user(auth_engine, "revision-task-owner@example.edu")
    subject_id = _create_subject(auth_engine, owner_id, "Biology")
    lecture_id = _create_lecture(auth_engine, subject_id, "Cell structure")
    plan_id = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=subject_id,
    )
    task_id = _add_task(
        auth_engine,
        plan_id=plan_id,
        title="Original title",
        task_type="review_weak_topic",
        lecture_id=lecture_id,
        scheduled_for=date(2026, 12, 28),
        status="pending",
        position=3,
    )
    other_id = _create_user(auth_engine, "revision-task-other@example.edu")
    other_plan = _add_plan(
        auth_engine,
        user_id=other_id,
        subject_id=None,
        title="Other plan",
    )
    other_task = _add_task(
        auth_engine,
        plan_id=other_plan,
        title="Other task",
        position=0,
    )
    headers = _headers(owner_id, auth_settings)
    url = f"/api/v1/revision/tasks/{task_id}"

    completed = auth_client.patch(
        url,
        headers=headers,
        json={"status": "completed"},
    )
    assert completed.status_code == 200
    assert set(completed.json()) == {"data"}
    data = completed.json()["data"]
    _assert_safe_task(data, owner_id)
    assert data["status"] == "completed"
    assert data["completed_at"] is not None
    assert _parse_timestamp(data["completed_at"]).utcoffset() == timedelta(0)
    assert data["title"] == "Original title"
    assert data["task_type"] == "review_weak_topic"
    assert data["priority"] == "high"
    assert data["scheduled_for"] == "2026-12-28"
    assert data["position"] == 3
    assert data["lecture_id"] == str(lecture_id)
    first_completed_at = data["completed_at"]

    repeated = auth_client.patch(
        url,
        headers=headers,
        json={"status": "completed"},
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["status"] == "completed"
    assert repeated.json()["data"]["completed_at"] == first_completed_at

    skipped = auth_client.patch(
        url,
        headers=headers,
        json={"status": "skipped"},
    )
    assert skipped.status_code == 200
    skipped_data = skipped.json()["data"]
    assert skipped_data["status"] == "skipped"
    assert skipped_data["completed_at"] is None
    assert skipped_data["title"] == "Original title"
    assert skipped_data["scheduled_for"] == "2026-12-28"
    assert skipped_data["position"] == 3

    completed_again = auth_client.patch(
        url,
        headers=headers,
        json={"status": "completed"},
    )
    assert completed_again.status_code == 200
    assert completed_again.json()["data"]["completed_at"] is not None
    pending = auth_client.patch(
        url,
        headers=headers,
        json={"status": "pending"},
    )
    assert pending.status_code == 200
    assert pending.json()["data"]["status"] == "pending"
    assert pending.json()["data"]["completed_at"] is None

    for payload in (
        {"status": "in_progress"},
        {"status": "completed", "title": "Hacked title"},
        {"title": "Hacked title"},
        {"status": "completed", "priority": "normal"},
        {},
    ):
        invalid = auth_client.patch(url, headers=headers, json=payload)
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"

    for target in (other_task, uuid4()):
        rejected = auth_client.patch(
            f"/api/v1/revision/tasks/{target}",
            headers=headers,
            json={"status": "completed"},
        )
        assert rejected.status_code == 404
        assert rejected.json()["error"]["code"] == "not_found"

    with Session(auth_engine) as db:
        row = db.get(RevisionTask, task_id)
        other_row = db.get(RevisionTask, other_task)
        assert row.title == "Original title"
        assert row.scheduled_for == date(2026, 12, 28)
        assert row.position == 3
        assert row.status == "pending"
        assert row.completed_at is None
        assert other_row.status == "pending"
        assert other_row.completed_at is None


def test_task_update_persistence_failure_rolls_back_and_maps_safely(
    auth_client: TestClient,
    auth_engine: Engine,
    auth_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_id = _create_user(auth_engine, "revision-rollback@example.edu")
    plan_id = _add_plan(
        auth_engine,
        user_id=owner_id,
        subject_id=None,
    )
    task_id = _add_task(
        auth_engine,
        plan_id=plan_id,
        title="Rollback task",
        status="pending",
        position=0,
    )

    def fail_commit() -> None:
        raise SQLAlchemyError("simulated commit failure")

    with Session(auth_engine) as db:
        monkeypatch.setattr(db, "commit", fail_commit)
        with pytest.raises(RevisionPlannerPersistenceError):
            update_revision_task_status(
                db,
                owner_id,
                task_id,
                "completed",
            )
    with Session(auth_engine) as db:
        row = db.get(RevisionTask, task_id)
        assert row.status == "pending"
        assert row.completed_at is None
        assert row.title == "Rollback task"

    def raise_persistence(*_args: object, **_kwargs: object) -> object:
        raise RevisionPlannerPersistenceError("secret database detail")

    monkeypatch.setattr(
        "app.routes.revision.update_revision_task_status",
        raise_persistence,
    )
    failed = auth_client.patch(
        f"/api/v1/revision/tasks/{task_id}",
        headers=_headers(owner_id, auth_settings),
        json={"status": "completed"},
    )
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "internal_error"
    assert "secret database detail" not in failed.text
    assert "secret database detail" not in failed.json()["error"]["message"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/revision/plans/generate"),
        ("GET", "/api/v1/revision/plans"),
        ("GET", f"/api/v1/revision/plans/{uuid4()}"),
        ("PATCH", f"/api/v1/revision/tasks/{uuid4()}"),
    ],
)
def test_revision_routes_require_authentication(
    auth_client: TestClient,
    method: str,
    path: str,
) -> None:
    kwargs = {"json": {"status": "completed"}} if method == "PATCH" else {}
    response = auth_client.request(method, path, **kwargs)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"
