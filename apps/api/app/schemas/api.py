from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agents import AlignmentReport, ReviewResult
from app.schemas.documents import ParsedDocument


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ResumeSummary(ORMModel):
    id: UUID
    file_name: str
    mime_type: str
    content_hash: str
    status: str
    warnings: list = []
    error_message: str | None = None
    created_at: datetime


class ResumeDetail(ResumeSummary):
    parsed_document: ParsedDocument | None = None


class AnalysisCreate(BaseModel):
    resume_id: UUID
    jd_text: str = Field(min_length=20, max_length=100_000)


class AgentRunRead(ORMModel):
    node_name: str
    attempt: int
    status: str
    model_name: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AnalysisRead(ORMModel):
    id: UUID
    resume_id: UUID
    status: str
    current_node: str | None = None
    review_retry_count: int
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    runs: list[AgentRunRead] = []


class ReportRead(BaseModel):
    task_id: UUID
    status: str
    report: AlignmentReport | None = None
    review: ReviewResult | None = None
    error_message: str | None = None
