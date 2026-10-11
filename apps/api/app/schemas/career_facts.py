from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import (
    CareerFactReviewStatus,
    CareerFactSourceType,
    CareerFactSupportStatus,
    CareerFactType,
    ExtractionConfidence,
    ExtractionRunStatus,
    FactEvidenceSupportType,
    FactReviewAction,
)
from app.schemas.materials import EvidenceResponse


class FactEvidenceInput(BaseModel):
    evidence_id: UUID
    support_type: FactEvidenceSupportType


class ManualFactCreate(BaseModel):
    fact_type: CareerFactType
    statement: str = Field(min_length=1, max_length=4_000)
    attributes_json: dict = Field(default_factory=dict)
    evidence: list[FactEvidenceInput] = Field(default_factory=list)


class CandidateFactCreate(BaseModel):
    """Temporary testing ingress; future extraction service calls the same domain service."""

    fact_type: CareerFactType
    statement: str = Field(min_length=1, max_length=4_000)
    attributes_json: dict = Field(default_factory=dict)
    evidence: list[FactEvidenceInput] = Field(min_length=1)

    @model_validator(mode="after")
    def evidence_ids_are_unique(self) -> "CandidateFactCreate":
        if len({item.evidence_id for item in self.evidence}) != len(self.evidence):
            raise ValueError("同一条证据只能关联一次。")
        return self


class FactReviewCreate(BaseModel):
    action: FactReviewAction
    revision: int = Field(ge=1)
    statement: str | None = Field(default=None, min_length=1, max_length=4_000)
    attributes_json: dict | None = None

    @model_validator(mode="after")
    def edited_confirmation_requires_statement(self) -> "FactReviewCreate":
        if self.action == FactReviewAction.EDIT_CONFIRM and self.statement is None:
            raise ValueError("编辑确认时必须提供修改后的事实表述。")
        return self


class BatchFactRevision(BaseModel):
    fact_id: UUID
    revision: int = Field(ge=1)


class BatchConfirmCreate(BaseModel):
    items: list[BatchFactRevision] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def fact_ids_are_unique(self) -> "BatchConfirmCreate":
        if len({item.fact_id for item in self.items}) != len(self.items):
            raise ValueError("同一职业事实只能在本次批量确认中出现一次。")
        return self


class FactEnabledUpdate(BaseModel):
    enabled: bool
    revision: int = Field(ge=1)


class CareerFactSourceMaterialResponse(BaseModel):
    material_id: UUID
    material_version_id: UUID
    display_name: str
    version_no: int


class CareerFactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    fact_type: CareerFactType
    statement: str
    attributes_json: dict
    review_status: CareerFactReviewStatus
    support_status: CareerFactSupportStatus
    source_type: CareerFactSourceType
    extraction_confidence: ExtractionConfidence | None
    source_materials: list[CareerFactSourceMaterialResponse] = Field(default_factory=list)
    enabled: bool
    revision: int
    created_at: datetime
    updated_at: datetime


class CareerFactEvidenceResponse(BaseModel):
    support_type: FactEvidenceSupportType
    evidence: EvidenceResponse


class CareerFactDetailResponse(CareerFactResponse):
    evidence: list[CareerFactEvidenceResponse]


class FactReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    career_fact_id: UUID
    action: FactReviewAction
    before_json: dict
    after_json: dict
    created_at: datetime


class FactExtractionRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    material_version_id: UUID
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    status: ExtractionRunStatus
    completed_batch_indexes: list
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    error_code: str | None
    created_at: datetime


class FactExtractionResponse(BaseModel):
    run: FactExtractionRunResponse
    candidates: list[CareerFactResponse]
