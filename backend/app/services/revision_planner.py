"""Personalized revision planning engine for Phase 14.1.

The planner consumes persisted ``TopicPerformance`` rows and flashcard
``due_at`` schedules. It never runs learning-gap detection and makes no AI or
external-service calls.

Rules:

* Only owned ``TopicPerformance`` rows whose ``lecture:<UUID hex>`` topic key
  resolves to an owned lecture in the same subject are used.
* Weak topics create a high-priority ``review_weak_topic`` task on the current
  local date. Developing topics create a normal-priority
  ``review_developing_topic`` task on the current local date. Strong and
  insufficient-evidence topics do not create tasks.
* Owned flashcards linked to an owned lecture and due before the end of the
  planning horizon are grouped into one task per lecture. Any lecture with an
  overdue card creates a high-priority ``review_flashcards_overdue`` task on
  the current local date. Otherwise the task is a normal-priority
  ``review_flashcards_upcoming`` task scheduled on the earliest local due date.
* Planning uses the user's stored IANA timezone for local calendar dates. The
  planning period starts on the current local date and covers
  ``horizon_days`` calendar days, default 7 and at most 30.
* An active plan is reused only when the owner, subject scope, start date, and
  end date all match. Existing generated tasks are matched by stable source
  identity (topic performance + lecture, or lecture for flashcard tasks).
  Existing tasks are never modified or deleted, so completion progress and
  user-edited fields are preserved. New tasks are appended in deterministic
  order and the whole operation uses one transaction.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import (
    Flashcard,
    Lecture,
    RevisionPlan,
    RevisionTask,
    Subject,
    TopicPerformance,
    User,
)
from app.models.types import utc_now
from app.services.gap_detector import (
    CLASSIFICATION_DEVELOPING,
    CLASSIFICATION_INSUFFICIENT,
    CLASSIFICATION_STRONG,
    CLASSIFICATION_WEAK,
    DEVELOPING_THRESHOLD,
    MIN_TOPIC_EVIDENCE,
    TOPIC_KEY_PREFIX,
    WEAK_THRESHOLD,
    lecture_topic_key,
)

DEFAULT_PLANNING_HORIZON_DAYS = 7
MIN_PLANNING_HORIZON_DAYS = 1
MAX_PLANNING_HORIZON_DAYS = 30
MAX_GENERATED_TASKS_PER_PLAN = 100

PLAN_STATUS_ACTIVE = "active"
PLAN_STATUS_COMPLETED = "completed"
PLAN_STATUS_ARCHIVED = "archived"
TASK_STATUS_PENDING = "pending"
TASK_STATUS_COMPLETED = "completed"
TASK_STATUS_SKIPPED = "skipped"
VALID_PLAN_STATUSES = frozenset(
    {PLAN_STATUS_ACTIVE, PLAN_STATUS_COMPLETED, PLAN_STATUS_ARCHIVED}
)
VALID_TASK_STATUSES = frozenset(
    {TASK_STATUS_PENDING, TASK_STATUS_COMPLETED, TASK_STATUS_SKIPPED}
)

PRIORITY_HIGH = "high"
PRIORITY_NORMAL = "normal"

TASK_TYPE_WEAK_TOPIC = "review_weak_topic"
TASK_TYPE_DEVELOPING_TOPIC = "review_developing_topic"
TASK_TYPE_FLASHCARDS_OVERDUE = "review_flashcards_overdue"
TASK_TYPE_FLASHCARDS_UPCOMING = "review_flashcards_upcoming"

TOPIC_TASK_TYPES = frozenset(
    {TASK_TYPE_WEAK_TOPIC, TASK_TYPE_DEVELOPING_TOPIC}
)
FLASHCARD_TASK_TYPES = frozenset(
    {TASK_TYPE_FLASHCARDS_OVERDUE, TASK_TYPE_FLASHCARDS_UPCOMING}
)

TASK_PRIORITY_BY_TYPE: dict[str, str] = {
    TASK_TYPE_WEAK_TOPIC: PRIORITY_HIGH,
    TASK_TYPE_DEVELOPING_TOPIC: PRIORITY_NORMAL,
    TASK_TYPE_FLASHCARDS_OVERDUE: PRIORITY_HIGH,
    TASK_TYPE_FLASHCARDS_UPCOMING: PRIORITY_NORMAL,
}

TASK_DESCRIPTION_BY_TYPE: dict[str, str] = {
    TASK_TYPE_WEAK_TOPIC: (
        "Revise this lecture because its stored topic mastery is weak."
    ),
    TASK_TYPE_DEVELOPING_TOPIC: (
        "Revise this lecture to strengthen its developing topic mastery."
    ),
    TASK_TYPE_FLASHCARDS_OVERDUE: (
        "Review overdue flashcards for this lecture today."
    ),
    TASK_TYPE_FLASHCARDS_UPCOMING: (
        "Review flashcards due within the planning horizon."
    ),
}
DEFAULT_TASK_DESCRIPTION = "Revision task for this plan."

MAX_PLAN_TITLE_LENGTH = 160
MAX_TASK_TITLE_LENGTH = 200


class RevisionPlannerRequestError(Exception):
    """Invalid planner input such as a naive timestamp or bad horizon."""


class RevisionPlannerScopeNotFound(Exception):
    """Requested subject or lecture filter is missing or not owned."""


class RevisionPlannerPersistenceError(Exception):
    """Database read or write failed during planning."""


class RevisionPlanNotFound(Exception):
    """Revision plan is missing or not owned by the user."""


class RevisionTaskNotFound(Exception):
    """Revision task is missing or not owned by the user."""


@dataclass(frozen=True)
class RevisionTaskResult:
    id: UUID
    title: str
    description: str
    task_type: str
    priority: str
    scheduled_for: date
    status: str
    position: int
    completed_at: datetime | None
    lecture_id: UUID | None
    lecture_title: str | None
    topic_key: str | None


@dataclass(frozen=True)
class RevisionPlanResult:
    plan_id: UUID
    subject_id: UUID | None
    title: str
    start_date: date
    end_date: date
    target_date: date | None
    status: str
    total_tasks: int
    created_tasks: int
    pending_tasks: int
    completed_tasks: int
    created_at: datetime
    updated_at: datetime
    tasks: list[RevisionTaskResult]


@dataclass(frozen=True)
class RevisionPlanSummaryResult:
    plan_id: UUID
    subject_id: UUID | None
    title: str
    start_date: date
    end_date: date
    target_date: date | None
    status: str
    total_tasks: int
    pending_tasks: int
    completed_tasks: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class _TopicSource:
    topic_performance_id: UUID
    topic_key: str
    lecture_id: UUID
    lecture_title: str
    classification: str


@dataclass
class _FlashcardGroup:
    lecture_id: UUID
    lecture_title: str
    card_count: int = 0
    has_overdue: bool = False
    earliest_schedule: date | None = None


@dataclass(frozen=True)
class _DesiredTask:
    source_kind: str
    topic_performance_id: UUID | None
    lecture_id: UUID
    task_type: str
    priority: str
    scheduled_for: date
    title: str
    description: str
    sort_key: tuple[object, ...]


def _normalize_utc(value: datetime | None) -> datetime:
    if value is None:
        return utc_now().astimezone(timezone.utc)
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise RevisionPlannerRequestError
    return value.astimezone(timezone.utc)


def _validate_horizon(horizon_days: object) -> int:
    if (
        isinstance(horizon_days, bool)
        or not isinstance(horizon_days, int)
        or horizon_days < MIN_PLANNING_HORIZON_DAYS
        or horizon_days > MAX_PLANNING_HORIZON_DAYS
    ):
        raise RevisionPlannerRequestError
    return horizon_days


def _zone_for(name: str) -> timezone | ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return timezone.utc


def _bounded_text(value: str, limit: int) -> str:
    cleaned = value.replace("\x00", " ").strip()
    return cleaned[:limit]


def _parse_lecture_key(topic_key: str) -> UUID | None:
    if not topic_key.startswith(TOPIC_KEY_PREFIX):
        return None
    raw = topic_key[len(TOPIC_KEY_PREFIX):]
    if len(raw) != 32:
        return None
    try:
        value = UUID(hex=raw)
    except ValueError:
        return None
    return value if value.hex == raw.lower() else None


def _classify_topic(mastery_score: Decimal, evidence_count: int) -> str:
    if evidence_count < MIN_TOPIC_EVIDENCE:
        return CLASSIFICATION_INSUFFICIENT
    if mastery_score < WEAK_THRESHOLD:
        return CLASSIFICATION_WEAK
    if mastery_score < DEVELOPING_THRESHOLD:
        return CLASSIFICATION_DEVELOPING
    return CLASSIFICATION_STRONG


def _validate_filters(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
) -> UUID | None:
    if subject_id is not None:
        owned_subject = db.scalar(
            select(Subject.id).where(
                Subject.id == subject_id,
                Subject.user_id == user_id,
            )
        )
        if owned_subject is None:
            raise RevisionPlannerScopeNotFound
    lecture_subject_id: UUID | None = None
    if lecture_id is not None:
        row = db.execute(
            select(Lecture.subject_id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id == lecture_id,
                Subject.user_id == user_id,
            )
        ).first()
        if row is None:
            raise RevisionPlannerScopeNotFound
        lecture_subject_id = row[0]
        if subject_id is not None and lecture_subject_id != subject_id:
            raise RevisionPlannerScopeNotFound
    return lecture_subject_id


def _load_topic_sources(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
    lecture_subject_id: UUID | None,
) -> list[_TopicSource]:
    conditions = [TopicPerformance.user_id == user_id]
    if subject_id is not None:
        conditions.append(TopicPerformance.subject_id == subject_id)
    if lecture_id is not None:
        conditions.append(TopicPerformance.topic_key == lecture_topic_key(lecture_id))
        conditions.append(TopicPerformance.subject_id == lecture_subject_id)
    rows = list(
        db.scalars(
            select(TopicPerformance)
            .where(*conditions)
            .order_by(
                TopicPerformance.topic_key.asc(),
                TopicPerformance.scope_key.asc(),
                TopicPerformance.id.asc(),
            )
        )
    )
    if not rows:
        return []
    lecture_ids = {
        parsed
        for row in rows
        if (parsed := _parse_lecture_key(row.topic_key)) is not None
    }
    lectures: dict[UUID, tuple[str, UUID]] = {}
    if lecture_ids:
        lecture_rows = db.execute(
            select(Lecture.id, Lecture.title, Lecture.subject_id)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id.in_(lecture_ids),
                Subject.user_id == user_id,
            )
        ).all()
        lectures = {
            row_id: (title, row_subject_id)
            for row_id, title, row_subject_id in lecture_rows
        }
    sources: list[_TopicSource] = []
    for row in rows:
        lecture_uuid = _parse_lecture_key(row.topic_key)
        if lecture_uuid is None:
            continue
        lecture = lectures.get(lecture_uuid)
        if lecture is None or row.subject_id is None:
            continue
        lecture_title, owner_subject_id = lecture
        if owner_subject_id != row.subject_id:
            continue
        classification = _classify_topic(row.mastery_score, row.evidence_count)
        if classification not in {
            CLASSIFICATION_WEAK,
            CLASSIFICATION_DEVELOPING,
        }:
            continue
        sources.append(
            _TopicSource(
                topic_performance_id=row.id,
                topic_key=row.topic_key,
                lecture_id=lecture_uuid,
                lecture_title=lecture_title,
                classification=classification,
            )
        )
    return sources


def _load_flashcard_groups(
    db: Session,
    user_id: UUID,
    subject_id: UUID | None,
    lecture_id: UUID | None,
    *,
    current_time: datetime,
    tz: timezone | ZoneInfo,
    start_date: date,
    end_date: date,
    horizon_end_exclusive_utc: datetime,
) -> dict[UUID, _FlashcardGroup]:
    conditions = [
        Flashcard.user_id == user_id,
        Subject.user_id == user_id,
        Flashcard.due_at < horizon_end_exclusive_utc,
    ]
    if subject_id is not None:
        conditions.append(Lecture.subject_id == subject_id)
    if lecture_id is not None:
        conditions.append(Flashcard.lecture_id == lecture_id)
    rows = db.execute(
        select(
            Flashcard.lecture_id,
            Flashcard.due_at,
            Lecture.id,
            Lecture.title,
        )
        .join(Lecture, Lecture.id == Flashcard.lecture_id)
        .join(Subject, Subject.id == Lecture.subject_id)
        .where(*conditions)
        .order_by(Flashcard.lecture_id.asc(), Flashcard.id.asc())
    ).all()
    groups: dict[UUID, _FlashcardGroup] = {}
    for _card_lecture_id, due_at, row_lecture_id, lecture_title in rows:
        if due_at.tzinfo is None or due_at.utcoffset() is None:
            raise RevisionPlannerPersistenceError
        due_utc = due_at.astimezone(timezone.utc)
        group = groups.get(row_lecture_id)
        if group is None:
            group = _FlashcardGroup(
                lecture_id=row_lecture_id,
                lecture_title=lecture_title,
            )
            groups[row_lecture_id] = group
        group.card_count += 1
        if due_utc <= current_time:
            group.has_overdue = True
            schedule = start_date
        else:
            schedule = due_utc.astimezone(tz).date()
            if schedule < start_date:
                schedule = start_date
            if schedule > end_date:
                schedule = end_date
        if (
            group.earliest_schedule is None
            or schedule < group.earliest_schedule
        ):
            group.earliest_schedule = schedule
    return groups


def _build_desired_tasks(
    topic_sources: list[_TopicSource],
    flashcard_groups: dict[UUID, _FlashcardGroup],
    start_date: date,
) -> list[_DesiredTask]:
    desired: list[_DesiredTask] = []
    for source in topic_sources:
        if source.classification == CLASSIFICATION_WEAK:
            task_type = TASK_TYPE_WEAK_TOPIC
            title_prefix = "Review weak topic"
        else:
            task_type = TASK_TYPE_DEVELOPING_TOPIC
            title_prefix = "Review topic"
        priority = TASK_PRIORITY_BY_TYPE[task_type]
        desired.append(
            _DesiredTask(
                source_kind="topic",
                topic_performance_id=source.topic_performance_id,
                lecture_id=source.lecture_id,
                task_type=task_type,
                priority=priority,
                scheduled_for=start_date,
                title=_bounded_text(
                    f"{title_prefix}: {source.lecture_title}",
                    MAX_TASK_TITLE_LENGTH,
                ),
                description=TASK_DESCRIPTION_BY_TYPE[task_type],
                sort_key=(
                    start_date,
                    0 if priority == PRIORITY_HIGH else 1,
                    0,
                    source.topic_key,
                    str(source.lecture_id),
                    str(source.topic_performance_id),
                ),
            )
        )
    for group in flashcard_groups.values():
        if group.earliest_schedule is None:
            continue
        if group.has_overdue:
            task_type = TASK_TYPE_FLASHCARDS_OVERDUE
            title_prefix = "Review overdue flashcards"
            scheduled_for = start_date
        else:
            task_type = TASK_TYPE_FLASHCARDS_UPCOMING
            title_prefix = "Review flashcards"
            scheduled_for = group.earliest_schedule
        priority = TASK_PRIORITY_BY_TYPE[task_type]
        desired.append(
            _DesiredTask(
                source_kind="flashcards",
                topic_performance_id=None,
                lecture_id=group.lecture_id,
                task_type=task_type,
                priority=priority,
                scheduled_for=scheduled_for,
                title=_bounded_text(
                    f"{title_prefix}: {group.lecture_title}",
                    MAX_TASK_TITLE_LENGTH,
                ),
                description=TASK_DESCRIPTION_BY_TYPE[task_type],
                sort_key=(
                    scheduled_for,
                    0 if priority == PRIORITY_HIGH else 1,
                    1,
                    str(group.lecture_id),
                    str(group.lecture_id),
                    "",
                ),
            )
        )
    desired.sort(key=lambda item: item.sort_key)
    return desired[:MAX_GENERATED_TASKS_PER_PLAN]


def _find_active_plan(
    db: Session,
    user_id: UUID,
    plan_subject_id: UUID | None,
    start_date: date,
    end_date: date,
) -> RevisionPlan | None:
    conditions = [
        RevisionPlan.user_id == user_id,
        RevisionPlan.status == PLAN_STATUS_ACTIVE,
        RevisionPlan.start_date == start_date,
        RevisionPlan.end_date == end_date,
    ]
    if plan_subject_id is None:
        conditions.append(RevisionPlan.subject_id.is_(None))
    else:
        conditions.append(RevisionPlan.subject_id == plan_subject_id)
    return db.scalar(
        select(RevisionPlan)
        .where(*conditions)
        .order_by(
            RevisionPlan.created_at.desc(),
            RevisionPlan.id.desc(),
        )
        .limit(1)
        .with_for_update()
    )


def _plan_title(
    subject_name: str | None,
    start_date: date,
    end_date: date,
) -> str:
    prefix = f"{subject_name} revision plan" if subject_name else "Revision plan"
    return _bounded_text(
        f"{prefix} ({start_date.isoformat()} to {end_date.isoformat()})",
        MAX_PLAN_TITLE_LENGTH,
    )


def _build_result(
    db: Session,
    user_id: UUID,
    plan: RevisionPlan,
    tasks: list[RevisionTask],
    created_tasks: int,
) -> RevisionPlanResult:
    lecture_ids = {
        task.lecture_id for task in tasks if task.lecture_id is not None
    }
    lecture_titles: dict[UUID, str] = {}
    if lecture_ids:
        lecture_rows = db.execute(
            select(Lecture.id, Lecture.title)
            .join(Subject, Lecture.subject_id == Subject.id)
            .where(
                Lecture.id.in_(lecture_ids),
                Subject.user_id == user_id,
            )
        ).all()
        lecture_titles = {
            row_id: title for row_id, title in lecture_rows
        }
    topic_ids = {
        task.topic_performance_id
        for task in tasks
        if task.topic_performance_id is not None
    }
    topic_keys: dict[UUID, str] = {}
    if topic_ids:
        topic_rows = db.execute(
            select(TopicPerformance.id, TopicPerformance.topic_key).where(
                TopicPerformance.user_id == user_id,
                TopicPerformance.id.in_(topic_ids),
            )
        ).all()
        topic_keys = {row_id: key for row_id, key in topic_rows}
    ordered_tasks = sorted(
        tasks,
        key=lambda task: (
            task.position,
            str(task.id),
        ),
    )
    task_results = [
        RevisionTaskResult(
            id=task.id,
            title=task.title,
            description=TASK_DESCRIPTION_BY_TYPE.get(
                task.task_type,
                DEFAULT_TASK_DESCRIPTION,
            ),
            task_type=task.task_type,
            priority=TASK_PRIORITY_BY_TYPE.get(
                task.task_type,
                PRIORITY_NORMAL,
            ),
            scheduled_for=task.scheduled_for,
            status=task.status,
            position=task.position,
            completed_at=task.completed_at,
            lecture_id=task.lecture_id,
            lecture_title=(
                lecture_titles.get(task.lecture_id)
                if task.lecture_id is not None
                else None
            ),
            topic_key=(
                topic_keys.get(task.topic_performance_id)
                if task.topic_performance_id is not None
                else None
            ),
        )
        for task in ordered_tasks
    ]
    return RevisionPlanResult(
        plan_id=plan.id,
        subject_id=plan.subject_id,
        title=plan.title,
        start_date=plan.start_date,
        end_date=plan.end_date,
        target_date=plan.target_date,
        status=plan.status,
        total_tasks=len(task_results),
        created_tasks=created_tasks,
        pending_tasks=sum(
            1 for task in task_results if task.status == TASK_STATUS_PENDING
        ),
        completed_tasks=sum(
            1
            for task in task_results
            if task.status == TASK_STATUS_COMPLETED
        ),
        created_at=plan.created_at,
        updated_at=plan.updated_at,
        tasks=task_results,
    )


def generate_revision_plan(
    db: Session,
    user_id: UUID,
    *,
    now: datetime | None = None,
    horizon_days: int = DEFAULT_PLANNING_HORIZON_DAYS,
    subject_id: UUID | None = None,
    lecture_id: UUID | None = None,
) -> RevisionPlanResult:
    """Create or update an active revision plan for the authenticated user."""

    current_time = _normalize_utc(now)
    horizon = _validate_horizon(horizon_days)
    try:
        lecture_subject_id = _validate_filters(
            db,
            user_id,
            subject_id,
            lecture_id,
        )
        user_timezone = db.scalar(
            select(User.timezone).where(User.id == user_id)
        )
        if user_timezone is None:
            raise RevisionPlannerScopeNotFound
        tz = _zone_for(user_timezone)
        start_date = current_time.astimezone(tz).date()
        end_date = start_date + timedelta(days=horizon - 1)
        horizon_end_exclusive_utc = datetime.combine(
            end_date + timedelta(days=1),
            time.min,
            tzinfo=tz,
        ).astimezone(timezone.utc)
        plan_subject_id = (
            subject_id if subject_id is not None else lecture_subject_id
        )
        topic_sources = _load_topic_sources(
            db,
            user_id,
            subject_id,
            lecture_id,
            lecture_subject_id,
        )
        flashcard_groups = _load_flashcard_groups(
            db,
            user_id,
            subject_id,
            lecture_id,
            current_time=current_time,
            tz=tz,
            start_date=start_date,
            end_date=end_date,
            horizon_end_exclusive_utc=horizon_end_exclusive_utc,
        )
        desired_tasks = _build_desired_tasks(
            topic_sources,
            flashcard_groups,
            start_date,
        )
        plan = _find_active_plan(
            db,
            user_id,
            plan_subject_id,
            start_date,
            end_date,
        )
        created_plan = False
        if plan is None:
            subject_name = (
                db.scalar(
                    select(Subject.name).where(
                        Subject.id == plan_subject_id,
                        Subject.user_id == user_id,
                    )
                )
                if plan_subject_id is not None
                else None
            )
            plan = RevisionPlan(
                user_id=user_id,
                subject_id=plan_subject_id,
                title=_plan_title(subject_name, start_date, end_date),
                start_date=start_date,
                end_date=end_date,
                target_date=None,
                status=PLAN_STATUS_ACTIVE,
                created_at=current_time,
                updated_at=current_time,
            )
            db.add(plan)
            db.flush()
            created_plan = True
        existing_tasks = list(
            db.scalars(
                select(RevisionTask)
                .where(RevisionTask.revision_plan_id == plan.id)
                .order_by(
                    RevisionTask.position.asc(),
                    RevisionTask.id.asc(),
                )
                .with_for_update()
            )
        )
        existing_topic_sources: dict[tuple[UUID, UUID], RevisionTask] = {}
        existing_flashcard_sources: dict[UUID, RevisionTask] = {}
        for task in existing_tasks:
            if (
                task.topic_performance_id is not None
                and task.lecture_id is not None
                and task.task_type in TOPIC_TASK_TYPES
            ):
                existing_topic_sources.setdefault(
                    (task.topic_performance_id, task.lecture_id),
                    task,
                )
            elif (
                task.topic_performance_id is None
                and task.lecture_id is not None
                and task.task_type in FLASHCARD_TASK_TYPES
            ):
                existing_flashcard_sources.setdefault(task.lecture_id, task)
        next_position = max(
            (task.position for task in existing_tasks),
            default=-1,
        ) + 1
        created_list: list[RevisionTask] = []
        for spec in desired_tasks:
            if spec.source_kind == "topic":
                matched = existing_topic_sources.get(
                    (spec.topic_performance_id, spec.lecture_id)
                )
            else:
                matched = existing_flashcard_sources.get(spec.lecture_id)
            if matched is not None:
                continue
            task = RevisionTask(
                revision_plan_id=plan.id,
                topic_performance_id=spec.topic_performance_id,
                lecture_id=spec.lecture_id,
                title=spec.title,
                task_type=spec.task_type,
                scheduled_for=spec.scheduled_for,
                status=TASK_STATUS_PENDING,
                position=next_position,
                completed_at=None,
                created_at=current_time,
                updated_at=current_time,
            )
            db.add(task)
            created_list.append(task)
            next_position += 1
            if spec.source_kind == "topic":
                existing_topic_sources[
                    (spec.topic_performance_id, spec.lecture_id)
                ] = task
            else:
                existing_flashcard_sources[spec.lecture_id] = task
        if created_list and not created_plan:
            plan.updated_at = current_time
        db.flush()
        all_tasks = existing_tasks + created_list
        result = _build_result(
            db,
            user_id,
            plan,
            all_tasks,
            len(created_list),
        )
        db.commit()
        return result
    except (RevisionPlannerRequestError, RevisionPlannerScopeNotFound):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RevisionPlannerPersistenceError from None


def list_revision_plans(
    db: Session,
    user_id: UUID,
    *,
    status: str | None = None,
    subject_id: UUID | None = None,
    limit: int,
    offset: int,
) -> tuple[list[RevisionPlanSummaryResult], int]:
    """Read caller-owned revision plans without generating or modifying data."""

    if limit < 1 or offset < 0:
        raise RevisionPlannerRequestError
    if status is not None and status not in VALID_PLAN_STATUSES:
        raise RevisionPlannerRequestError
    try:
        if subject_id is not None:
            _validate_filters(db, user_id, subject_id, None)
        conditions = [RevisionPlan.user_id == user_id]
        if status is not None:
            conditions.append(RevisionPlan.status == status)
        if subject_id is not None:
            conditions.append(RevisionPlan.subject_id == subject_id)
        total = db.scalar(
            select(func.count()).select_from(RevisionPlan).where(*conditions)
        ) or 0
        total_tasks = (
            select(func.count(RevisionTask.id))
            .where(RevisionTask.revision_plan_id == RevisionPlan.id)
            .correlate(RevisionPlan)
            .scalar_subquery()
        )
        pending_tasks = (
            select(func.count(RevisionTask.id))
            .where(
                RevisionTask.revision_plan_id == RevisionPlan.id,
                RevisionTask.status == TASK_STATUS_PENDING,
            )
            .correlate(RevisionPlan)
            .scalar_subquery()
        )
        completed_tasks = (
            select(func.count(RevisionTask.id))
            .where(
                RevisionTask.revision_plan_id == RevisionPlan.id,
                RevisionTask.status == TASK_STATUS_COMPLETED,
            )
            .correlate(RevisionPlan)
            .scalar_subquery()
        )
        rows = db.execute(
            select(
                RevisionPlan,
                total_tasks.label("total_tasks"),
                pending_tasks.label("pending_tasks"),
                completed_tasks.label("completed_tasks"),
            )
            .where(*conditions)
            .order_by(
                RevisionPlan.updated_at.desc(),
                RevisionPlan.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        ).all()
        plans = [
            RevisionPlanSummaryResult(
                plan_id=plan.id,
                subject_id=plan.subject_id,
                title=plan.title,
                start_date=plan.start_date,
                end_date=plan.end_date,
                target_date=plan.target_date,
                status=plan.status,
                total_tasks=int(row_total or 0),
                pending_tasks=int(row_pending or 0),
                completed_tasks=int(row_completed or 0),
                created_at=plan.created_at,
                updated_at=plan.updated_at,
            )
            for plan, row_total, row_pending, row_completed in rows
        ]
        return plans, total
    except (RevisionPlannerRequestError, RevisionPlannerScopeNotFound):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RevisionPlannerPersistenceError from None


def get_revision_plan(
    db: Session,
    user_id: UUID,
    plan_id: UUID,
) -> RevisionPlanResult:
    """Read one owned plan and ordered tasks without modifying data."""

    try:
        plan = db.scalar(
            select(RevisionPlan).where(
                RevisionPlan.id == plan_id,
                RevisionPlan.user_id == user_id,
            )
        )
        if plan is None:
            raise RevisionPlanNotFound
        tasks = list(
            db.scalars(
                select(RevisionTask)
                .where(RevisionTask.revision_plan_id == plan.id)
                .order_by(
                    RevisionTask.position.asc(),
                    RevisionTask.id.asc(),
                )
            )
        )
        return _build_result(db, user_id, plan, tasks, 0)
    except RevisionPlanNotFound:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RevisionPlannerPersistenceError from None


def update_revision_task_status(
    db: Session,
    user_id: UUID,
    task_id: UUID,
    status: str,
    *,
    now: datetime | None = None,
) -> RevisionTaskResult:
    """Update only task completion status for an owned plan task."""

    if status not in VALID_TASK_STATUSES:
        raise RevisionPlannerRequestError
    current_time = _normalize_utc(now)
    try:
        task = db.scalar(
            select(RevisionTask)
            .join(
                RevisionPlan,
                RevisionTask.revision_plan_id == RevisionPlan.id,
            )
            .where(
                RevisionTask.id == task_id,
                RevisionPlan.user_id == user_id,
            )
            .with_for_update()
        )
        if task is None:
            raise RevisionTaskNotFound
        changed = False
        if status == TASK_STATUS_COMPLETED:
            if (
                task.status != TASK_STATUS_COMPLETED
                or task.completed_at is None
            ):
                task.status = TASK_STATUS_COMPLETED
                task.completed_at = current_time
                changed = True
        else:
            if task.status != status or task.completed_at is not None:
                task.status = status
                task.completed_at = None
                changed = True
        if changed:
            task.updated_at = current_time
            db.flush()
        plan = db.get(RevisionPlan, task.revision_plan_id)
        if plan is None:
            raise RevisionTaskNotFound
        result = _build_result(db, user_id, plan, [task], 0).tasks[0]
        if changed:
            db.commit()
        else:
            db.rollback()
        return result
    except (RevisionPlannerRequestError, RevisionTaskNotFound):
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RevisionPlannerPersistenceError from None
