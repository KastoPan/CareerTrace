from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.copilot.db_models import AgentRun, MemoryProposal, PreferenceRule
from app.copilot.domain import AgentIntent, AgentRunState, MemoryProposalStatus, MemoryProposalType, ToolPermissionLevel
from app.copilot.services.memory import create_memory_proposal, proposal_payload_hash
from app.copilot.services.events import append_event
from app.copilot.tools.registry import registry
from app.copilot.tools.types import ToolError, ToolExecutionContext, ToolResult, ToolSpec, ToolUsage
from app.db.models import CareerFactType, Profile
from app.services.career_facts import create_clarification_fact


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateMemoryProposalInput(StrictModel):
    proposal_type: MemoryProposalType
    payload: dict[str, Any]
    rationale: str = Field(min_length=1, max_length=4000)
    source_turn_ids: list[UUID] = Field(min_length=1, max_length=20)
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=20)


class MemoryProposalOutput(StrictModel):
    proposal_id: UUID
    proposal_type: MemoryProposalType
    status: MemoryProposalStatus
    revision: int
    payload_hash: str
    expires_at: datetime | None
    result_object_type: str | None = None
    result_object_id: UUID | None = None


class ConfirmProposalInput(StrictModel):
    proposal_id: UUID
    expected_revision: int = Field(ge=1)
    expected_payload_hash: str = Field(min_length=64, max_length=64)


def _output(proposal: MemoryProposal) -> MemoryProposalOutput:
    return MemoryProposalOutput(
        proposal_id=proposal.id, proposal_type=proposal.proposal_type, status=proposal.status,
        revision=proposal.revision, payload_hash=proposal_payload_hash(proposal),
        expires_at=proposal.expires_at, result_object_type=proposal.result_object_type,
        result_object_id=proposal.result_object_id,
    )


def _create(ctx: ToolExecutionContext, args: CreateMemoryProposalInput) -> ToolResult[MemoryProposalOutput]:
    proposal = create_memory_proposal(
        ctx.session, conversation_id=ctx.session.get(AgentRun, ctx.agent_run_id).conversation_id,
        agent_run_id=ctx.agent_run_id, proposal_type=args.proposal_type,
        payload=args.payload, rationale=args.rationale, source_turn_ids=args.source_turn_ids,
        evidence_ids=args.evidence_ids, profile_id=ctx.profile_id,
    )
    return ToolResult.success(version="v1", data=_output(proposal), source_refs=[{"type": "memory_proposal", "id": str(proposal.id)}], usage=ToolUsage(items=1))


def _load_for_confirm(ctx: ToolExecutionContext, args: ConfirmProposalInput, expected_type: MemoryProposalType) -> tuple[MemoryProposal | None, ToolResult | None]:
    proposal = ctx.session.get(MemoryProposal, args.proposal_id)
    if proposal is None or proposal.profile_id != ctx.profile_id:
        return None, ToolResult.failure(version="v1", error=ToolError(code="NOT_FOUND", message="未找到记忆提案。"))
    if proposal.proposal_type != expected_type or proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION:
        return None, ToolResult.failure(version="v1", error=ToolError(code="PROPOSAL_NOT_CONFIRMABLE", message="提案类型或状态不允许确认。"))
    if proposal.revision != args.expected_revision or proposal_payload_hash(proposal) != args.expected_payload_hash:
        return None, ToolResult.failure(version="v1", error=ToolError(code="STALE_PROPOSAL", message="提案内容已变化，请重新确认。"))
    return proposal, None


