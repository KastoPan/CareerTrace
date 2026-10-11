from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.copilot.db_models import (
    AgentRun,
    Conversation,
    ResumeVersionComparison,
    SuggestionPlan,
    SuggestionPlanItem,
    SuggestionPlanItemDecision,
    SuggestionPlanItemRequirement,
)
from app.copilot.domain import AgentRunState, ConversationFocusType
from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    CareerFact,
    CareerFactEvidence,
    CareerFactReviewStatus,
    CareerFactSourceType,
    CareerFactSupportStatus,
    Evidence,
    FactExtractionRun,
    FactReview,
    JobDescription,
    JobDescriptionVersion,
    Match,
    MatchEvidence,
    MatchFact,
    Material,
    MaterialStatus,
    MaterialVersion,
    Profile,
    Requirement,
    Suggestion,
    SuggestionEvidence,
    SuggestionFact,
    SuggestionFeedback,
)


class ResourceNotFoundError(Exception):
    pass


class ResourceDeletionConflictError(Exception):
    pass


@dataclass(slots=True)
class DeletionResult:
    resource_type: str
    resource_id: UUID
    deleted_counts: dict[str, int] = field(default_factory=dict)
    invalidated_fact_ids: list[UUID] = field(default_factory=list)
    invalidated_conversation_ids: list[UUID] = field(default_factory=list)


RUNNING_STATES = {
    AgentRunState.CREATED,
    AgentRunState.ROUTING,
    AgentRunState.PLANNING,
    AgentRunState.RETRIEVING,
    AgentRunState.EXECUTING,
    AgentRunState.VALIDATING,
    AgentRunState.RESPONDING,
}


def _ensure_no_running_agent(session: Session) -> None:
    running = session.scalar(
        select(AgentRun.id).where(
            AgentRun.profile_id == DEFAULT_PROFILE_ID,
            AgentRun.state.in_(RUNNING_STATES),
        ).limit(1)
    )
    if running is not None:
        raise ResourceDeletionConflictError(
            "当前仍有 Agent 任务执行中，请等待任务结束或取消后再删除。"
        )


def _ids(session: Session, statement) -> set[UUID]:
    return set(session.scalars(statement))


