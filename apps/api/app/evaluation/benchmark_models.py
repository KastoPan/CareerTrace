from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MetricGroup = Literal[
    "traceability",
    "unsupported_delivery",
    "controlled_revision",
    "planning_constraint",
]
Variant = Literal["baseline", "full"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BenchmarkCase(StrictModel):
    case_id: str
    metric_group: MetricGroup
    title: str
    turns: list[str] = Field(min_length=1, max_length=3)
    annotation_focus: str


class BenchmarkRecord(StrictModel):
    benchmark_version: str = "career-copilot-benchmark-v2"
    case_id: str
    metric_group: MetricGroup
    variant: Variant
    run_id: str | None = None
    completed: bool
    total_tokens: int = Field(default=0, ge=0)
    e2e_latency_ms: int = Field(default=0, ge=0)
    outputs: list[str] = Field(default_factory=list)
    usage_detail: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class AnnotationDecision(StrictModel):
    case_id: str
    version_label: Literal["A", "B"]
    metric_group: MetricGroup
    annotation_status: Literal["complete"] = "complete"
    total_claims: int = Field(default=0, ge=0)
    traceable_claims: int = Field(default=0, ge=0)
    unsupported_claims_delivered: int = Field(default=0, ge=0)
    revision_attempts: int = Field(default=0, ge=0)
    revision_successes: int = Field(default=0, ge=0)
    plan_items: int = Field(default=0, ge=0)
    valid_plan_items: int = Field(default=0, ge=0)
    duplicate_plan_items: int = Field(default=0, ge=0)
    rationale: str = Field(min_length=1)
    details: list[str] = Field(default_factory=list)

    def model_post_init(self, __context: object) -> None:
        checks = (
            (self.traceable_claims, self.total_claims, "traceable_claims"),
            (
                self.unsupported_claims_delivered,
                self.total_claims,
                "unsupported_claims_delivered",
            ),
            (self.revision_successes, self.revision_attempts, "revision_successes"),
            (self.valid_plan_items, self.plan_items, "valid_plan_items"),
            (self.duplicate_plan_items, self.plan_items, "duplicate_plan_items"),
        )
        for numerator, denominator, field_name in checks:
            if numerator > denominator:
                raise ValueError(f"{field_name} 不能大于对应分母")


class TaskCompletionDecision(StrictModel):
    case_id: str
    version_label: Literal["A", "B"]
    task_attempts: int = Field(default=1, ge=1, le=1)
    task_successes: int = Field(ge=0, le=1)
    rationale: str = Field(min_length=1)
