from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.domain import GuardOverallStatus
from app.db.models import DEFAULT_PROFILE_ID, Analysis, CareerFact, Evidence, Match, MatchConclusion, MatchEvidence, MatchFact, Profile, Suggestion, SuggestionDecision, SuggestionEvidence, SuggestionFact, SuggestionFeedback, SuggestionGenerationStatus, SuggestionType
from app.providers.moonshot import ProviderError, generate_suggestion


class SuggestionNotFoundError(Exception):
    pass


class InvalidSuggestionOperationError(Exception):
    pass


def list_suggestions(session: Session, analysis_id: UUID) -> list[Suggestion]:
    return list(session.scalars(select(Suggestion).where(
        Suggestion.profile_id == DEFAULT_PROFILE_ID, Suggestion.analysis_id == analysis_id,
    ).order_by(Suggestion.created_at.desc())))


def get_suggestion(session: Session, suggestion_id: UUID) -> Suggestion:
    suggestion = session.scalar(select(Suggestion).where(
        Suggestion.id == suggestion_id, Suggestion.profile_id == DEFAULT_PROFILE_ID,
    ))
    if suggestion is None:
        raise SuggestionNotFoundError
    return suggestion


def suggestion_facts(session: Session, suggestion_id: UUID):
    return list(session.execute(select(SuggestionFact, CareerFact).join(CareerFact, CareerFact.id == SuggestionFact.career_fact_id).where(SuggestionFact.suggestion_id == suggestion_id)).tuples())


def suggestion_evidence(session: Session, suggestion_id: UUID):
    return list(session.execute(select(SuggestionEvidence, Evidence).join(Evidence, Evidence.id == SuggestionEvidence.evidence_id).where(SuggestionEvidence.suggestion_id == suggestion_id)).tuples())


def suggestion_feedback(session: Session, suggestion_id: UUID) -> list[SuggestionFeedback]:
    return list(session.scalars(select(SuggestionFeedback).where(SuggestionFeedback.suggestion_id == suggestion_id).order_by(SuggestionFeedback.created_at)))


def suggestion_history(session: Session, suggestion_id: UUID) -> list[Suggestion]:
    """Return the immutable ancestor chain ending at the selected revision."""
    current = get_suggestion(session, suggestion_id)
    history = [current]
    visited = {current.id}
    while current.supersedes_suggestion_id is not None:
        current = get_suggestion(session, current.supersedes_suggestion_id)
        if current.id in visited:
            raise InvalidSuggestionOperationError("建议版本链存在循环引用。")
        visited.add(current.id)
        history.append(current)
    history.reverse()
    return history


