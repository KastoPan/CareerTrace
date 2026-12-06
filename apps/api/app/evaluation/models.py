from typing import Literal

from app.schemas.agents import AlignmentReport
from app.schemas.base import StrictModel
from app.schemas.documents import ParsedDocument


class EvaluationSample(StrictModel):
    sample_id: str
    parsed_resume: ParsedDocument
    jd_text: str
    expected_statuses: dict[str, str] = {}
    high_priority_requirement_ids: list[str] = []
    notes: str | None = None


class EvaluationResult(StrictModel):
    sample_id: str
    variant: Literal["single", "three_agent", "four_agent"]
    status: Literal["completed", "failed"]
    report: AlignmentReport | None = None
    review_retry_count: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    latency_ms: int = 0
    error: str | None = None


class EvaluationSummary(StrictModel):
    variant: str
    sample_count: int
    completed_count: int
    valid_report_rate: float
    requirement_coverage: float | None = None
    requirement_status_accuracy: float | None = None
    requirement_status_macro_f1: float | None = None
    high_priority_coverage: float | None = None
    citation_validity_rate: float | None = None
    evidence_match_rate: float | None = None
    suggestion_compliance_rate: float | None = None
    total_input_tokens: int
    total_output_tokens: int
    total_latency_ms: int
    average_input_tokens: float = 0
    average_output_tokens: float = 0
    average_latency_ms: float = 0
