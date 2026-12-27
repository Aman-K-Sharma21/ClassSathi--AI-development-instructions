from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import Base, create_database_engine
from app.models import (
    Lecture,
    Subject,
    TutorConversation,
    TutorMessage,
    User,
)


@pytest.fixture
def tutor_engine() -> Generator[Engine, None, None]:
    engine = create_database_engine(
        Settings(database_url="sqlite+pysqlite:///:memory:")
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def create_owner_tree(
    session: Session,
    *,
    email: str | None = None,
) -> tuple[User, Subject, Lecture]:
    user = User(
        email=email or f"{uuid4()}@example.com",
        password_hash="test-hash",
        display_name="Student",
    )
    subject = Subject(name="Biology")
    lecture = Lecture(title="Cell structure")
    user.subjects.append(subject)
    subject.lectures.append(lecture)
    session.add(user)
    session.flush()
    return user, subject, lecture


def assert_integrity_error(engine: Engine, record: object) -> None:
    with Session(engine) as session:
        session.add(record)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_create_tutor_conversation_with_owner_and_lecture(
    tutor_engine: Engine,
) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(
            user=user,
            lecture=lecture,
            title="Cell questions",
        )
        untitled = TutorConversation(user=user, lecture=lecture)

        session.add_all([conversation, untitled])
        session.commit()

        assert conversation.user is user
        assert conversation.lecture is lecture
        assert conversation.title == "Cell questions"
        assert untitled.title is None
        assert conversation.created_at.utcoffset() == timedelta(0)
        assert conversation.updated_at.utcoffset() == timedelta(0)
        assert conversation in user.tutor_conversations
        assert untitled in user.tutor_conversations
        assert conversation in lecture.tutor_conversations
        assert session.scalar(
            select(func.count()).select_from(TutorConversation)
        ) == 2


def test_create_user_and_assistant_messages_with_relationships(
    tutor_engine: Engine,
) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(user=user, lecture=lecture)
        user_message = TutorMessage(
            role="user",
            content="What is a cell?",
        )
        assistant_message = TutorMessage(
            role="assistant",
            content="A cell is the basic unit of life.",
        )
        conversation.messages.extend([user_message, assistant_message])
        session.add(conversation)
        session.commit()

        assert user_message.conversation is conversation
        assert assistant_message.conversation is conversation
        assert conversation.messages == [user_message, assistant_message]
        assert user_message.role == "user"
        assert assistant_message.role == "assistant"
        assert user_message.created_at.utcoffset() == timedelta(0)
        assert assistant_message.created_at.utcoffset() == timedelta(0)


def test_message_source_refs_default_and_json_persistence(
    tutor_engine: Engine,
) -> None:
    source_refs = [
        {
            "lecture_id": "627b3195-ec09-4c7a-8dcb-899422968b6d",
            "start_seconds": 0.0,
            "end_seconds": 2.0,
        }
    ]
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(user=user, lecture=lecture)
        default_message = TutorMessage(role="user", content="Question")
        sourced_message = TutorMessage(
            role="assistant",
            content="Grounded answer",
            source_refs=source_refs,
        )
        conversation.messages.extend([default_message, sourced_message])
        session.add(conversation)
        session.commit()
        session.refresh(default_message)
        session.refresh(sourced_message)

        assert default_message.source_refs == []
        assert sourced_message.source_refs == source_refs


def test_invalid_message_role_is_rejected(tutor_engine: Engine) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(user=user, lecture=lecture)
        session.add(conversation)
        session.commit()
        conversation_id = conversation.id

    assert_integrity_error(
        tutor_engine,
        TutorMessage(
            conversation_id=conversation_id,
            role="system",
            content="Invalid role",
        ),
    )
    assert_integrity_error(
        tutor_engine,
        TutorMessage(
            conversation_id=conversation_id,
            role="",
            content="Blank role",
        ),
    )
    with Session(tutor_engine) as session:
        assert session.scalar(
            select(func.count()).select_from(TutorMessage)
        ) == 0


def test_foreign_keys_reject_missing_tutor_parents(tutor_engine: Engine) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        session.commit()
        user_id = user.id
        lecture_id = lecture.id

    assert_integrity_error(
        tutor_engine,
        TutorConversation(user_id=uuid4(), lecture_id=lecture_id),
    )
    assert_integrity_error(
        tutor_engine,
        TutorConversation(user_id=user_id, lecture_id=uuid4()),
    )
    assert_integrity_error(
        tutor_engine,
        TutorMessage(
            conversation_id=uuid4(),
            role="user",
            content="Orphan message",
        ),
    )


def test_messages_are_retrieved_in_chronological_order(tutor_engine: Engine) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(user=user, lecture=lecture)
        session.add(conversation)
        session.flush()
        base = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        later = TutorMessage(
            role="assistant",
            content="Later answer",
            created_at=base + timedelta(seconds=2),
        )
        earlier = TutorMessage(
            role="user",
            content="Earlier question",
            created_at=base,
        )
        middle = TutorMessage(
            role="assistant",
            content="Middle answer",
            created_at=base + timedelta(seconds=1),
        )
        conversation.messages.extend([later, earlier, middle])
        session.commit()
        conversation_id = conversation.id

    with Session(tutor_engine) as session:
        ordered = list(
            session.scalars(
                select(TutorMessage)
                .where(TutorMessage.conversation_id == conversation_id)
                .order_by(TutorMessage.created_at.asc(), TutorMessage.id.asc())
            )
        )
        assert [message.content for message in ordered] == [
            "Earlier question",
            "Middle answer",
            "Later answer",
        ]


def test_conversations_are_isolated_between_users(tutor_engine: Engine) -> None:
    with Session(tutor_engine) as session:
        first_user, _, first_lecture = create_owner_tree(
            session,
            email="first@example.edu",
        )
        second_user, _, second_lecture = create_owner_tree(
            session,
            email="second@example.edu",
        )
        first_conversation = TutorConversation(
            user=first_user,
            lecture=first_lecture,
            title="First conversation",
        )
        first_conversation.messages.append(
            TutorMessage(role="user", content="First user question")
        )
        second_conversation = TutorConversation(
            user=second_user,
            lecture=second_lecture,
            title="Second conversation",
        )
        second_conversation.messages.append(
            TutorMessage(role="user", content="Second user question")
        )
        session.add_all([first_conversation, second_conversation])
        session.commit()
        first_user_id = first_user.id
        second_user_id = second_user.id
        first_conversation_id = first_conversation.id
        second_conversation_id = second_conversation.id

        assert "user_id" not in TutorMessage.__table__.columns
        assert "user_id" in TutorConversation.__table__.columns

    with Session(tutor_engine) as session:
        first_conversations = list(
            session.scalars(
                select(TutorConversation).where(
                    TutorConversation.user_id == first_user_id
                )
            )
        )
        assert [item.id for item in first_conversations] == [
            first_conversation_id
        ]
        assert second_conversation_id not in [
            item.id for item in first_conversations
        ]
        first_messages = list(
            session.scalars(
                select(TutorMessage)
                .join(
                    TutorConversation,
                    TutorConversation.id == TutorMessage.conversation_id,
                )
                .where(TutorConversation.user_id == first_user_id)
            )
        )
        assert [message.content for message in first_messages] == [
            "First user question"
        ]
        second_conversations = list(
            session.scalars(
                select(TutorConversation).where(
                    TutorConversation.user_id == second_user_id
                )
            )
        )
        assert [item.id for item in second_conversations] == [
            second_conversation_id
        ]


def test_deleting_owner_or_lecture_cascades_conversations_and_messages(
    tutor_engine: Engine,
) -> None:
    with Session(tutor_engine) as session:
        user, _, lecture = create_owner_tree(session)
        conversation = TutorConversation(user=user, lecture=lecture)
        conversation.messages.append(
            TutorMessage(role="user", content="Question")
        )
        other_lecture = Lecture(title="Other lecture", subject=lecture.subject)
        other_conversation = TutorConversation(user=user, lecture=other_lecture)
        other_conversation.messages.append(
            TutorMessage(role="assistant", content="Other answer")
        )
        session.add_all([conversation, other_conversation])
        session.commit()
        user_id = user.id
        lecture_id = lecture.id

        session.delete(lecture)
        session.flush()
        session.expire_all()

        assert session.scalar(
            select(func.count()).select_from(TutorConversation)
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(TutorMessage)
        ) == 1
        assert session.get(User, user_id) is not None
        assert session.get(Lecture, lecture_id) is None

        owner = session.get(User, user_id)
        assert owner is not None
        session.delete(owner)
        session.flush()
        session.expire_all()

        assert session.scalar(
            select(func.count()).select_from(TutorConversation)
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(TutorMessage)
        ) == 0
