from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentRun, AgentRunResumption, Conversation, ConversationTurn
from app.copilot.domain import (
    AgentRunState,
    ConversationFocusType,
    ConversationStatus,
    TurnDeliveryStatus,
    TurnRole,
)
from app.copilot.errors import (
    ActiveRunError,
    ConversationUnavailableError,
    CopilotNotFoundError,
    IdempotencyConflictError,
    StaleRevisionError,
)
from app.copilot.hashing import payload_hash
from app.copilot.services.events import append_event
from app.copilot.services.runs import transition_run
from app.db.models import DEFAULT_PROFILE_ID


ACTIVE_RUN_STATES = tuple(
    state
    for state in AgentRunState
    if state
    not in {AgentRunState.COMPLETED, AgentRunState.FAILED, AgentRunState.CANCELLED}
)


def _default_title(focus_type: ConversationFocusType) -> str:
    return {
        ConversationFocusType.RESUME_TARGET: "简历定点修改",
        ConversationFocusType.ANALYSIS: "岗位分析协作",
        ConversationFocusType.MATCH: "岗位匹配讨论",
        ConversationFocusType.SUGGESTION: "建议优化",
    }.get(focus_type, "新的 Career Copilot 对话")


def _focus_ref_id(focus_type: ConversationFocusType, context: dict) -> UUID | None:
    key = {
        ConversationFocusType.RESUME_TARGET: "target_material_version_id",
        ConversationFocusType.ANALYSIS: "analysis_id",
        ConversationFocusType.MATCH: "match_id",
        ConversationFocusType.SUGGESTION: "suggestion_id",
    }.get(focus_type)
    if key is None or not context.get(key):
        return None
    try:
        return UUID(str(context[key]))
    except ValueError:
        return None


def create_conversation(
    session: Session,
    *,
    title: str | None,
    entrypoint: ConversationFocusType,
    context: dict,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> Conversation:
    conversation = Conversation(
        id=uuid4(),
        profile_id=profile_id,
        title=title or _default_title(entrypoint),
        status=ConversationStatus.ACTIVE,
        focus_type=entrypoint,
        focus_ref_id=_focus_ref_id(entrypoint, context),
        focus_snapshot_json=context,
        revision=1,
    )
    session.add(conversation)
    session.flush()
    append_event(
        session,
        profile_id=profile_id,
        conversation_id=conversation.id,
        event_type="conversation.created",
        payload={"focus_type": entrypoint.value, "revision": conversation.revision},
    )
    return conversation


def get_conversation(
    session: Session,
    conversation_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    for_update: bool = False,
) -> Conversation:
    statement = select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.profile_id == profile_id,
    )
    if for_update:
        statement = statement.with_for_update()
    conversation = session.scalar(statement)
    if conversation is None:
        raise CopilotNotFoundError("未找到该 Copilot 会话。")
    return conversation


def list_conversations(
    session: Session,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    cursor: UUID | None = None,
    limit: int = 30,
) -> tuple[list[Conversation], UUID | None]:
    statement = select(Conversation).where(
        Conversation.profile_id == profile_id,
        Conversation.status != ConversationStatus.DELETING,
    )
    if cursor is not None:
        anchor = get_conversation(session, cursor, profile_id=profile_id)
        statement = statement.where(
            or_(
                Conversation.updated_at < anchor.updated_at,
                and_(
                    Conversation.updated_at == anchor.updated_at,
                    Conversation.id < anchor.id,
                ),
            )
        )
    items = list(
        session.scalars(
            statement.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(
                limit + 1
            )
        )
    )
    next_cursor = items[limit - 1].id if len(items) > limit else None
    return items[:limit], next_cursor


