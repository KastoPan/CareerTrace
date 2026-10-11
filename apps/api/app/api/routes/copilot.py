import asyncio
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.db_models import ConversationTurn
from app.copilot.domain import AgentRunState, TurnRole
from app.copilot.errors import InvalidInputError
from app.copilot.orchestrator.tasks import execute_c1_run, execute_mock_run
from app.copilot.services.conversations import (
    create_conversation,
    create_user_turn_and_run,
    get_conversation,
    list_conversations,
    list_turns,
    mark_conversation_for_deletion,
    update_conversation,
)
from app.copilot.services.events import list_events
from app.copilot.services.runs import cancel_run, get_run, retry_run, transition_run
from app.copilot.services.memory import (
    MemoryProposalError,
    cancel_memory_proposal,
    edit_memory_proposal,
    get_memory_proposal,
    ignore_memory_proposal,
    issue_confirmation_grant,
    list_memory_proposals,
    proposal_payload_hash,
    validate_confirmation_token,
)
from app.copilot.services.plans import (
    compare_resume_versions,
    decide_plan_item,
    get_suggestion_plan,
    list_resume_versions,
    list_conversation_plans,
    revise_plan_priorities,
    serialize_suggestion_plan,
)
from app.copilot.services.trace import (
    list_context_packages,
    list_guard_reports,
    list_run_steps,
)
from app.api.deps import get_session
from app.core.config import settings
from app.db.models import DEFAULT_PROFILE_ID, Suggestion
from app.db.session import SessionLocal
from app.schemas.copilot import (
    AgentEventResponse,
    AgentRunResponse,
    AgentStepResponse,
    ConversationCreate,
    ConversationPage,
    ConversationResponse,
    ConversationUpdate,
    ContextPackageSummary,
    GuardClaimResponse,
    GuardClaimSourceResponse,
    GuardReportResponse,
    ConfirmationGrantRequest,
    ConfirmationGrantResponse,
    MemoryProposalDecision,
    MemoryProposalResponse,
    MemoryProposalUpdate,
    SuggestionPlanResponse,
    SuggestionPlanItemDecisionRequest,
    SuggestionPlanPriorityRevisionRequest,
    ResumeVersionSummaryResponse,
    ResumeVersionComparisonRequest,
    ResumeVersionComparisonResponse,
    ToolCallSummary,
    TurnAcceptedResponse,
    TurnCreate,
    TurnPage,
    TurnResponse,
)

router = APIRouter(prefix="/copilot")


