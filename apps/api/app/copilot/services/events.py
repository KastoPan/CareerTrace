from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentEvent, Conversation


def append_event(
    session: Session,
    *,
    profile_id: UUID,
    conversation_id: UUID,
    event_type: str,
    payload: dict,
    agent_run_id: UUID | None = None,
) -> AgentEvent:
    session.execute(
        select(Conversation.id)
        .where(
            Conversation.id == conversation_id,
            Conversation.profile_id == profile_id,
        )
        .with_for_update()
    ).scalar_one()
    last_sequence = session.execute(
        select(func.coalesce(func.max(AgentEvent.sequence_no), 0)).where(
            AgentEvent.conversation_id == conversation_id
        )
    ).scalar_one()
    event = AgentEvent(
        id=uuid4(),
        profile_id=profile_id,
        conversation_id=conversation_id,
        agent_run_id=agent_run_id,
        sequence_no=last_sequence + 1,
        event_type=event_type,
        payload_json_redacted=payload,
    )
    session.add(event)
    session.flush()
    return event


def list_events(
    session: Session,
    *,
    profile_id: UUID,
    conversation_id: UUID,
    after_sequence: int = 0,
    limit: int = 100,
) -> list[AgentEvent]:
    return list(
        session.scalars(
            select(AgentEvent)
            .where(
                AgentEvent.profile_id == profile_id,
                AgentEvent.conversation_id == conversation_id,
                AgentEvent.sequence_no > after_sequence,
            )
            .order_by(AgentEvent.sequence_no)
            .limit(limit)
        )
    )
