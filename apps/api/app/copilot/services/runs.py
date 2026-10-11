from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentRun, ConfirmationGrant, Conversation, ConversationTurn, MemoryProposal, ToolCall
from app.copilot.domain import (
    AgentRunState,
    ConversationStatus,
    ExecutionStatus,
    MemoryProposalStatus,
    TERMINAL_RUN_STATES,
    validate_run_transition,
)
from app.copilot.errors import ActiveRunError, CopilotNotFoundError, InvalidRunStateError
from app.copilot.services.events import append_event
from app.db.models import DEFAULT_PROFILE_ID


def get_run(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    for_update: bool = False,
) -> AgentRun:
    statement = select(AgentRun).where(
        AgentRun.id == run_id,
        AgentRun.profile_id == profile_id,
    )
    if for_update:
        statement = statement.with_for_update()
    run = session.scalar(statement)
    if run is None:
        raise CopilotNotFoundError("未找到该 AgentRun。")
    return run


def transition_run(
    session: Session,
    run_id: UUID,
    target: AgentRunState,
    *,
    event_type: str | None = None,
    changes: dict | None = None,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> AgentRun:
    run = get_run(session, run_id, profile_id=profile_id, for_update=True)
    try:
        validate_run_transition(run.state, target)
    except ValueError as exc:
        raise InvalidRunStateError(str(exc)) from exc
    for field, value in (changes or {}).items():
        setattr(run, field, value)
    run.state = target
    run.updated_at = datetime.now(UTC)
    if target in TERMINAL_RUN_STATES:
        run.completed_at = run.updated_at
        usage = dict(run.usage_json or {})
        usage["e2e_latency_ms"] = max(
            0,
            round((run.completed_at - run.created_at).total_seconds() * 1000),
        )
        run.usage_json = usage
    if target in TERMINAL_RUN_STATES or target == AgentRunState.AWAITING_USER:
        run.lease_owner = None
        run.lease_expires_at = None
    append_event(
        session,
        profile_id=profile_id,
        conversation_id=run.conversation_id,
        agent_run_id=run.id,
        event_type=event_type or f"run.{target.value}",
        payload={"state": target.value, "current_step_key": run.current_step_key},
    )
    return run


def merge_run_usage(run: AgentRun, values: dict) -> None:
    """Merge descriptive run fields without erasing accumulated telemetry."""

    run.usage_json = {**(run.usage_json or {}), **values}


def add_tool_usage(run: AgentRun, usage: dict, *, tool_latency_ms: int) -> None:
    """Accumulate cost/latency counters from one ToolCall into its AgentRun."""

    current = dict(run.usage_json or {})
    for key in (
        "model_calls",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "provider_latency_ms",
    ):
        current[key] = int(current.get(key, 0) or 0) + int(usage.get(key, 0) or 0)
    current["tool_calls"] = int(current.get("tool_calls", 0) or 0) + 1
    current["tool_latency_ms"] = int(current.get("tool_latency_ms", 0) or 0) + max(
        0, tool_latency_ms
    )
    current["provider_calls_detail"] = [
        *(current.get("provider_calls_detail") or []),
        *(usage.get("provider_calls") or []),
    ]
    run.usage_json = current


def add_provider_usage(run: AgentRun, provider_calls: list[dict]) -> None:
    """Accumulate model calls made outside ToolExecutor, such as Evidence Guard."""

    current = dict(run.usage_json or {})
    current["model_calls"] = int(current.get("model_calls", 0) or 0) + len(provider_calls)
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        current[key] = int(current.get(key, 0) or 0) + sum(
            int(call.get(key, 0) or 0) for call in provider_calls
        )
    current["provider_latency_ms"] = int(
        current.get("provider_latency_ms", 0) or 0
    ) + sum(int(call.get("latency_ms", 0) or 0) for call in provider_calls)
    current["provider_calls_detail"] = [
        *(current.get("provider_calls_detail") or []),
        *provider_calls,
    ]
    run.usage_json = current


def cancel_run(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> AgentRun:
    run = get_run(session, run_id, profile_id=profile_id, for_update=True)
    if run.state in TERMINAL_RUN_STATES:
        return run
    now = datetime.now(UTC)
    proposals = list(session.scalars(select(MemoryProposal).where(
        MemoryProposal.agent_run_id == run.id,
        MemoryProposal.profile_id == profile_id,
        MemoryProposal.status == MemoryProposalStatus.PENDING_CONFIRMATION,
    )))
    for proposal in proposals:
        proposal.status = MemoryProposalStatus.CANCELLED
        proposal.decided_at = now
        for grant in session.scalars(select(ConfirmationGrant).where(
            ConfirmationGrant.proposal_id == proposal.id,
            ConfirmationGrant.consumed_at.is_(None),
            ConfirmationGrant.revoked_at.is_(None),
        )):
            grant.revoked_at = now
    return transition_run(
        session,
        run.id,
        AgentRunState.CANCELLED,
        event_type="run.cancelled",
        profile_id=profile_id,
    )


def retry_run(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> AgentRun:
    """Create a fresh, auditable run for the same user turn.

    A retry never mutates or resumes the old trace. This avoids duplicate steps and
    keeps the original provider failure available for diagnosis.
    """
    source = get_run(session, run_id, profile_id=profile_id, for_update=True)
    if source.state not in TERMINAL_RUN_STATES:
        raise InvalidRunStateError("只有已经结束的任务可以重试。")
    conversation = session.scalar(
        select(Conversation).where(
            Conversation.id == source.conversation_id,
            Conversation.profile_id == profile_id,
        ).with_for_update()
    )
    if conversation is None or conversation.status != ConversationStatus.ACTIVE:
        raise InvalidRunStateError("当前会话不可重试。")
    active = session.scalar(
        select(AgentRun.id).where(
            AgentRun.profile_id == profile_id,
            AgentRun.conversation_id == source.conversation_id,
            AgentRun.state.not_in(TERMINAL_RUN_STATES),
        )
    )
    if active is not None:
        raise ActiveRunError("当前会话已有进行中的任务。")
    failed_calls = list(
        session.scalars(
            select(ToolCall).where(
                ToolCall.agent_run_id == source.id,
                ToolCall.profile_id == profile_id,
                ToolCall.status == ExecutionStatus.FAILED,
            )
        )
    )
    retryable = any(
        bool(((call.output_json_redacted or {}).get("error") or {}).get("retryable"))
        for call in failed_calls
    )
    if not retryable and source.state != AgentRunState.FAILED:
        raise InvalidRunStateError("这次任务没有可重试的临时错误。")

    retry = AgentRun(
        id=uuid4(),
        profile_id=profile_id,
        conversation_id=source.conversation_id,
        trigger_turn_id=source.trigger_turn_id,
        retry_of_run_id=source.id,
        state=AgentRunState.CREATED,
        goal_json=source.goal_json,
        plan_json={},
        budget_json=source.budget_json,
        usage_json={},
        input_revision_snapshot_json=source.input_revision_snapshot_json,
        idempotency_key=f"retry:{source.id}:{uuid4()}",
        request_hash=source.request_hash,
    )
    session.add(retry)
    session.flush()
    trigger = session.get(ConversationTurn, source.trigger_turn_id)
    if trigger is not None:
        trigger.agent_run_id = retry.id
    append_event(
        session,
        profile_id=profile_id,
        conversation_id=retry.conversation_id,
        agent_run_id=retry.id,
        event_type="run.retried",
        payload={"state": retry.state.value, "retry_of_run_id": str(source.id)},
    )
    return retry


def acquire_run_lease(
    session: Session,
    run_id: UUID,
    *,
    owner: str,
    ttl_seconds: int = 60,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> AgentRun | None:
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=ttl_seconds)
    acquired_id = session.scalar(
        update(AgentRun)
        .where(
            AgentRun.id == run_id,
            AgentRun.profile_id == profile_id,
            AgentRun.state.not_in(TERMINAL_RUN_STATES),
            or_(
                AgentRun.lease_owner.is_(None),
                AgentRun.lease_owner == owner,
                AgentRun.lease_expires_at < now,
            ),
        )
        .values(
            lease_owner=owner,
            lease_expires_at=expires_at,
            attempt_count=AgentRun.attempt_count + 1,
            updated_at=now,
        )
        .returning(AgentRun.id)
    )
    if acquired_id is None:
        return None
    return get_run(session, acquired_id, profile_id=profile_id)


def release_run_lease(
    session: Session,
    run_id: UUID,
    *,
    owner: str,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> bool:
    released_id = session.scalar(
        update(AgentRun)
        .where(
            AgentRun.id == run_id,
            AgentRun.profile_id == profile_id,
            AgentRun.lease_owner == owner,
        )
        .values(lease_owner=None, lease_expires_at=None, updated_at=datetime.now(UTC))
        .returning(AgentRun.id)
    )
    return released_id is not None