def _memory_error(exc: MemoryProposalError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _parse_if_match(value: str | None) -> int | None:
    if value is None:
        return None
    normalized = value.strip().removeprefix("W/").strip('"')
    try:
        return int(normalized)
    except ValueError as exc:
        raise InvalidInputError("If-Match 必须是整数 revision。") from exc


@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation_route(
    payload: ConversationCreate,
    session: Annotated[Session, Depends(get_session)],
) -> ConversationResponse:
    conversation = create_conversation(session, **payload.model_dump())
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations", response_model=ConversationPage)
def list_conversations_route(
    session: Annotated[Session, Depends(get_session)],
    cursor: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> ConversationPage:
    items, next_cursor = list_conversations(session, cursor=cursor, limit=limit)
    return ConversationPage(
        items=[ConversationResponse.model_validate(item) for item in items],
        next_cursor=next_cursor,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
def get_conversation_route(
    conversation_id: UUID,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> ConversationResponse:
    conversation = get_conversation(session, conversation_id)
    response.headers["ETag"] = f'"{conversation.revision}"'
    return ConversationResponse.model_validate(conversation)


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse)
def update_conversation_route(
    conversation_id: UUID,
    payload: ConversationUpdate,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> ConversationResponse:
    conversation = update_conversation(
        session,
        conversation_id,
        changes=payload.model_dump(exclude_unset=True),
        expected_revision=_parse_if_match(if_match),
    )
    response.headers["ETag"] = f'"{conversation.revision}"'
    return ConversationResponse.model_validate(conversation)


@router.delete(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def delete_conversation_route(
    conversation_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> ConversationResponse:
    conversation = mark_conversation_for_deletion(
        session,
        conversation_id,
        expected_revision=_parse_if_match(if_match),
    )
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations/{conversation_id}/turns", response_model=TurnPage)
def list_turns_route(
    conversation_id: UUID,
    session: Annotated[Session, Depends(get_session)],
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> TurnPage:
    items, next_cursor = list_turns(
        session,
        conversation_id,
        after_sequence=cursor,
        limit=limit,
    )
    return TurnPage(
        items=[TurnResponse.model_validate(item) for item in items],
        next_cursor=next_cursor,
    )


@router.post(
    "/conversations/{conversation_id}/turns",
    response_model=TurnAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_turn_route(
    conversation_id: UUID,
    payload: TurnCreate,
    background_tasks: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=160)
    ],
) -> TurnAcceptedResponse:
    turn, run = create_user_turn_and_run(
        session,
        conversation_id,
        content=[block.model_dump() for block in payload.content],
        reply_to_turn_id=payload.reply_to_turn_id,
        client_context=payload.client_context,
        idempotency_key=idempotency_key,
    )
    should_execute = run.state in {AgentRunState.CREATED, AgentRunState.AWAITING_USER} or (
        run.state == AgentRunState.PLANNING and bool(run.resume_target_step)
    )
    if settings.copilot_auto_execute_mock and run.state == AgentRunState.CREATED:
        session.commit()
        background_tasks.add_task(execute_mock_run, run.id)
    elif should_execute:
        session.commit()
        background_tasks.add_task(execute_c1_run, run.id)
    return TurnAcceptedResponse(
        turn=TurnResponse.model_validate(turn),
        agent_run=AgentRunResponse.model_validate(run),
    )


@router.get("/conversations/{conversation_id}/memory-proposals", response_model=list[MemoryProposalResponse])
def list_memory_proposals_route(conversation_id: UUID, session: Annotated[Session, Depends(get_session)]):
    return [MemoryProposalResponse.model_validate(item) for item in list_memory_proposals(session, conversation_id)]


@router.patch("/memory-proposals/{proposal_id}", response_model=MemoryProposalResponse)
def edit_memory_proposal_route(proposal_id: UUID, payload: MemoryProposalUpdate, session: Annotated[Session, Depends(get_session)]):
    try:
        current = get_memory_proposal(session, proposal_id, for_update=True)
        if get_run(session, current.agent_run_id).state != AgentRunState.AWAITING_USER:
            raise MemoryProposalError("提案所属 AgentRun 当前不在等待编辑状态。")
        proposal = edit_memory_proposal(session, proposal_id, expected_revision=payload.expected_revision, payload=payload.payload, rationale=payload.rationale)
    except MemoryProposalError as exc:
        raise _memory_error(exc) from exc
    return MemoryProposalResponse.model_validate(proposal)


@router.post("/memory-proposals/{proposal_id}/confirmation-grants", response_model=ConfirmationGrantResponse, status_code=status.HTTP_201_CREATED)
def create_confirmation_grant_route(proposal_id: UUID, payload: ConfirmationGrantRequest, session: Annotated[Session, Depends(get_session)]):
    try:
        proposal = get_memory_proposal(session, proposal_id, for_update=True)
        run = get_run(session, proposal.agent_run_id, for_update=True)
        if run.state != AgentRunState.AWAITING_USER:
            raise MemoryProposalError("提案所属 AgentRun 当前不在等待确认状态。")
        turn_id = UUID(str(proposal.source_turn_ids_json[-1]))
        grant, token = issue_confirmation_grant(session, proposal_id, expected_revision=payload.expected_revision, issued_for_turn_id=turn_id)
    except (MemoryProposalError, ValueError, IndexError) as exc:
        raise _memory_error(MemoryProposalError(str(exc))) from exc
    return ConfirmationGrantResponse(grant_id=grant.id, confirmation_token=token, payload_hash=proposal_payload_hash(proposal), expires_at=grant.expires_at)


@router.post("/memory-proposals/{proposal_id}/confirm", response_model=AgentRunResponse, status_code=status.HTTP_202_ACCEPTED)
def confirm_memory_proposal_route(proposal_id: UUID, payload: MemoryProposalDecision, background_tasks: BackgroundTasks, session: Annotated[Session, Depends(get_session)]):
    if not payload.confirmation_token:
        raise HTTPException(status_code=422, detail="确认操作必须提供一次性 confirmation_token。")
    try:
        proposal, grant = validate_confirmation_token(session, proposal_id, expected_revision=payload.expected_revision, token=payload.confirmation_token)
    except MemoryProposalError as exc:
        raise _memory_error(exc) from exc
    run = get_run(session, proposal.agent_run_id, for_update=True)
    if run.state != AgentRunState.AWAITING_USER:
        raise HTTPException(status_code=409, detail="提案所属 AgentRun 当前不在等待确认状态。")
    goal = dict(run.goal_json or {})
    goal["pending_confirmation"] = {"proposal_id": str(proposal.id), "grant_id": str(grant.id)}
    run.goal_json = goal
    transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "confirmation_requested"})
    session.commit()
    background_tasks.add_task(execute_c1_run, run.id)
    return AgentRunResponse.model_validate(run)


@router.post("/memory-proposals/{proposal_id}/ignore", response_model=AgentRunResponse, status_code=status.HTTP_202_ACCEPTED)
def ignore_memory_proposal_route(proposal_id: UUID, payload: MemoryProposalDecision, background_tasks: BackgroundTasks, session: Annotated[Session, Depends(get_session)]):
    try:
        current = get_memory_proposal(session, proposal_id, for_update=True)
        run = get_run(session, current.agent_run_id, for_update=True)
        if run.state != AgentRunState.AWAITING_USER:
            raise MemoryProposalError("提案所属 AgentRun 当前不在等待决策状态。")
        proposal = ignore_memory_proposal(session, proposal_id, expected_revision=payload.expected_revision)
    except MemoryProposalError as exc:
        raise _memory_error(exc) from exc
    goal = dict(run.goal_json or {})
    goal["pending_proposal_ignored"] = str(proposal.id)
    run.goal_json = goal
    transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "ignore_requested"})
    session.commit()
    background_tasks.add_task(execute_c1_run, run.id)
    return AgentRunResponse.model_validate(run)


@router.post("/memory-proposals/{proposal_id}/cancel", response_model=AgentRunResponse, status_code=status.HTTP_202_ACCEPTED)
def cancel_memory_proposal_route(proposal_id: UUID, payload: MemoryProposalDecision, background_tasks: BackgroundTasks, session: Annotated[Session, Depends(get_session)]):
    try:
        current = get_memory_proposal(session, proposal_id, for_update=True)
        run = get_run(session, current.agent_run_id, for_update=True)
        if run.state != AgentRunState.AWAITING_USER:
            raise MemoryProposalError("提案所属 AgentRun 当前不在等待决策状态。")
        proposal = cancel_memory_proposal(session, proposal_id, expected_revision=payload.expected_revision)
    except MemoryProposalError as exc:
        raise _memory_error(exc) from exc
    goal = dict(run.goal_json or {})
    goal["pending_proposal_cancelled"] = str(proposal.id)
    run.goal_json = goal
    transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "cancel_requested"})
    session.commit()
    background_tasks.add_task(execute_c1_run, run.id)
    return AgentRunResponse.model_validate(run)