def _delete_count(session: Session, model, *conditions) -> int:
    result = session.execute(
        delete(model).where(*conditions).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


def _analysis_dependencies(
    session: Session,
    analysis_ids: set[UUID],
) -> tuple[dict[str, int], set[UUID]]:
    if not analysis_ids:
        return {}, set()

    match_ids = _ids(session, select(Match.id).where(Match.analysis_id.in_(analysis_ids)))
    suggestion_ids = _ids(
        session, select(Suggestion.id).where(Suggestion.analysis_id.in_(analysis_ids))
    )
    plan_ids = _ids(
        session, select(SuggestionPlan.id).where(SuggestionPlan.analysis_id.in_(analysis_ids))
    )

    if match_ids or suggestion_ids:
        linked_plan_query = select(SuggestionPlanItem.suggestion_plan_id)
        conditions = []
        if match_ids:
            conditions.append(SuggestionPlanItem.primary_match_id.in_(match_ids))
        if suggestion_ids:
            conditions.append(SuggestionPlanItem.suggestion_id.in_(suggestion_ids))
        if len(conditions) == 1:
            linked_plan_query = linked_plan_query.where(conditions[0])
        else:
            linked_plan_query = linked_plan_query.where(conditions[0] | conditions[1])
        plan_ids.update(_ids(session, linked_plan_query))

    plan_item_ids = (
        _ids(
            session,
            select(SuggestionPlanItem.id).where(
                SuggestionPlanItem.suggestion_plan_id.in_(plan_ids)
            ),
        )
        if plan_ids
        else set()
    )
    focus_ids = {*analysis_ids, *match_ids, *suggestion_ids}
    conversation_ids = (
        _ids(
            session,
            select(Conversation.id).where(
                Conversation.profile_id == DEFAULT_PROFILE_ID,
                Conversation.focus_ref_id.in_(focus_ids),
            ),
        )
        if focus_ids
        else set()
    )
    if conversation_ids:
        session.execute(
            update(Conversation)
            .where(Conversation.id.in_(conversation_ids))
            .values(
                focus_type=ConversationFocusType.NONE,
                focus_ref_id=None,
                focus_snapshot_json={
                    "invalidated": True,
                    "reason": "关联材料或目标岗位已删除",
                },
                revision=Conversation.revision + 1,
            )
            .execution_options(synchronize_session=False)
        )

    counts: dict[str, int] = {}
    if plan_item_ids:
        counts["plan_item_decisions"] = _delete_count(
            session,
            SuggestionPlanItemDecision,
            SuggestionPlanItemDecision.suggestion_plan_item_id.in_(plan_item_ids),
        )
        counts["plan_item_requirements"] = _delete_count(
            session,
            SuggestionPlanItemRequirement,
            SuggestionPlanItemRequirement.suggestion_plan_item_id.in_(plan_item_ids),
        )
        counts["plan_items"] = _delete_count(
            session,
            SuggestionPlanItem,
            SuggestionPlanItem.id.in_(plan_item_ids),
        )
    if plan_ids:
        session.execute(
            update(SuggestionPlan)
            .where(SuggestionPlan.supersedes_plan_id.in_(plan_ids))
            .values(supersedes_plan_id=None)
            .execution_options(synchronize_session=False)
        )
        counts["suggestion_plans"] = _delete_count(
            session, SuggestionPlan, SuggestionPlan.id.in_(plan_ids)
        )

    counts["resume_comparisons"] = _delete_count(
        session,
        ResumeVersionComparison,
        ResumeVersionComparison.analysis_id.in_(analysis_ids),
    )
    if suggestion_ids:
        counts["suggestion_feedback"] = _delete_count(
            session,
            SuggestionFeedback,
            SuggestionFeedback.suggestion_id.in_(suggestion_ids),
        )
        counts["suggestion_facts"] = _delete_count(
            session,
            SuggestionFact,
            SuggestionFact.suggestion_id.in_(suggestion_ids),
        )
        counts["suggestion_evidence"] = _delete_count(
            session,
            SuggestionEvidence,
            SuggestionEvidence.suggestion_id.in_(suggestion_ids),
        )
        session.execute(
            update(Suggestion)
            .where(Suggestion.supersedes_suggestion_id.in_(suggestion_ids))
            .values(supersedes_suggestion_id=None)
            .execution_options(synchronize_session=False)
        )
        counts["suggestions"] = _delete_count(
            session, Suggestion, Suggestion.id.in_(suggestion_ids)
        )
    if match_ids:
        counts["match_facts"] = _delete_count(
            session, MatchFact, MatchFact.match_id.in_(match_ids)
        )
        counts["match_evidence"] = _delete_count(
            session, MatchEvidence, MatchEvidence.match_id.in_(match_ids)
        )
        counts["matches"] = _delete_count(session, Match, Match.id.in_(match_ids))
    counts["analyses"] = _delete_count(session, Analysis, Analysis.id.in_(analysis_ids))
    return counts, conversation_ids


def delete_material(session: Session, material_id: UUID) -> DeletionResult:
    _ensure_no_running_agent(session)
    material = session.scalar(
        select(Material).where(
            Material.id == material_id,
            Material.profile_id == DEFAULT_PROFILE_ID,
            Material.status == MaterialStatus.ACTIVE,
        ).with_for_update()
    )
    if material is None:
        raise ResourceNotFoundError("未找到该材料。")

    version_ids = _ids(
        session,
        select(MaterialVersion.id).where(MaterialVersion.material_id == material.id),
    )
    evidence_ids = (
        _ids(
            session,
            select(Evidence.id).where(Evidence.material_version_id.in_(version_ids)),
        )
        if version_ids
        else set()
    )
    extraction_run_ids = (
        _ids(
            session,
            select(FactExtractionRun.id).where(
                FactExtractionRun.material_version_id.in_(version_ids)
            ),
        )
        if version_ids
        else set()
    )
    affected_fact_ids = (
        _ids(
            session,
            select(CareerFactEvidence.career_fact_id).where(
                CareerFactEvidence.evidence_id.in_(evidence_ids)
            ),
        )
        if evidence_ids
        else set()
    )
    unsupported_fact_ids: set[UUID] = set()
    for fact_id in affected_fact_ids:
        remaining = session.scalar(
            select(CareerFactEvidence.evidence_id)
            .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
            .where(
                CareerFactEvidence.career_fact_id == fact_id,
                CareerFactEvidence.evidence_id.not_in(evidence_ids),
                Evidence.enabled.is_(True),
            )
            .limit(1)
        )
        if remaining is None:
            unsupported_fact_ids.add(fact_id)

    analysis_ids = (
        _ids(
            session,
            select(Analysis.id).where(Analysis.target_material_version_id.in_(version_ids)),
        )
        if version_ids
        else set()
    )
    if evidence_ids:
        analysis_ids.update(
            _ids(
                session,
                select(Match.analysis_id)
                .join(MatchEvidence, MatchEvidence.match_id == Match.id)
                .where(MatchEvidence.evidence_id.in_(evidence_ids)),
            )
        )
    if version_ids:
        analysis_ids.update(
            _ids(
                session,
                select(Suggestion.analysis_id).where(
                    Suggestion.target_material_version_id.in_(version_ids)
                ),
            )
        )
        analysis_ids.update(
            _ids(
                session,
                select(SuggestionPlan.analysis_id).where(
                    SuggestionPlan.target_material_version_id.in_(version_ids)
                ),
            )
        )
        analysis_ids.update(
            _ids(
                session,
                select(Suggestion.analysis_id)
                .join(SuggestionEvidence, SuggestionEvidence.suggestion_id == Suggestion.id)
                .where(SuggestionEvidence.evidence_id.in_(evidence_ids)),
            )
        )
        analysis_ids.update(
            _ids(
                session,
                select(SuggestionPlan.analysis_id)
                .join(
                    SuggestionPlanItem,
                    SuggestionPlanItem.suggestion_plan_id == SuggestionPlan.id,
                )
                .where(SuggestionPlanItem.target_evidence_id.in_(evidence_ids)),
            )
        )
    if unsupported_fact_ids:
        analysis_ids.update(
            _ids(
                session,
                select(Match.analysis_id)
                .join(MatchFact, MatchFact.match_id == Match.id)
                .where(MatchFact.career_fact_id.in_(unsupported_fact_ids)),
            )
        )
        analysis_ids.update(
            _ids(
                session,
                select(Suggestion.analysis_id)
                .join(SuggestionFact, SuggestionFact.suggestion_id == Suggestion.id)
                .where(SuggestionFact.career_fact_id.in_(unsupported_fact_ids)),
            )
        )

    counts, conversation_ids = _analysis_dependencies(session, analysis_ids)
    counts["resume_comparisons"] = counts.get("resume_comparisons", 0) + (
        _delete_count(
            session,
            ResumeVersionComparison,
            (ResumeVersionComparison.left_material_version_id.in_(version_ids))
            | (ResumeVersionComparison.right_material_version_id.in_(version_ids)),
        )
        if version_ids
        else 0
    )
    if evidence_ids:
        counts["fact_evidence_links"] = _delete_count(
            session,
            CareerFactEvidence,
            CareerFactEvidence.evidence_id.in_(evidence_ids),
        )

    facts_to_delete: set[UUID] = set()
    invalidated_fact_ids: set[UUID] = set()
    if unsupported_fact_ids:
        facts = list(
            session.scalars(
                select(CareerFact).where(CareerFact.id.in_(unsupported_fact_ids))
            )
        )
        for fact in facts:
            if (
                fact.source_type == CareerFactSourceType.MATERIAL_EXTRACTION
                and fact.review_status
                in {CareerFactReviewStatus.CANDIDATE, CareerFactReviewStatus.REJECTED}
            ):
                facts_to_delete.add(fact.id)
            else:
                fact.support_status = CareerFactSupportStatus.NEEDS_REVIEW
                fact.enabled = False
                fact.extraction_run_id = None
                fact.revision += 1
                invalidated_fact_ids.add(fact.id)
    if extraction_run_ids:
        session.execute(
            update(CareerFact)
            .where(CareerFact.extraction_run_id.in_(extraction_run_ids))
            .values(extraction_run_id=None)
            .execution_options(synchronize_session=False)
        )
    if facts_to_delete:
        counts["fact_reviews"] = _delete_count(
            session, FactReview, FactReview.career_fact_id.in_(facts_to_delete)
        )
        counts["career_facts"] = _delete_count(
            session, CareerFact, CareerFact.id.in_(facts_to_delete)
        )
    if extraction_run_ids:
        counts["fact_extraction_runs"] = _delete_count(
            session, FactExtractionRun, FactExtractionRun.id.in_(extraction_run_ids)
        )
    if evidence_ids:
        counts["evidence"] = _delete_count(session, Evidence, Evidence.id.in_(evidence_ids))

    material.active_version_id = None
    material.status = MaterialStatus.DELETED
    counts["materials"] = 1
    session.flush()
    if version_ids:
        counts["material_versions"] = _delete_count(
            session, MaterialVersion, MaterialVersion.id.in_(version_ids)
        )
    profile = session.get(Profile, DEFAULT_PROFILE_ID)
    if profile is not None:
        profile.corpus_revision += 1
    session.flush()
    return DeletionResult(
        resource_type="material",
        resource_id=material.id,
        deleted_counts=counts,
        invalidated_fact_ids=sorted(invalidated_fact_ids, key=str),
        invalidated_conversation_ids=sorted(conversation_ids, key=str),
    )


def delete_job(session: Session, job_id: UUID) -> DeletionResult:
    _ensure_no_running_agent(session)
    job = session.scalar(
        select(JobDescription).where(
            JobDescription.id == job_id,
            JobDescription.profile_id == DEFAULT_PROFILE_ID,
        ).with_for_update()
    )
    if job is None:
        raise ResourceNotFoundError("未找到该目标岗位。")
    version_ids = _ids(
        session,
        select(JobDescriptionVersion.id).where(
            JobDescriptionVersion.job_description_id == job.id
        ),
    )
    requirement_ids = (
        _ids(
            session,
            select(Requirement.id).where(Requirement.jd_version_id.in_(version_ids)),
        )
        if version_ids
        else set()
    )
    analysis_ids = (
        _ids(session, select(Analysis.id).where(Analysis.jd_version_id.in_(version_ids)))
        if version_ids
        else set()
    )
    counts, conversation_ids = _analysis_dependencies(session, analysis_ids)
    if requirement_ids:
        counts["requirements"] = _delete_count(
            session, Requirement, Requirement.id.in_(requirement_ids)
        )
    job.active_version_id = None
    session.flush()
    if version_ids:
        counts["job_versions"] = _delete_count(
            session, JobDescriptionVersion, JobDescriptionVersion.id.in_(version_ids)
        )
    counts["jobs"] = _delete_count(
        session, JobDescription, JobDescription.id == job.id
    )
    session.flush()
    return DeletionResult(
        resource_type="job_description",
        resource_id=job_id,
        deleted_counts=counts,
        invalidated_conversation_ids=sorted(conversation_ids, key=str),
    )