def _confirm_fact(ctx: ToolExecutionContext, args: ConfirmProposalInput) -> ToolResult[MemoryProposalOutput]:
    proposal, error = _load_for_confirm(ctx, args, MemoryProposalType.CAREER_FACT)
    if error:
        return error
    payload = proposal.payload_json
    try:
        fact_type = CareerFactType(payload.get("fact_type", "project"))
    except ValueError:
        fact_type = CareerFactType.OTHER
    fact = create_clarification_fact(ctx.session, fact_type=fact_type, statement=str(payload["statement"]), attributes_json=payload.get("attributes", {}), links=[])
    profile = ctx.session.get(Profile, ctx.profile_id)
    if profile:
        profile.corpus_revision += 1
    proposal.status = MemoryProposalStatus.EDITED_CONFIRMED if proposal.revision > 1 else MemoryProposalStatus.CONFIRMED
    proposal.result_object_type = "career_fact"
    proposal.result_object_id = fact.id
    proposal.decided_at = datetime.now(UTC)
    append_event(ctx.session, profile_id=ctx.profile_id, conversation_id=proposal.conversation_id, agent_run_id=ctx.agent_run_id, event_type="memory.proposal_confirmed", payload={"proposal_id": str(proposal.id), "result_object_type": "career_fact", "result_object_id": str(fact.id), "corpus_revision": profile.corpus_revision if profile else None})
    return ToolResult.success(version="v1", data=_output(proposal), source_refs=[{"type": "career_fact", "id": str(fact.id)}], usage=ToolUsage(items=1))


def _confirm_preference(ctx: ToolExecutionContext, args: ConfirmProposalInput) -> ToolResult[MemoryProposalOutput]:
    proposal, error = _load_for_confirm(ctx, args, MemoryProposalType.PREFERENCE_RULE)
    if error:
        return error
    payload = proposal.payload_json
    rule = PreferenceRule(id=uuid4(), profile_id=ctx.profile_id, rule_text=str(payload["rule_text"]), scope_json=payload.get("scope", {}), source_proposal_id=proposal.id)
    ctx.session.add(rule)
    profile = ctx.session.get(Profile, ctx.profile_id)
    if profile:
        profile.preference_revision += 1
    proposal.status = MemoryProposalStatus.EDITED_CONFIRMED if proposal.revision > 1 else MemoryProposalStatus.CONFIRMED
    proposal.result_object_type = "preference_rule"
    proposal.result_object_id = rule.id
    proposal.decided_at = datetime.now(UTC)
    append_event(ctx.session, profile_id=ctx.profile_id, conversation_id=proposal.conversation_id, agent_run_id=ctx.agent_run_id, event_type="memory.proposal_confirmed", payload={"proposal_id": str(proposal.id), "result_object_type": "preference_rule", "result_object_id": str(rule.id), "preference_revision": profile.preference_revision if profile else None})
    return ToolResult.success(version="v1", data=_output(proposal), source_refs=[{"type": "preference_rule", "id": str(rule.id)}], usage=ToolUsage(items=1))


INTENTS = frozenset({AgentIntent.SUGGESTION_COLLABORATION})


def _register(spec: ToolSpec) -> None:
    try:
        registry.register(spec)
    except ValueError:
        pass


_register(ToolSpec(name="create_memory_proposal", version="v1", description="创建待用户确认的职业事实或偏好提案。", input_model=CreateMemoryProposalInput, output_model=MemoryProposalOutput, permission_level=ToolPermissionLevel.PROPOSE, allowed_intents=INTENTS, allowed_run_states=frozenset({AgentRunState.EXECUTING}), side_effect=True, idempotency_required=True, handler=_create))
_register(ToolSpec(name="confirm_fact_proposal", version="v1", description="使用一次性确认授权写入澄清事实。", input_model=ConfirmProposalInput, output_model=MemoryProposalOutput, permission_level=ToolPermissionLevel.COMMIT, allowed_intents=INTENTS, allowed_run_states=frozenset({AgentRunState.EXECUTING}), side_effect=True, idempotency_required=True, confirmation_required=True, handler=_confirm_fact))
_register(ToolSpec(name="confirm_preference_proposal", version="v1", description="使用一次性确认授权写入用户偏好。", input_model=ConfirmProposalInput, output_model=MemoryProposalOutput, permission_level=ToolPermissionLevel.COMMIT, allowed_intents=INTENTS, allowed_run_states=frozenset({AgentRunState.EXECUTING}), side_effect=True, idempotency_required=True, confirmation_required=True, handler=_confirm_preference))