@router.get(
    "/conversations/{conversation_id}/suggestion-plans",
    response_model=list[SuggestionPlanResponse],
)
def list_suggestion_plans_route(
    conversation_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> list[SuggestionPlanResponse]:
    get_conversation(session, conversation_id)
    return [
        SuggestionPlanResponse.model_validate(serialize_suggestion_plan(session, plan))
        for plan in list_conversation_plans(session, conversation_id)
    ]


@router.get("/suggestion-plans/{plan_id}", response_model=SuggestionPlanResponse)
def get_suggestion_plan_route(
    plan_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> SuggestionPlanResponse:
    return SuggestionPlanResponse.model_validate(
        serialize_suggestion_plan(session, get_suggestion_plan(session, plan_id))
    )


@router.post(
    "/suggestion-plan-items/{item_id}/decisions",
    response_model=SuggestionPlanResponse,
)
def decide_suggestion_plan_item_route(
    item_id: UUID,
    payload: SuggestionPlanItemDecisionRequest,
    session: Annotated[Session, Depends(get_session)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8)],
) -> SuggestionPlanResponse:
    item = decide_plan_item(
        session,
        item_id,
        action=payload.action,
        expected_revision=payload.expected_revision,
        note=payload.note,
        idempotency_key=idempotency_key,
    )
    plan = get_suggestion_plan(session, item.suggestion_plan_id)
    session.commit()
    return SuggestionPlanResponse.model_validate(serialize_suggestion_plan(session, plan))


@router.post(
    "/suggestion-plans/{plan_id}/priority-revisions",
    response_model=SuggestionPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
def revise_suggestion_plan_priorities_route(
    plan_id: UUID,
    payload: SuggestionPlanPriorityRevisionRequest,
    session: Annotated[Session, Depends(get_session)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8)],
) -> SuggestionPlanResponse:
    plan = revise_plan_priorities(
        session, plan_id, payload.ordered_item_ids, idempotency_key=idempotency_key
    )
    session.commit()
    return SuggestionPlanResponse.model_validate(serialize_suggestion_plan(session, plan))


@router.get("/resume-versions", response_model=list[ResumeVersionSummaryResponse])
def list_resume_versions_route(
    session: Annotated[Session, Depends(get_session)],
) -> list[ResumeVersionSummaryResponse]:
    return [ResumeVersionSummaryResponse.model_validate(item) for item in list_resume_versions(session)]


@router.post(
    "/resume-version-comparisons",
    response_model=ResumeVersionComparisonResponse,
    status_code=status.HTTP_201_CREATED,
)
def compare_resume_versions_route(
    payload: ResumeVersionComparisonRequest,
    session: Annotated[Session, Depends(get_session)],
) -> ResumeVersionComparisonResponse:
    comparison = compare_resume_versions(
        session,
        payload.left_material_version_id,
        payload.right_material_version_id,
        analysis_id=payload.analysis_id,
    )
    session.commit()
    return ResumeVersionComparisonResponse.model_validate(comparison)


@router.get("/runs/{run_id}", response_model=AgentRunResponse)
def get_run_route(
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> AgentRunResponse:
    return AgentRunResponse.model_validate(get_run(session, run_id))


@router.post("/runs/{run_id}/cancel", response_model=AgentRunResponse)
def cancel_run_route(
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> AgentRunResponse:
    return AgentRunResponse.model_validate(cancel_run(session, run_id))


@router.post("/runs/{run_id}/retry", response_model=AgentRunResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_run_route(
    run_id: UUID,
    background_tasks: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
) -> AgentRunResponse:
    run = retry_run(session, run_id)
    session.commit()
    background_tasks.add_task(
        execute_mock_run if settings.copilot_auto_execute_mock else execute_c1_run,
        run.id,
    )
    return AgentRunResponse.model_validate(run)


@router.get("/runs/{run_id}/steps", response_model=list[AgentStepResponse])
def list_run_steps_route(
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> list[AgentStepResponse]:
    return [
        AgentStepResponse(
            **AgentStepResponse.model_validate(step).model_dump(exclude={"tool_calls"}),
            tool_calls=[
                ToolCallSummary(
                    **ToolCallSummary.model_validate(call).model_dump(
                        exclude={"error_message", "retryable", "usage"}
                    ),
                    error_message=((call.output_json_redacted or {}).get("error") or {}).get("message"),
                    retryable=bool(((call.output_json_redacted or {}).get("error") or {}).get("retryable")),
                    usage=(call.output_json_redacted or {}).get("usage") or {},
                )
                for call in calls
            ],
        )
        for step, calls in list_run_steps(session, run_id)
    ]


@router.get(
    "/runs/{run_id}/context-packages",
    response_model=list[ContextPackageSummary],
)
def list_context_packages_route(
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> list[ContextPackageSummary]:
    return [
        ContextPackageSummary.model_validate(package)
        for package in list_context_packages(session, run_id)
    ]


@router.get("/runs/{run_id}/guard-reports", response_model=list[GuardReportResponse])
def list_guard_reports_route(
    run_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> list[GuardReportResponse]:
    response = []
    for report, claim_rows in list_guard_reports(session, run_id):
        target_text = ""
        if report.target_type == "suggestion" and report.target_ref_id:
            suggestion = session.get(Suggestion, report.target_ref_id)
            target_text = suggestion.proposed_text if suggestion else ""
        elif report.target_type == "answer":
            assistant_turn = session.scalar(
                select(ConversationTurn)
                .where(
                    ConversationTurn.agent_run_id == run_id,
                    ConversationTurn.role == TurnRole.ASSISTANT,
                )
                .order_by(ConversationTurn.sequence_no.desc())
                .limit(1)
            )
            if assistant_turn:
                target_text = "\n".join(
                    block.get("text", "")
                    for block in assistant_turn.content_json
                    if block.get("type") == "text"
                )
        claims = [
            GuardClaimResponse(
                **GuardClaimResponse.model_validate(claim).model_dump(exclude={"sources", "claim_text"}),
                claim_text=(
                    target_text[claim.start_offset:claim.end_offset]
                    if target_text and claim.end_offset <= len(target_text)
                    else None
                ),
                sources=[GuardClaimSourceResponse.model_validate(source) for source in sources],
            )
            for claim, sources in claim_rows
        ]
        response.append(
            GuardReportResponse(
                **GuardReportResponse.model_validate(report).model_dump(exclude={"claims"}),
                claims=claims,
            )
        )
    return response


@router.get("/conversations/{conversation_id}/events")
async def stream_events_route(
    conversation_id: UUID,
    request: Request,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    with SessionLocal() as validation_session:
        get_conversation(validation_session, conversation_id)
    try:
        starting_sequence = int(last_event_id) if last_event_id else 0
    except ValueError as exc:
        raise InvalidInputError("Last-Event-ID 必须是事件 sequence_no。") from exc

    async def event_stream():
        after_sequence = starting_sequence
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            with SessionLocal() as event_session:
                events = list_events(
                    event_session,
                    profile_id=DEFAULT_PROFILE_ID,
                    conversation_id=conversation_id,
                    after_sequence=after_sequence,
                )
                for event in events:
                    body = AgentEventResponse.model_validate(event).model_dump_json()
                    yield f"id: {event.sequence_no}\nevent: {event.event_type}\ndata: {body}\n\n"
                    after_sequence = event.sequence_no
            if not events:
                yield ": heartbeat\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
