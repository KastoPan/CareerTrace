from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.copilot.domain import GuardOverallStatus

DEFAULT_PROFILE_ID = UUID("00000000-0000-0000-0000-000000000001")


class MaterialKind(StrEnum):
    RESUME = "resume"
    PROJECT = "project"
    REPORT = "report"
    PERSONAL_SUMMARY = "personal_summary"
    OTHER = "other"


class MaterialStatus(StrEnum):
    ACTIVE = "active"
    DELETED = "deleted"


class MaterialVersionStatus(StrEnum):
    READY = "ready"
    FAILED = "failed"


class EvidenceKind(StrEnum):
    PARAGRAPH = "paragraph"
    BULLET = "bullet"


class CareerFactType(StrEnum):
    EDUCATION = "education"
    PROJECT = "project"
    EXPERIENCE = "experience"
    SKILL = "skill"
    RESPONSIBILITY = "responsibility"
    ACHIEVEMENT = "achievement"
    CERTIFICATION = "certification"
    PUBLICATION = "publication"
    OTHER = "other"


class CareerFactReviewStatus(StrEnum):
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    EDITED_CONFIRMED = "edited_confirmed"
    REJECTED = "rejected"


class CareerFactSupportStatus(StrEnum):
    VALID = "valid"
    NEEDS_REVIEW = "needs_review"
    INVALID = "invalid"


class CareerFactSourceType(StrEnum):
    MATERIAL_EXTRACTION = "material_extraction"
    USER_MANUAL = "user_manual"
    CLARIFICATION = "clarification"


class FactEvidenceSupportType(StrEnum):
    DIRECT = "direct"
    PARTIAL = "partial"
    CONTEXT = "context"
    CONTRADICTS = "contradicts"


class FactReviewAction(StrEnum):
    CONFIRM = "confirm"
    EDIT_CONFIRM = "edit_confirm"
    REJECT = "reject"


class ExtractionRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL_FAILED = "partial_failed"
    FAILED = "failed"


class ExtractionConfidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RequirementType(StrEnum):
    RESPONSIBILITY = "responsibility"
    MUST_HAVE = "must_have"
    PREFERRED = "preferred"
    QUALIFICATION = "qualification"
    IMPLICIT = "implicit"


