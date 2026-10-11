from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    AgentStepType,
    ConversationFocusType,
    ConversationStatus,
    ExecutionStatus,
    GuardOverallStatus,
    GuardSourceRole,
    GuardVerdict,
    MemoryProposalStatus,
    MemoryProposalType,
    ToolPermissionLevel,
    TurnDeliveryStatus,
    TurnRole,
)
from app.db.base import Base
from app.db.models import enum_values


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[ConversationStatus] = mapped_column(
        Enum(ConversationStatus, name="conversation_status", values_callable=enum_values),
        nullable=False,
        default=ConversationStatus.ACTIVE,
    )
    focus_type: Mapped[ConversationFocusType] = mapped_column(
        Enum(ConversationFocusType, name="conversation_focus_type", values_callable=enum_values),
        nullable=False,
        default=ConversationFocusType.NONE,
    )
    focus_ref_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    focus_snapshot_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConversationTurn(Base):
    __tablename__ = "conversation_turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_no", name="uq_conversation_turn_sequence"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversations.id"), nullable=False, index=True
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[TurnRole] = mapped_column(
        Enum(TurnRole, name="conversation_turn_role", values_callable=enum_values), nullable=False
    )
    content_json: Mapped[list] = mapped_column(JSONB, nullable=False)
    delivery_status: Mapped[TurnDeliveryStatus] = mapped_column(
        Enum(
            TurnDeliveryStatus,
            name="conversation_turn_delivery_status",
            values_callable=enum_values,
        ),
        nullable=False,
        default=TurnDeliveryStatus.QUEUED,
    )
    reply_to_turn_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversation_turns.id"), nullable=True
    )
    agent_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=True, index=True
    )
    source_summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("profile_id", "idempotency_key", name="uq_agent_runs_idempotency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversations.id"), nullable=False, index=True
    )
    trigger_turn_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversation_turns.id"), nullable=False
    )
    retry_of_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=True
    )
    intent: Mapped[AgentIntent | None] = mapped_column(
        Enum(AgentIntent, name="agent_intent", values_callable=enum_values), nullable=True
    )
    goal_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    state: Mapped[AgentRunState] = mapped_column(
        Enum(AgentRunState, name="agent_run_state", values_callable=enum_values),
        nullable=False,
        default=AgentRunState.CREATED,
        index=True,
    )
    plan_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    current_step_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    resume_target_step: Mapped[str | None] = mapped_column(String(120), nullable=True)
    waiting_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    waiting_payload_schema_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    budget_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    usage_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    input_revision_snapshot_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentRunResumption(Base):
    __tablename__ = "agent_run_resumptions"
    __table_args__ = (
        UniqueConstraint("profile_id", "idempotency_key", name="uq_agent_run_resumptions_idempotency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True)
    agent_run_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True)
    turn_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("conversation_turns.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AgentStep(Base):
    __tablename__ = "agent_steps"
    __table_args__ = (
        UniqueConstraint("agent_run_id", "step_key", "attempt_no", name="uq_agent_step_attempt"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    step_key: Mapped[str] = mapped_column(String(120), nullable=False)
    step_type: Mapped[AgentStepType] = mapped_column(
        Enum(AgentStepType, name="agent_step_type", values_callable=enum_values), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[ExecutionStatus] = mapped_column(
        Enum(ExecutionStatus, name="copilot_execution_status", values_callable=enum_values),
        nullable=False,
        default=ExecutionStatus.PENDING,
    )
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    input_revision_snapshot_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    plan_summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    output_summary_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        UniqueConstraint("profile_id", "idempotency_key", name="uq_tool_calls_idempotency"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    agent_step_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_steps.id"), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    tool_version: Mapped[str] = mapped_column(String(40), nullable=False)
    permission_level: Mapped[ToolPermissionLevel] = mapped_column(
        Enum(
            ToolPermissionLevel,
            name="tool_permission_level",
            values_callable=enum_values,
        ),
        nullable=False,
    )
    input_json_redacted: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    output_json_redacted: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[ExecutionStatus] = mapped_column(
        Enum(ExecutionStatus, name="copilot_execution_status", values_callable=enum_values),
        nullable=False,
        default=ExecutionStatus.PENDING,
    )
    side_effect_committed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    confirmation_grant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("confirmation_grants.id"), nullable=True
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ContextPackage(Base):
    __tablename__ = "context_packages"
    __table_args__ = (
        UniqueConstraint("profile_id", "package_hash", name="uq_context_package_hash"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    agent_step_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_steps.id"), nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False)
    package_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    intent: Mapped[AgentIntent] = mapped_column(
        Enum(AgentIntent, name="agent_intent", values_callable=enum_values), nullable=False
    )
    task_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    public_plan_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    conversation_window_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    conversation_summary_ref: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    fact_refs_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence_refs_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    analysis_refs_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    preference_refs_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    target_context_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    model_config_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    budget_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stop_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MemoryProposal(Base):
    __tablename__ = "memory_proposals"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversations.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    proposal_type: Mapped[MemoryProposalType] = mapped_column(
        Enum(MemoryProposalType, name="memory_proposal_type", values_callable=enum_values),
        nullable=False,
    )
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    source_turn_ids_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence_ids_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[MemoryProposalStatus] = mapped_column(
        Enum(MemoryProposalStatus, name="memory_proposal_status", values_callable=enum_values),
        nullable=False,
        default=MemoryProposalStatus.DRAFT,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmation_grant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("confirmation_grants.id"), nullable=True
    )
    result_object_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    result_object_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConfirmationGrant(Base):
    __tablename__ = "confirmation_grants"
    __table_args__ = (UniqueConstraint("nonce_hash", name="uq_confirmation_grant_nonce_hash"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    proposal_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("memory_proposals.id"), nullable=False, index=True
    )
    allowed_action: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    issued_for_turn_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversation_turns.id"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    nonce_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PreferenceRule(Base):
    __tablename__ = "preference_rules"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True)
    rule_text: Mapped[str] = mapped_column(Text, nullable=False)
    scope_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_proposal_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("memory_proposals.id"), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class GuardReport(Base):
    __tablename__ = "guard_reports"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    agent_step_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_steps.id"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_ref_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    context_package_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("context_packages.id"), nullable=False
    )
    supersedes_report_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("guard_reports.id"), nullable=True
    )
    guard_version: Mapped[str] = mapped_column(String(40), nullable=False)
    overall_status: Mapped[GuardOverallStatus] = mapped_column(
        Enum(GuardOverallStatus, name="guard_overall_status", values_callable=enum_values),
        nullable=False,
    )
    rewrite_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GuardClaim(Base):
    __tablename__ = "guard_claims"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    guard_report_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("guard_reports.id"), nullable=False, index=True
    )
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    claim_text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_type: Mapped[str] = mapped_column(String(40), nullable=False)
    requested_strength: Mapped[str | None] = mapped_column(String(40), nullable=True)
    verdict: Mapped[GuardVerdict] = mapped_column(
        Enum(GuardVerdict, name="guard_verdict", values_callable=enum_values), nullable=False
    )
    max_strength: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    safe_rewrite_constraint: Mapped[str | None] = mapped_column(Text, nullable=True)


class GuardClaimSource(Base):
    __tablename__ = "guard_claim_sources"

    guard_claim_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("guard_claims.id"), primary_key=True
    )
    source_type: Mapped[str] = mapped_column(String(40), primary_key=True)
    source_ref_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    role: Mapped[GuardSourceRole] = mapped_column(
        Enum(GuardSourceRole, name="guard_source_role", values_callable=enum_values),
        nullable=False,
    )


class SuggestionPlan(Base):
    __tablename__ = "suggestion_plans"
    __table_args__ = (
        UniqueConstraint(
            "profile_id", "revision_request_hash", name="uq_suggestion_plan_revision_request"
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=False, index=True
    )
    analysis_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("analyses.id"), nullable=False, index=True
    )
    target_material_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("material_versions.id"), nullable=False
    )
    supersedes_plan_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("suggestion_plans.id"), nullable=True
    )
    target_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    corpus_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    preference_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(40), nullable=False)
    budget_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    input_snapshot_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    revision_request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[ExecutionStatus] = mapped_column(
        Enum(ExecutionStatus, name="copilot_execution_status", values_callable=enum_values),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SuggestionPlanItem(Base):
    __tablename__ = "suggestion_plan_items"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    suggestion_plan_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("suggestion_plans.id"), nullable=False, index=True
    )
    primary_match_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("matches.id"), nullable=True, index=True
    )
    target_evidence_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("evidence.id"), nullable=True
    )
    suggestion_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("suggestions.id"), nullable=True
    )
    target_locator_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    target_text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    character_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dedupe_group: Mapped[str | None] = mapped_column(String(80), nullable=True)
    conflict_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_refs_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[ExecutionStatus] = mapped_column(
        Enum(ExecutionStatus, name="copilot_execution_status", values_callable=enum_values),
        nullable=False,
        default=ExecutionStatus.PENDING,
    )
    guard_status: Mapped[GuardOverallStatus | None] = mapped_column(
        Enum(GuardOverallStatus, name="guard_overall_status", values_callable=enum_values),
        nullable=True,
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    current_decision: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    decision_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SuggestionPlanItemRequirement(Base):
    __tablename__ = "suggestion_plan_item_requirements"

    suggestion_plan_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("suggestion_plan_items.id"), primary_key=True
    )
    requirement_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("requirements.id"), primary_key=True
    )
    match_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("matches.id"), nullable=False
    )


class SuggestionPlanItemDecision(Base):
    __tablename__ = "suggestion_plan_item_decisions"
    __table_args__ = (
        UniqueConstraint(
            "profile_id", "idempotency_key", name="uq_plan_item_decision_idempotency"
        ),
        UniqueConstraint(
            "suggestion_plan_item_id", "revision", name="uq_plan_item_decision_revision"
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    suggestion_plan_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("suggestion_plan_items.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ResumeVersionComparison(Base):
    __tablename__ = "resume_version_comparisons"
    __table_args__ = (
        UniqueConstraint("profile_id", "request_hash", name="uq_resume_comparison_request"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    left_material_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("material_versions.id"), nullable=False
    )
    right_material_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("material_versions.id"), nullable=False
    )
    analysis_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("analyses.id"), nullable=True
    )
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    left_context_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    right_context_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AgentEvent(Base):
    __tablename__ = "agent_events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_no", name="uq_agent_event_sequence"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    conversation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("conversations.id"), nullable=False, index=True
    )
    agent_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id"), nullable=True, index=True
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_json_redacted: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
