from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    AnalysisStatus,
    CareerFact,
    CareerFactEvidence,
    CareerFactReviewStatus,
    CareerFactSupportStatus,
    CareerFactSourceType,
    Evidence,
    JobDescriptionVersion,
    Match,
    MatchConclusion,
    MatchEvidence,
    MatchFact,
    MaterialVersion,
    Profile,
    Requirement,
    RequirementUserStatus,
)
from app.providers.moonshot import ProviderError, evaluate_requirement_match
from app.core.config import settings

POLICY_VERSION = "evidence-match-v1"


class AnalysisNotFoundError(Exception):
    pass


def _active_facts(session: Session) -> list[CareerFact]:
    return list(session.scalars(
        select(CareerFact).where(
            CareerFact.profile_id == DEFAULT_PROFILE_ID,
            CareerFact.enabled.is_(True),
            CareerFact.review_status.in_([
                CareerFactReviewStatus.CONFIRMED,
                CareerFactReviewStatus.EDITED_CONFIRMED,
            ]),
            CareerFact.support_status == CareerFactSupportStatus.VALID,
        )
    ))


def _fact_evidence(session: Session, fact_ids: list[UUID]) -> dict[UUID, list[Evidence]]:
    if not fact_ids:
        return {}
    rows = session.execute(
        select(CareerFactEvidence.career_fact_id, Evidence)
        .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
        .where(
            CareerFactEvidence.career_fact_id.in_(fact_ids),
            Evidence.enabled.is_(True),
            Evidence.profile_id == DEFAULT_PROFILE_ID,
        )
    ).all()
    output: dict[UUID, list[Evidence]] = {}
    for fact_id, evidence in rows:
        output.setdefault(fact_id, []).append(evidence)
    return output


def _select_candidates(requirement: Requirement, facts: list[CareerFact]) -> list[CareerFact]:
    """A transparent first-stage recall policy; the model only judges recalled evidence."""
    needles = {str(word).lower().strip() for word in requirement.keywords if str(word).strip()}
    needles.update(word.lower() for word in requirement.statement.split() if len(word) >= 3)
    if not needles:
        return facts[:6]

    scored: list[tuple[int, CareerFact]] = []
    for fact in facts:
        haystack = f"{fact.statement} {fact.attributes_json}".lower()
        score = sum(1 for word in needles if word in haystack)
        if score:
            scored.append((score, fact))
    return [fact for _, fact in sorted(scored, key=lambda item: item[0], reverse=True)[:4]]


def _gap_match(session: Session, analysis: Analysis, requirement: Requirement) -> Match:
    match = Match(
        id=uuid4(), profile_id=DEFAULT_PROFILE_ID, analysis_id=analysis.id,
        requirement_id=requirement.id, conclusion=MatchConclusion.EVIDENCE_GAP,
        sufficiency="insufficient", reason="已确认职业档案中未检索到可支撑该要求的事实与原始证据。",
        expression_boundary_json={"allowed": [], "forbidden": ["不得将该要求表述为已具备的经历或能力"]},
        clarification_question="你是否有与该要求相关、但尚未导入或尚未确认的真实经历？",
        input_snapshot_json={"requirement": requirement.statement, "requirement_revision": requirement.revision, "facts": [], "evidence": []},
    )
    session.add(match)
    return match