class RequirementImportance(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    NORMAL = "normal"


class CapabilityDimension(StrEnum):
    TECHNICAL_SKILL = "technical_skill"
    PROJECT_EXPERIENCE = "project_experience"
    DOMAIN_KNOWLEDGE = "domain_knowledge"
    COLLABORATION = "collaboration"
    EDUCATION = "education"
    OTHER = "other"


class Explicitness(StrEnum):
    EXPLICIT = "explicit"
    IMPLICIT = "implicit"


class RequirementUserStatus(StrEnum):
    NORMAL = "normal"
    EDITED = "edited"
    IGNORED = "ignored"

class AnalysisStatus(StrEnum):
    PENDING="pending"; RUNNING="running"; COMPLETED="completed"; FAILED="failed"
class MatchConclusion(StrEnum):
    FULLY_SUPPORTED="fully_supported"; PARTIALLY_SUPPORTED="partially_supported"; EVIDENCE_GAP="evidence_gap"; NEEDS_CLARIFICATION="needs_clarification"
class SuggestionType(StrEnum):
    REWRITE_PROJECT="rewrite_project"; SKILL_POSITIONING="skill_positioning"; GAP_ACTION="gap_action"
class SuggestionGenerationStatus(StrEnum):
    READY="ready"; FAILED="failed"
class SuggestionDecision(StrEnum):
    PENDING="pending"; ACCEPTED="accepted"; EDITED_ACCEPTED="edited_accepted"; IGNORED="ignored"; DISLIKED="disliked"


def enum_values(enum_type: type[StrEnum]) -> list[str]:
    """Persist enum values (e.g. `project`), not Python member names (`PROJECT`)."""
    return [member.value for member in enum_type]


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    corpus_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    preference_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Material(Base):
    __tablename__ = "materials"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    kind: Mapped[MaterialKind] = mapped_column(
        Enum(MaterialKind, name="material_kind", values_callable=enum_values), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    active_version_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    status: Mapped[MaterialStatus] = mapped_column(
        Enum(MaterialStatus, name="material_status", values_callable=enum_values),
        nullable=False,
        default=MaterialStatus.ACTIVE,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MaterialVersion(Base):
    __tablename__ = "material_versions"
    __table_args__ = (
        UniqueConstraint("material_id", "version_no", name="uq_material_versions_number"),
        UniqueConstraint("material_id", "content_hash", name="uq_material_versions_content_hash"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    material_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("materials.id"), nullable=False, index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False)
    parser_version: Mapped[str] = mapped_column(String(40), nullable=False)
    source_format: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    source_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_media_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Source files are only needed by the download endpoint; avoid loading a blob
    # during analysis, retrieval, or ordinary version serialization.
    source_blob: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    status: Mapped[MaterialVersionStatus] = mapped_column(
        Enum(MaterialVersionStatus, name="material_version_status", values_callable=enum_values),
        nullable=False,
        default=MaterialVersionStatus.READY,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (UniqueConstraint("material_version_id", "text_hash", name="uq_evidence_version_hash"),)

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    material_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("material_versions.id"), nullable=False, index=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[EvidenceKind] = mapped_column(
        Enum(EvidenceKind, name="evidence_kind", values_callable=enum_values), nullable=False
    )
    locator_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CareerFact(Base):
    __tablename__ = "career_facts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    fact_type: Mapped[CareerFactType] = mapped_column(
        Enum(CareerFactType, name="career_fact_type", values_callable=enum_values), nullable=False
    )
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    attributes_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    review_status: Mapped[CareerFactReviewStatus] = mapped_column(
        Enum(CareerFactReviewStatus, name="career_fact_review_status", values_callable=enum_values),
        nullable=False,
    )
    support_status: Mapped[CareerFactSupportStatus] = mapped_column(
        Enum(CareerFactSupportStatus, name="career_fact_support_status", values_callable=enum_values),
        nullable=False,
    )
    source_type: Mapped[CareerFactSourceType] = mapped_column(
        Enum(CareerFactSourceType, name="career_fact_source_type", values_callable=enum_values),
        nullable=False,
    )
    extraction_run_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("fact_extraction_runs.id"), nullable=True, index=True
    )
    extraction_confidence: Mapped[ExtractionConfidence | None] = mapped_column(
        Enum(ExtractionConfidence, name="extraction_confidence", values_callable=enum_values), nullable=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CareerFactEvidence(Base):
    __tablename__ = "career_fact_evidence"

    career_fact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("career_facts.id"), primary_key=True
    )
    evidence_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("evidence.id"), primary_key=True
    )
    support_type: Mapped[FactEvidenceSupportType] = mapped_column(
        Enum(FactEvidenceSupportType, name="fact_evidence_support_type", values_callable=enum_values),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FactReview(Base):
    __tablename__ = "fact_reviews"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    career_fact_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("career_facts.id"), nullable=False, index=True
    )
    action: Mapped[FactReviewAction] = mapped_column(
        Enum(FactReviewAction, name="fact_review_action", values_callable=enum_values), nullable=False
    )
    before_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    after_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FactExtractionRun(Base):
    __tablename__ = "fact_extraction_runs"
    __table_args__ = (
        UniqueConstraint(
            "material_version_id", "input_hash", "provider", "model", "prompt_version", "schema_version",
            name="uq_fact_extraction_runs_input",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True
    )
    material_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("material_versions.id"), nullable=False, index=True
    )
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(40), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False)
    evidence_batches_json: Mapped[list] = mapped_column(JSONB, nullable=False)
    completed_batch_indexes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[ExtractionRunStatus] = mapped_column(
        Enum(ExtractionRunStatus, name="extraction_run_status", values_callable=enum_values), nullable=False
    )
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class JobDescription(Base):
    __tablename__ = "job_descriptions"
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    active_version_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class JobDescriptionVersion(Base):
    __tablename__ = "job_description_versions"
    __table_args__ = (UniqueConstraint("job_description_id", "version_no", name="uq_jd_versions_number"), UniqueConstraint("job_description_id", "content_hash", name="uq_jd_versions_content_hash"))
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True)
    job_description_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("job_descriptions.id"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Requirement(Base):
    __tablename__ = "requirements"
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("profiles.id"), nullable=False, index=True)
    jd_version_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("job_description_versions.id"), nullable=False, index=True)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    requirement_type: Mapped[RequirementType] = mapped_column(Enum(RequirementType, name="requirement_type", values_callable=enum_values), nullable=False)
    importance: Mapped[RequirementImportance] = mapped_column(Enum(RequirementImportance, name="requirement_importance", values_callable=enum_values), nullable=False)
    capability_dimension: Mapped[CapabilityDimension] = mapped_column(Enum(CapabilityDimension, name="capability_dimension", values_callable=enum_values), nullable=False)
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    explicitness: Mapped[Explicitness] = mapped_column(Enum(Explicitness, name="requirement_explicitness", values_callable=enum_values), nullable=False)
    locator_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    user_status: Mapped[RequirementUserStatus] = mapped_column(Enum(RequirementUserStatus, name="requirement_user_status", values_callable=enum_values), nullable=False, default=RequirementUserStatus.NORMAL)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

class Analysis(Base):
    __tablename__="analyses"
    id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),primary_key=True)
    profile_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("profiles.id"),nullable=False,index=True)
    jd_version_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("job_description_versions.id"),nullable=False)
    target_material_version_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("material_versions.id"),nullable=False)
    corpus_revision: Mapped[int]=mapped_column(Integer,nullable=False)
    policy_version: Mapped[str]=mapped_column(String(40),nullable=False)
    model_config_json: Mapped[dict]=mapped_column(JSONB,nullable=False)
    status: Mapped[AnalysisStatus]=mapped_column(Enum(AnalysisStatus,name="analysis_status",values_callable=enum_values),nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
    completed_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)