def suggestion_stale_reasons(
    session: Session,
    suggestion: Suggestion,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> list[str]:
    reasons: list[str] = []
    is_targeted = bool(suggestion.target_locator_json or suggestion.target_text_hash)
    if not is_targeted:
        return reasons
    profile = session.get(Profile, profile_id)
    if (
        suggestion.preference_revision is not None
        and profile is not None
        and suggestion.preference_revision != profile.preference_revision
    ):
        reasons.append("preference_revision_changed")
    analysis = session.scalar(select(Analysis).where(
        Analysis.id == suggestion.analysis_id,
        Analysis.profile_id == profile_id,
    ))
    if analysis is None or (
        profile is not None and analysis.corpus_revision != profile.corpus_revision
    ):
        reasons.append("corpus_revision_changed")
    evidence_id = (suggestion.target_locator_json or {}).get("evidence_id")
    try:
        target_id = UUID(str(evidence_id)) if evidence_id else None
    except ValueError:
        target_id = None
    target = session.scalar(
        select(Evidence).where(
            Evidence.id == target_id,
            Evidence.profile_id == profile_id,
            Evidence.material_version_id == suggestion.target_material_version_id,
            Evidence.enabled.is_(True),
        )
    ) if target_id else None
    if target is None:
        reasons.append("target_missing")
    elif suggestion.target_text_hash and target.text_hash != suggestion.target_text_hash:
        reasons.append("target_text_changed")
    return reasons


def record_feedback(session: Session, *, suggestion_id: UUID, action: SuggestionDecision, final_text: str | None, reason: str | None, idempotency_key: str | None = None) -> SuggestionFeedback:
    suggestion = get_suggestion(session, suggestion_id)
    if action == SuggestionDecision.PENDING:
        raise ValueError("pending 不是用户反馈动作。")
    if action == SuggestionDecision.ACCEPTED:
        final_text = suggestion.proposed_text
    if action == SuggestionDecision.EDITED_ACCEPTED and not final_text:
        raise ValueError("编辑后采纳必须提供最终文本。")
    if (
        action == SuggestionDecision.EDITED_ACCEPTED
        and suggestion.target_text_hash
        and final_text.strip() != suggestion.proposed_text.strip()
    ):
        raise ValueError(
            "定点建议的编辑稿必须先在 Career Copilot 中生成新版本并通过 Evidence Guard，再采纳新版本。"
        )
    if idempotency_key:
        existing = session.scalar(select(SuggestionFeedback).where(
            SuggestionFeedback.profile_id == DEFAULT_PROFILE_ID,
            SuggestionFeedback.idempotency_key == idempotency_key,
        ))
        if existing is not None:
            if existing.suggestion_id != suggestion_id or existing.action != action or existing.final_text != final_text or existing.reason != reason:
                raise ValueError("该幂等键已用于不同的建议反馈。")
            return existing
    if suggestion.current_decision != SuggestionDecision.PENDING:
        raise ValueError("该建议已经提交过反馈。")
    if session.scalar(select(Suggestion.id).where(
        Suggestion.profile_id == suggestion.profile_id,
        Suggestion.match_id == suggestion.match_id,
        Suggestion.target_material_version_id == suggestion.target_material_version_id,
        Suggestion.target_text_hash == suggestion.target_text_hash,
        Suggestion.revision > suggestion.revision,
        Suggestion.guard_status == GuardOverallStatus.PASS,
    )):
        raise ValueError("该建议已有更新版本，请对最新版本提交反馈。")
    stale_reasons = suggestion_stale_reasons(session, suggestion)
    if stale_reasons:
        raise ValueError("建议依赖已变化，请重新生成后再提交反馈。")
    if suggestion.guard_status not in {None, GuardOverallStatus.PASS}:
        raise ValueError("未通过 Evidence Guard 的建议不能提交为最终反馈。")
    feedback = SuggestionFeedback(
        id=uuid4(), profile_id=DEFAULT_PROFILE_ID, suggestion_id=suggestion.id,
        action=action, final_text=final_text, reason=reason, idempotency_key=idempotency_key,
    )
    session.add(feedback)
    suggestion.current_decision = action
    session.flush()
    return feedback


def create_suggestion(session: Session, *, match_id: UUID, suggestion_type: SuggestionType) -> Suggestion:
    match = session.scalar(select(Match).where(Match.id == match_id, Match.profile_id == DEFAULT_PROFILE_ID))
    if match is None:
        raise SuggestionNotFoundError
    supported = {MatchConclusion.FULLY_SUPPORTED, MatchConclusion.PARTIALLY_SUPPORTED}
    if suggestion_type in {SuggestionType.REWRITE_PROJECT, SuggestionType.SKILL_POSITIONING} and match.conclusion not in supported:
        raise InvalidSuggestionOperationError("证据缺口或待澄清的 Match 只能生成补强行动，不可生成简历表述。")
    if suggestion_type == SuggestionType.GAP_ACTION and match.conclusion in supported:
        raise InvalidSuggestionOperationError("已有充分或部分支持时，请生成材料表述建议。")
    fact_rows = list(session.execute(select(MatchFact, CareerFact).join(CareerFact, CareerFact.id == MatchFact.career_fact_id).where(MatchFact.match_id == match.id)).tuples())
    evidence_rows = list(session.execute(select(MatchEvidence, Evidence).join(Evidence, Evidence.id == MatchEvidence.evidence_id).where(MatchEvidence.match_id == match.id)).tuples())
    output = generate_suggestion(
        suggestion_type=suggestion_type,
        requirement={"id": str(match.requirement_id)},
        match={"conclusion": match.conclusion.value, "reason": match.reason, "expression_boundary": match.expression_boundary_json},
        facts=[{"id":str(fact.id),"statement":fact.statement} for _, fact in fact_rows],
        evidence=[{"id":str(evidence.id),"text":evidence.text} for _, evidence in evidence_rows],
    )
    forbidden = [str(item).lower() for item in match.expression_boundary_json.get("forbidden", [])]
    if any(item and item in output.proposed_text.lower() for item in forbidden):
        raise InvalidSuggestionOperationError("生成结果触碰了当前 Match 的禁止表达边界。")
    target_material_version_id = session.scalar(select(Analysis.target_material_version_id).where(Analysis.id == match.analysis_id))
    if target_material_version_id is None:
        raise InvalidSuggestionOperationError("当前 Match 缺少对应的分析快照。")
    suggestion = Suggestion(id=uuid4(),profile_id=DEFAULT_PROFILE_ID,analysis_id=match.analysis_id,requirement_id=match.requirement_id,match_id=match.id,target_material_version_id=target_material_version_id,suggestion_type=suggestion_type,original_text=None,proposed_text=output.proposed_text,rationale=output.rationale,expression_boundary_snapshot_json=match.expression_boundary_json,generation_status=SuggestionGenerationStatus.READY,current_decision=SuggestionDecision.PENDING,prompt_version="suggestion-v1",model_config_json={"provider":"moonshot"},requested_changes_json=[],change_summary=None)
    session.add(suggestion);session.flush()
    session.add_all(SuggestionFact(suggestion_id=suggestion.id,career_fact_id=fact.id,role=link.role) for link,fact in fact_rows)
    session.add_all(SuggestionEvidence(suggestion_id=suggestion.id,evidence_id=evidence.id,role=link.role) for link,evidence in evidence_rows)
    session.flush()
    return suggestion
