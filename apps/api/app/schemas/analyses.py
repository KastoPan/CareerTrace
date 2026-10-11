from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import AnalysisStatus, MatchConclusion


class AnalysisCreate(BaseModel):
    jd_version_id: UUID
    target_material_version_id: UUID


class MatchSourceResponse(BaseModel):
    id: UUID
    role: str
    text: str


class MatchResponse(BaseModel):
    id: UUID
    analysis_id: UUID
    requirement_id: UUID
    requirement_statement: str = "岗位要求"
    target_evidence_id: UUID | None = None
    conclusion: MatchConclusion
    sufficiency: str
    reason: str
    expression_boundary_json: dict
    clarification_question: str | None
    facts: list[MatchSourceResponse]
    evidence: list[MatchSourceResponse]


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    jd_version_id: UUID
    target_material_version_id: UUID
    job_display_name: str | None = None
    company: str | None = None
    target_material_name: str | None = None
    corpus_revision: int
    policy_version: str
    status: AnalysisStatus
    created_at: datetime
    completed_at: datetime | None
    matches: list[MatchResponse] = Field(default_factory=list)