class Match(Base):
    __tablename__="matches"; __table_args__=(UniqueConstraint("analysis_id","requirement_id",name="uq_matches_analysis_requirement"),)
    id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),primary_key=True)
    profile_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("profiles.id"),nullable=False,index=True)
    analysis_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("analyses.id"),nullable=False,index=True)
    requirement_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("requirements.id"),nullable=False)
    conclusion: Mapped[MatchConclusion]=mapped_column(Enum(MatchConclusion,name="match_conclusion",values_callable=enum_values),nullable=False)
    sufficiency: Mapped[str]=mapped_column(String(20),nullable=False)
    reason: Mapped[str]=mapped_column(Text,nullable=False)
    expression_boundary_json: Mapped[dict]=mapped_column(JSONB,nullable=False)
    clarification_question: Mapped[str|None]=mapped_column(Text,nullable=True)
    input_snapshot_json: Mapped[dict]=mapped_column(JSONB,nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())

class MatchFact(Base):
    __tablename__="match_facts"
    match_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("matches.id"),primary_key=True)
    career_fact_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("career_facts.id"),primary_key=True)
    role: Mapped[str]=mapped_column(String(30),nullable=False)

class MatchEvidence(Base):
    __tablename__="match_evidence"
    match_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("matches.id"),primary_key=True)
    evidence_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("evidence.id"),primary_key=True)
    role: Mapped[str]=mapped_column(String(30),nullable=False)

class Suggestion(Base):
    __tablename__="suggestions"
    id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),primary_key=True)
    profile_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("profiles.id"),nullable=False,index=True)
    analysis_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("analyses.id"),nullable=False,index=True)
    requirement_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("requirements.id"),nullable=False)
    match_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("matches.id"),nullable=False,index=True)
    target_material_version_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("material_versions.id"),nullable=False)
    target_locator_json: Mapped[dict | None]=mapped_column(JSONB,nullable=True)
    target_text_hash: Mapped[str | None]=mapped_column(String(64),nullable=True)
    preference_revision: Mapped[int | None]=mapped_column(Integer,nullable=True)
    revision: Mapped[int]=mapped_column(Integer,nullable=False,default=1)
    guard_status: Mapped[GuardOverallStatus | None]=mapped_column(Enum(GuardOverallStatus,name="guard_overall_status",values_callable=enum_values),nullable=True)
    suggestion_type: Mapped[SuggestionType]=mapped_column(Enum(SuggestionType,name="suggestion_type",values_callable=enum_values),nullable=False)
    original_text: Mapped[str|None]=mapped_column(Text,nullable=True)
    proposed_text: Mapped[str]=mapped_column(Text,nullable=False)
    rationale: Mapped[str]=mapped_column(Text,nullable=False)
    expression_boundary_snapshot_json: Mapped[dict]=mapped_column(JSONB,nullable=False)
    generation_status: Mapped[SuggestionGenerationStatus]=mapped_column(Enum(SuggestionGenerationStatus,name="suggestion_generation_status",values_callable=enum_values),nullable=False)
    current_decision: Mapped[SuggestionDecision]=mapped_column(Enum(SuggestionDecision,name="suggestion_decision",values_callable=enum_values),nullable=False,default=SuggestionDecision.PENDING)
    prompt_version: Mapped[str]=mapped_column(String(40),nullable=False)
    model_config_json: Mapped[dict]=mapped_column(JSONB,nullable=False)
    requested_changes_json: Mapped[list]=mapped_column(JSONB,nullable=False,default=list)
    change_summary: Mapped[str|None]=mapped_column(Text,nullable=True)
    supersedes_suggestion_id: Mapped[UUID|None]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("suggestions.id"),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
class SuggestionFact(Base):
    __tablename__="suggestion_facts"
    suggestion_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("suggestions.id"),primary_key=True)
    career_fact_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("career_facts.id"),primary_key=True)
    role: Mapped[str]=mapped_column(String(30),nullable=False)
class SuggestionEvidence(Base):
    __tablename__="suggestion_evidence"
    suggestion_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("suggestions.id"),primary_key=True)
    evidence_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("evidence.id"),primary_key=True)
    role: Mapped[str]=mapped_column(String(30),nullable=False)
class SuggestionFeedback(Base):
    __tablename__="suggestion_feedback"
    __table_args__=(UniqueConstraint("profile_id","idempotency_key",name="uq_suggestion_feedback_idempotency"),)
    id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),primary_key=True)
    profile_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("profiles.id"),nullable=False,index=True)
    suggestion_id: Mapped[UUID]=mapped_column(PG_UUID(as_uuid=True),ForeignKey("suggestions.id"),nullable=False,index=True)
    action: Mapped[SuggestionDecision]=mapped_column(Enum(SuggestionDecision,name="suggestion_decision",values_callable=enum_values),nullable=False)
    final_text: Mapped[str|None]=mapped_column(Text,nullable=True)
    reason: Mapped[str|None]=mapped_column(Text,nullable=True)
    idempotency_key: Mapped[str|None]=mapped_column(String(160),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
