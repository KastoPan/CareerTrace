from typing import Literal

from pydantic import Field, model_validator

from app.schemas.base import StrictModel


class SourceReference(StrictModel):
    source_block_ids: list[str] = Field(min_length=1)
    evidence_text: str = Field(min_length=1)
    locator_label: str | None = None


class ResumeCapability(StrictModel):
    capability_id: str
    capability: str
    category: str
    explicitness: Literal["explicit", "implicit", "uncertain"]
    section: str
    sources: list[SourceReference] = Field(min_length=1)


class ResumeItem(StrictModel):
    title: str
    organization: str | None = None
    period: str | None = None
    details: list[str] = []
    sources: list[SourceReference] = Field(min_length=1)


class ResumeAmbiguity(StrictModel):
    statement: str
    reason: str
    verification_question: str | None = None
    sources: list[SourceReference] = Field(min_length=1)


class ResumeProfile(StrictModel):
    schema_version: str = "1.0"
    summary: str
    education_items: list[ResumeItem] = []
    skill_items: list[ResumeItem] = []
    experience_items: list[ResumeItem] = []
    project_items: list[ResumeItem] = []
    capabilities: list[ResumeCapability] = []
    ambiguities: list[ResumeAmbiguity] = []


class Requirement(StrictModel):
    requirement_id: str
    statement: str
    requirement_type: Literal[
        "responsibility", "must_have", "nice_to_have", "experience", "education"
    ]
    priority: Literal["high", "medium", "low"]
    capability_dimension: str
    explicitness: Literal["explicit", "implicit"]
    jd_evidence_text: str
    rationale: str | None = None


class JDProfile(StrictModel):
    schema_version: str = "1.0"
    role_title: str | None = None
    role_summary: str
    responsibilities: list[str] = []
    requirements: list[Requirement] = []


AlignmentStatus = Literal[
    "explicitly_covered",
    "partially_expressed",
    "needs_verification",
    "not_observed",
    "conflicting",
]
SuggestionType = Literal["keep", "clarify", "verify_then_add", "learn_then_add", "do_not_claim"]


class CapabilityAlignment(StrictModel):
    requirement_id: str
    requirement_statement: str
    status: AlignmentStatus
    matched_capability_ids: list[str] = []
    sources: list[SourceReference] = []
    reason: str
    suggestion_type: SuggestionType
    suggestion: str
    verification_question: str | None = None
    learning_direction: str | None = None

    @model_validator(mode="after")
    def validate_alignment(self) -> "CapabilityAlignment":
        if self.status in {"explicitly_covered", "partially_expressed"} and not self.sources:
            raise ValueError(f"{self.status} requires resume sources")
        if self.status == "needs_verification" and not self.verification_question:
            raise ValueError("needs_verification requires verification_question")
        if self.suggestion_type == "learn_then_add" and not self.learning_direction:
            raise ValueError("learn_then_add requires learning_direction")
        return self


class AlignmentReport(StrictModel):
    schema_version: str = "1.0"
    executive_summary: str
    requirement_alignments: list[CapabilityAlignment]
    covered_capabilities: list[str] = []
    underexpressed_capabilities: list[str] = []
    verification_items: list[str] = []
    not_observed_requirements: list[str] = []
    do_not_claim_items: list[str] = []
    learning_recommendations: list[str] = []
    review_summary: str | None = None
    report_status: Literal["pending_review", "passed", "degraded"] = "pending_review"


ReviewIssueType = Literal[
    "unsupported_resume_claim",
    "missing_high_priority_requirement",
    "overstated_not_observed",
    "unverified_as_fact",
    "fabricated_detail",
    "invalid_source_reference",
    "unsafe_suggestion",
    "learning_as_existing_skill",
    "duplicate_or_conflicting_advice",
    "non_actionable_advice",
    "schema_or_invariant_violation",
]


class ReviewIssue(StrictModel):
    issue_id: str
    issue_type: ReviewIssueType
    severity: Literal["blocker", "major", "minor"]
    target: str
    reason: str
    source_block_ids: list[str] = []
    revision_instruction: str


class ReviewResult(StrictModel):
    schema_version: str = "1.0"
    verdict: Literal["pass", "revise"]
    issues: list[ReviewIssue] = []
    revision_instructions: list[str] = []
    rubric_version: str = "1.0"

    @model_validator(mode="after")
    def validate_verdict(self) -> "ReviewResult":
        if self.verdict == "revise" and not self.revision_instructions:
            raise ValueError("revise requires revision instructions")
        if self.verdict == "pass" and any(
            issue.severity in {"blocker", "major"} for issue in self.issues
        ):
            raise ValueError("pass cannot include blocker or major issues")
        return self
