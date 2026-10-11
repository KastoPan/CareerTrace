from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.copilot.domain import GuardOverallStatus
from app.db.models import SuggestionDecision, SuggestionGenerationStatus, SuggestionType


class SuggestionSourceResponse(BaseModel):
    id: UUID
    role: str
    text: str


class SuggestionFeedbackCreate(BaseModel):
    action: SuggestionDecision
    final_text: str | None = Field(default=None, min_length=1, max_length=10_000)
    reason: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def valid_user_action(self) -> "SuggestionFeedbackCreate":
        if self.action == SuggestionDecision.PENDING:
            raise ValueError("pending 不是用户反馈动作。")
        if self.action == SuggestionDecision.EDITED_ACCEPTED and self.final_text is None:
            raise ValueError("编辑后采纳必须提供最终文本。")
        return self


class SuggestionGenerateCreate(BaseModel):
    suggestion_type: SuggestionType


class SuggestionFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    suggestion_id: UUID
    action: SuggestionDecision
    final_text: str | None
    reason: str | None
    created_at: datetime


class SuggestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    analysis_id: UUID
    requirement_id: UUID
    match_id: UUID
    target_material_version_id: UUID
    target_locator_json: dict | None
    target_text_hash: str | None
    preference_revision: int | None
    revision: int
    guard_status: GuardOverallStatus | None
    suggestion_type: SuggestionType
    original_text: str | None
    proposed_text: str
    rationale: str
    expression_boundary_snapshot_json: dict
    generation_status: SuggestionGenerationStatus
    current_decision: SuggestionDecision
    requested_changes_json: list
    change_summary: str | None
    supersedes_suggestion_id: UUID | None
    stale_reasons: list[str] = Field(default_factory=list)
    created_at: datetime


class SuggestionDetailResponse(SuggestionResponse):
    facts: list[SuggestionSourceResponse]
    evidence: list[SuggestionSourceResponse]
    feedback: list[SuggestionFeedbackResponse]