def create_analysis(session: Session, *, jd_version_id: UUID, target_material_version_id: UUID) -> Analysis:
    version = session.scalar(select(JobDescriptionVersion).where(
        JobDescriptionVersion.id == jd_version_id,
        JobDescriptionVersion.profile_id == DEFAULT_PROFILE_ID,
    ))
    target = session.scalar(select(MaterialVersion).where(
        MaterialVersion.id == target_material_version_id,
        MaterialVersion.profile_id == DEFAULT_PROFILE_ID,
    ))
    if version is None or target is None:
        raise ValueError("JD 版本或目标材料版本不存在，或不属于当前职业档案。")

    profile = session.scalar(select(Profile).where(Profile.id == DEFAULT_PROFILE_ID))
    requirements = list(session.scalars(select(Requirement).where(
        Requirement.profile_id == DEFAULT_PROFILE_ID,
        Requirement.jd_version_id == jd_version_id,
        Requirement.user_status != RequirementUserStatus.IGNORED,
    ).order_by(Requirement.created_at)))
    if not requirements:
        raise ValueError("该 JD 尚未提取可分析的岗位要求。")

    analysis = Analysis(
        id=uuid4(), profile_id=DEFAULT_PROFILE_ID, jd_version_id=jd_version_id,
        target_material_version_id=target_material_version_id,
        corpus_revision=profile.corpus_revision if profile else 0,
        policy_version=POLICY_VERSION,
        model_config_json={"provider": settings.llm_provider, "model": settings.moonshot_model, "stage": "requirement_match"},
        status=AnalysisStatus.RUNNING,
    )
    session.add(analysis)
    session.flush()

    facts = _active_facts(session)
    evidence_by_fact = _fact_evidence(session, [fact.id for fact in facts])
    for requirement in requirements:
        candidates = _select_candidates(requirement, facts)
        usable = [fact for fact in candidates if evidence_by_fact.get(fact.id) or fact.source_type == CareerFactSourceType.CLARIFICATION]
        if not usable:
            _gap_match(session, analysis, requirement)
            continue

        clarification_only = [fact for fact in usable if fact.source_type == CareerFactSourceType.CLARIFICATION and not evidence_by_fact.get(fact.id)]
        evidence_backed = [fact for fact in usable if evidence_by_fact.get(fact.id)]
        if clarification_only and not evidence_backed:
            match = Match(
                id=uuid4(), profile_id=DEFAULT_PROFILE_ID, analysis_id=analysis.id,
                requirement_id=requirement.id, conclusion=MatchConclusion.PARTIALLY_SUPPORTED,
                sufficiency="partial",
                reason="存在用户显式确认的相关澄清事实，但没有材料 Evidence；只能按用户声明边界保守表达。",
                expression_boundary_json={
                    "allowed": ["可转述用户确认的事实，不得扩大职责、规模、结果或熟练度"],
                    "forbidden": ["不得补造用户声明中不存在的指标、生产规模或主导程度"],
                },
                clarification_question="是否有可导入的原始材料，用于进一步提高该事实的证据强度？",
                input_snapshot_json={"requirement": requirement.statement, "requirement_revision": requirement.revision, "facts": [str(item.id) for item in clarification_only], "evidence": [], "source": "user_confirmed_clarification"},
            )
            session.add(match)
            session.flush()
            session.add_all(MatchFact(match_id=match.id, career_fact_id=fact.id, role="user_confirmed") for fact in clarification_only)
            continue

        evidence = []
        for fact in usable[:4]:
            evidence.extend(evidence_by_fact.get(fact.id, [])[:2])
        evidence = evidence[:6]
        decision = evaluate_requirement_match(
            requirement={
                "statement": requirement.statement,
                "importance": requirement.importance.value,
                "capability_dimension": requirement.capability_dimension.value,
            },
            facts=[{"id": str(fact.id), "statement": fact.statement, "attributes": fact.attributes_json} for fact in usable],
            evidence=[{"id": str(item.id), "text": item.text} for item in evidence],
        )
        valid_facts = {str(fact.id): fact.id for fact in usable}
        valid_evidence = {str(item.id): item.id for item in evidence}
        selected_fact_ids = {valid_facts[item] for item in decision.fact_ids if item in valid_facts}
        selected_evidence_ids = {valid_evidence[item] for item in decision.evidence_ids if item in valid_evidence}
        clarification_ids = {fact.id for fact in usable if fact.source_type == CareerFactSourceType.CLARIFICATION}
        clarification_only_selection = bool(selected_fact_ids) and selected_fact_ids.issubset(clarification_ids)
        supports_claim = decision.conclusion in {
            MatchConclusion.FULLY_SUPPORTED,
            MatchConclusion.PARTIALLY_SUPPORTED,
        }
        if not selected_fact_ids or (not selected_evidence_ids and not clarification_only_selection) or not supports_claim:
            _gap_match(session, analysis, requirement)
            continue
        expression_boundary = dict(decision.expression_boundary)
        if clarification_only_selection:
            expression_boundary["forbidden"] = list(dict.fromkeys([
                *expression_boundary.get("forbidden", []),
                "不得超出用户已确认 clarification Fact 的原始措辞强度",
                "不得补造指标、规模或主导程度",
            ]))
        match = Match(
            id=uuid4(), profile_id=DEFAULT_PROFILE_ID, analysis_id=analysis.id,
            requirement_id=requirement.id, conclusion=decision.conclusion,
            sufficiency=decision.sufficiency, reason=decision.reason,
            expression_boundary_json=expression_boundary,
            clarification_question=decision.clarification_question,
            input_snapshot_json={"requirement": requirement.statement, "requirement_revision": requirement.revision, "facts": [str(x) for x in selected_fact_ids], "evidence": [str(x) for x in selected_evidence_ids]},
        )
        session.add(match)
        session.flush()
        session.add_all(MatchFact(match_id=match.id, career_fact_id=fact_id, role="supporting") for fact_id in selected_fact_ids)
        session.add_all(MatchEvidence(match_id=match.id, evidence_id=evidence_id, role="direct") for evidence_id in selected_evidence_ids)

    analysis.status = AnalysisStatus.COMPLETED
    analysis.completed_at = datetime.now(timezone.utc)
    session.flush()
    return analysis


def get_analysis(session: Session, analysis_id: UUID) -> Analysis:
    result = session.scalar(select(Analysis).where(
        Analysis.id == analysis_id, Analysis.profile_id == DEFAULT_PROFILE_ID,
    ))
    if result is None:
        raise AnalysisNotFoundError
    return result


def list_analyses(session: Session, *, jd_version_id: UUID | None = None) -> list[Analysis]:
    query = select(Analysis).where(Analysis.profile_id == DEFAULT_PROFILE_ID)
    if jd_version_id is not None:
        query = query.where(Analysis.jd_version_id == jd_version_id)
    return list(session.scalars(query.order_by(Analysis.created_at.desc())))


def analysis_matches(session: Session, analysis_id: UUID) -> list[tuple[Match, list[tuple[MatchFact, CareerFact]], list[tuple[MatchEvidence, Evidence]]]]:
    matches = list(session.scalars(select(Match).where(Match.analysis_id == analysis_id).order_by(Match.created_at)))
    output = []
    for match in matches:
        facts = list(session.execute(select(MatchFact, CareerFact).join(CareerFact, CareerFact.id == MatchFact.career_fact_id).where(MatchFact.match_id == match.id)).tuples())
        evidence = list(session.execute(select(MatchEvidence, Evidence).join(Evidence, Evidence.id == MatchEvidence.evidence_id).where(MatchEvidence.match_id == match.id)).tuples())
        output.append((match, facts, evidence))
    return output
