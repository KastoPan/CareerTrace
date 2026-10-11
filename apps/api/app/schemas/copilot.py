from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class TextContentBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=20_000)


TurnContentBlock = TextContentBlock


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    entrypoint: ConversationFocusType = ConversationFocusType.NONE
    context: dict = Field(default_factory=dict)


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: ConversationStatus | None = None
    focus_type: ConversationFocusType | None = None
    focus_ref_id: UUID | None = None
    focus_snapshot: dict | None = None

    @model_validator(mode="after")
    def reject_empty_update(self):
        if not self.model_fields_set:
            raise ValueError("至少需要提供一个要更新的字段。")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("title 不能为 null。")
        if self.status == ConversationStatus.DELETING:
            raise ValueError("请使用 DELETE 接口清理会话。")
        return self


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    status: ConversationStatus
    focus_type: ConversationFocusType
    focus_ref_id: UUID | None
    focus_snapshot_json: dict
    revision: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class ConversationPage(BaseModel):
    items: list[ConversationResponse]
    next_cursor: UUID | None = None


class TurnCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: list[TurnContentBlock] = Field(min_length=1, max_length=20)
    reply_to_turn_id: UUID | None = None
    client_context: dict = Field(default_factory=dict)


class TurnResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    sequence_no: int
    role: TurnRole
    content_json: list[dict]
    delivery_status: TurnDeliveryStatus
    reply_to_turn_id: UUID | None
    agent_run_id: UUID | None
    source_summary_json: dict
    created_at: datetime


class TurnPage(BaseModel):
    items: list[TurnResponse]
    next_cursor: int | None = None


class AgentRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    trigger_turn_id: UUID
    retry_of_run_id: UUID | None
    intent: AgentIntent | None
    state: AgentRunState
    goal_json: dict
    plan_json: dict
    current_step_key: str | None
    resume_target_step: str | None
    waiting_reason: str | None
    waiting_payload_schema_json: dict
    budget_json: dict
    usage_json: dict
    attempt_count: int
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class TurnAcceptedResponse(BaseModel):
    turn: TurnResponse
    agent_run: AgentRunResponse
    queue_position: int = 0


class MemoryProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    conversation_id: UUID
    agent_run_id: UUID
    proposal_type: MemoryProposalType
    payload_json: dict
    rationale: str
    source_turn_ids_json: list
    evidence_ids_json: list
    status: MemoryProposalStatus
    revision: int
    expires_at: datetime | None
    result_object_type: str | None
    result_object_id: UUID | None
    created_at: datetime
    decided_at: datetime | None


class MemoryProposalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    payload: dict
    rationale: str | None = Field(default=None, min_length=1, max_length=4000)


class ConfirmationGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)


class ConfirmationGrantResponse(BaseModel):
    grant_id: UUID
    confirmation_token: str
    payload_hash: str
    expires_at: datetime


class MemoryProposalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    confirmation_token: str | None = Field(default=None, min_length=20)


class SuggestionPlanRequirementResponse(BaseModel):
    id: UUID
    match_id: UUID
    statement: str
    importance: str


class SuggestionPlanItemResponse(BaseModel):
    id: UUID
    priority: int
    primary_match_id: UUID | None
    target_evidence_id: UUID | None
    target_locator_json: dict
    target_text_hash: str
    target_text: str
    action: str
    character_budget: int | None
    dedupe_group: str | None
    conflict_status: str | None
    source_refs_json: list
    status: ExecutionStatus
    guard_status: GuardOverallStatus | None
    error_code: str | None
    current_decision: str
    decision_revision: int
    decision_note: str | None
    suggestion_id: UUID | None
    suggestion_text: str | None
    suggestion_rationale: str | None
    requirements: list[SuggestionPlanRequirementResponse]


class SuggestionPlanResponse(BaseModel):
    id: UUID
    agent_run_id: UUID
    analysis_id: UUID
    target_material_version_id: UUID
    supersedes_plan_id: UUID | None
    target_content_hash: str
    corpus_revision: int
    preference_revision: int
    policy_version: str
    budget_json: dict
    status: ExecutionStatus
    stale_reasons: list[str]
    created_at: datetime
    items: list[SuggestionPlanItemResponse]


class SuggestionPlanItemDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accepted", "ignored", "disliked", "regenerate", "resolve_conflict"]
    expected_revision: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=1000)


class SuggestionPlanPriorityRevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ordered_item_ids: list[UUID] = Field(min_length=1, max_length=5)


class ResumeVersionSummaryResponse(BaseModel):
    id: UUID
    material_id: UUID
    display_name: str
    version_no: int
    content_hash: str
    is_active: bool
    created_at: datetime


class ResumeVersionComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_material_version_id: UUID
    right_material_version_id: UUID
    analysis_id: UUID | None = None


class ResumeVersionComparisonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    left_material_version_id: UUID
    right_material_version_id: UUID
    analysis_id: UUID | None
    left_context_json: dict
    right_context_json: dict
    result_json: dict
    created_at: datetime


class AgentEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    agent_run_id: UUID | None
    sequence_no: int
    event_type: str
    payload_json_redacted: dict
    created_at: datetime


class ToolCallSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tool_name: str
    tool_version: str
    permission_level: ToolPermissionLevel
    status: ExecutionStatus
    side_effect_committed: bool
    latency_ms: int | None
    error_code: str | None
    error_message: str | None = None
    retryable: bool = False
    usage: dict = Field(default_factory=dict)
    created_at: datetime
    completed_at: datetime | None


class AgentStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_run_id: UUID
    step_key: str
    step_type: AgentStepType
    attempt_no: int
    status: ExecutionStatus
    plan_summary_json: dict
    output_summary_json: dict
    started_at: datetime | None
    completed_at: datetime | None
    error_code: str | None
    tool_calls: list[ToolCallSummary] = Field(default_factory=list)


class ContextPackageSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_run_id: UUID
    agent_step_id: UUID
    schema_version: str
    intent: AgentIntent
    public_plan_summary: str | None
    fact_refs_json: list
    evidence_refs_json: list
    analysis_refs_json: list
    preference_refs_json: list
    target_context_json: dict
    prompt_version: str
    budget_json: dict
    token_estimate: int
    stop_reason: str | None
    created_at: datetime


class GuardClaimSourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_type: str
    source_ref_id: UUID
    role: GuardSourceRole


class GuardClaimResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_text: str | None = None
    start_offset: int
    end_offset: int
    claim_type: str
    requested_strength: str | None
    verdict: GuardVerdict
    max_strength: str | None
    reason_code: str | None
    safe_rewrite_constraint: str | None
    sources: list[GuardClaimSourceResponse] = Field(default_factory=list)


class GuardReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    agent_run_id: UUID
    agent_step_id: UUID
    target_type: str
    target_ref_id: UUID | None
    context_package_id: UUID
    supersedes_report_id: UUID | None
    guard_version: str
    overall_status: GuardOverallStatus
    rewrite_attempt: int
    created_at: datetime
    claims: list[GuardClaimResponse] = Field(default_factory=list)


class CopilotErrorBody(BaseModel):
    code: str
    message: str
    retryable: bool
    diagnostic_id: str | None = None


class CopilotErrorResponse(BaseModel):
    error: CopilotErrorBody