def update_conversation(
    session: Session,
    conversation_id: UUID,
    *,
    changes: dict,
    expected_revision: int | None,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> Conversation:
    conversation = get_conversation(
        session, conversation_id, profile_id=profile_id, for_update=True
    )
    if expected_revision is not None and conversation.revision != expected_revision:
        raise StaleRevisionError("会话已被更新，请刷新后重试。")
    if conversation.status == ConversationStatus.DELETING:
        raise ConversationUnavailableError("该会话正在清理，不能继续修改。")

    for field, value in changes.items():
        if field == "focus_snapshot":
            conversation.focus_snapshot_json = value or {}
        else:
            setattr(conversation, field, value)
    if "status" in changes:
        conversation.archived_at = (
            datetime.now(UTC)
            if changes["status"] == ConversationStatus.ARCHIVED
            else None
        )
    conversation.revision += 1
    conversation.updated_at = datetime.now(UTC)
    append_event(
        session,
        profile_id=profile_id,
        conversation_id=conversation.id,
        event_type="conversation.updated",
        payload={"revision": conversation.revision, "fields": sorted(changes)},
    )
    return conversation


def mark_conversation_for_deletion(
    session: Session,
    conversation_id: UUID,
    *,
    expected_revision: int | None,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> Conversation:
    return update_conversation(
        session,
        conversation_id,
        changes={"status": ConversationStatus.DELETING},
        expected_revision=expected_revision,
        profile_id=profile_id,
    )


def list_turns(
    session: Session,
    conversation_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    after_sequence: int = 0,
    limit: int = 50,
) -> tuple[list[ConversationTurn], int | None]:
    get_conversation(session, conversation_id, profile_id=profile_id)
    items = list(
        session.scalars(
            select(ConversationTurn)
            .where(
                ConversationTurn.profile_id == profile_id,
                ConversationTurn.conversation_id == conversation_id,
                ConversationTurn.sequence_no > after_sequence,
            )
            .order_by(ConversationTurn.sequence_no)
            .limit(limit + 1)
        )
    )
    next_cursor = items[limit - 1].sequence_no if len(items) > limit else None
    return items[:limit], next_cursor


def create_user_turn_and_run(
    session: Session,
    conversation_id: UUID,
    *,
    content: list[dict],
    reply_to_turn_id: UUID | None,
    client_context: dict,
    idempotency_key: str,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> tuple[ConversationTurn, AgentRun]:
    request_hash = payload_hash(
        {
            "conversation_id": str(conversation_id),
            "content": content,
            "reply_to_turn_id": str(reply_to_turn_id) if reply_to_turn_id else None,
            "client_context": client_context,
        }
    )
    existing = session.scalar(
        select(AgentRun).where(
            AgentRun.profile_id == profile_id,
            AgentRun.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise IdempotencyConflictError("该幂等键已用于不同的请求内容。")
        turn = session.scalar(
            select(ConversationTurn).where(
                ConversationTurn.id == existing.trigger_turn_id,
                ConversationTurn.profile_id == profile_id,
            )
        )
        if turn is None:
            raise CopilotNotFoundError("幂等请求对应的消息不存在。")
        return turn, existing
    resumed = session.scalar(select(AgentRunResumption).where(
        AgentRunResumption.profile_id == profile_id,
        AgentRunResumption.idempotency_key == idempotency_key,
    ))
    if resumed is not None:
        if resumed.request_hash != request_hash:
            raise IdempotencyConflictError("该幂等键已用于不同的恢复请求。")
        return session.get(ConversationTurn, resumed.turn_id), session.get(AgentRun, resumed.agent_run_id)

    conversation = get_conversation(
        session, conversation_id, profile_id=profile_id, for_update=True
    )
    if conversation.status != ConversationStatus.ACTIVE:
        raise ConversationUnavailableError("只有活动会话可以发送新消息。")
    active_run = session.scalar(
        select(AgentRun).where(
            AgentRun.profile_id == profile_id,
            AgentRun.conversation_id == conversation_id,
            AgentRun.state.in_(ACTIVE_RUN_STATES),
        )
    )
    if active_run is not None and active_run.state != AgentRunState.AWAITING_USER:
        raise ActiveRunError("当前会话已有进行中的任务。")
    if reply_to_turn_id is not None:
        reply_exists = session.scalar(
            select(ConversationTurn.id).where(
                ConversationTurn.id == reply_to_turn_id,
                ConversationTurn.profile_id == profile_id,
                ConversationTurn.conversation_id == conversation_id,
            )
        )
        if reply_exists is None:
            raise CopilotNotFoundError("要回复的消息不存在于当前会话。")

    sequence_no = session.execute(
        select(func.coalesce(func.max(ConversationTurn.sequence_no), 0)).where(
            ConversationTurn.conversation_id == conversation_id
        )
    ).scalar_one() + 1
    turn = ConversationTurn(
        id=uuid4(),
        profile_id=profile_id,
        conversation_id=conversation_id,
        sequence_no=sequence_no,
        role=TurnRole.USER,
        content_json=content,
        delivery_status=TurnDeliveryStatus.COMPLETED,
        reply_to_turn_id=reply_to_turn_id,
        source_summary_json={},
    )
    session.add(turn)
    session.flush()

    if active_run is not None:
        turn.agent_run_id = active_run.id
        goal = dict(active_run.goal_json or {})
        goal["resume_turn_id"] = str(turn.id)
        goal["resume_request_hash"] = request_hash
        active_run.goal_json = goal
        active_run.updated_at = datetime.now(UTC)
        session.add(AgentRunResumption(
            id=uuid4(), profile_id=profile_id, agent_run_id=active_run.id,
            turn_id=turn.id, idempotency_key=idempotency_key, request_hash=request_hash,
        ))
        conversation.updated_at = datetime.now(UTC)
        append_event(session, profile_id=profile_id, conversation_id=conversation_id, agent_run_id=active_run.id, event_type="run.resume_requested", payload={"turn_id": str(turn.id), "resume_target_step": active_run.resume_target_step})
        transition_run(session, active_run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "resume_requested"}, profile_id=profile_id)
        return turn, active_run

    run = AgentRun(
        id=uuid4(),
        profile_id=profile_id,
        conversation_id=conversation_id,
        trigger_turn_id=turn.id,
        state=AgentRunState.CREATED,
        goal_json={"client_context": client_context},
        plan_json={},
        budget_json={},
        usage_json={},
        input_revision_snapshot_json={"conversation_revision": conversation.revision},
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    session.add(run)
    session.flush()
    turn.agent_run_id = run.id
    conversation.updated_at = datetime.now(UTC)
    append_event(
        session,
        profile_id=profile_id,
        conversation_id=conversation_id,
        agent_run_id=run.id,
        event_type="run.created",
        payload={"state": run.state.value, "trigger_turn_id": str(turn.id)},
    )
    return turn, run
