import re
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.copilot.db_models import PreferenceRule
from app.copilot.domain import AgentIntent, AgentRunState, ToolPermissionLevel
from app.copilot.tools.registry import registry
from app.copilot.tools.types import ToolError, ToolExecutionContext, ToolResult, ToolSpec, ToolUsage
from app.db.models import (
    Analysis,
    CareerFact,
    CareerFactEvidence,
    CareerFactReviewStatus,
    CareerFactSupportStatus,
    Evidence,
    FactEvidenceSupportType,
    Match,
    MatchEvidence,
    MatchFact,
    Material,
    MaterialKind,
    MaterialStatus,
    MaterialVersion,
    MaterialVersionStatus,
    Profile,
    Requirement,
    Suggestion,
    SuggestionDecision,
    SuggestionEvidence,
    SuggestionFact,
    SuggestionGenerationStatus,
    SuggestionType,
)
from app.providers.moonshot import (
    answer_evidence_question,
    generate_targeted_copilot_suggestion,
    resolve_resume_target as resolve_resume_target_with_model,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResumeVersionInput(StrictModel):
    material_version_id: UUID


class ResumeVersionOutput(StrictModel):
    material_id: UUID
    material_version_id: UUID
    display_name: str
    version_no: int
    content_hash: str
    parser_version: str
    is_active: bool
    blocks: list[dict[str, Any]]


class ResolveTargetInput(StrictModel):
    material_version_id: UUID
    target_description: str = Field(min_length=1, max_length=4000)
    locator_hint: dict[str, Any] | None = None


class ResolveTargetOutput(StrictModel):
    status: str
    evidence_id: UUID | None = None
    candidates: list[dict[str, Any]]
    reason: str


class TargetTextInput(StrictModel):
    material_version_id: UUID
    evidence_id: UUID
    expected_text_hash: str | None = None


class TargetTextOutput(StrictModel):
    evidence_id: UUID
    current_text: str
    canonical_locator: dict[str, Any]
    text_hash: str
    surrounding_heading: list[str]


class AnalysisInput(StrictModel):
    analysis_id: UUID


class AnalysisOutput(StrictModel):
    analysis_id: UUID
    jd_version_id: UUID
    target_material_version_id: UUID
    corpus_revision: int
    status: str
    stale_reasons: list[str]


class MatchesInput(StrictModel):
    analysis_id: UUID


class MatchesOutput(StrictModel):
    matches: list[dict[str, Any]]


class SearchClaimsInput(StrictModel):
    query: str = Field(min_length=1, max_length=8000)
    requirement_ids: list[UUID] = Field(default_factory=list)
    preferred_material_version_id: UUID | None = None
    limit: int = Field(default=6, ge=1, le=20)


class SearchClaimsOutput(StrictModel):
    facts: list[dict[str, Any]]


class ExpandEvidenceInput(StrictModel):
    fact_ids: list[UUID] = Field(min_length=1, max_length=20)
    max_items: int = Field(default=12, ge=1, le=30)


class ExpandEvidenceOutput(StrictModel):
    evidence: list[dict[str, Any]]
    truncated: bool


class GenerateTargetedSuggestionInput(StrictModel):
    analysis_id: UUID
    match_id: UUID
    target_material_version_id: UUID
    target_evidence_id: UUID
    expected_text_hash: str
    fact_ids: list[UUID]
    evidence_ids: list[UUID]
    user_request: str
    rewrite_constraints: list[str] = Field(default_factory=list)
    supersedes_suggestion_id: UUID | None = None


class GenerateTargetedSuggestionOutput(StrictModel):
    suggestion_id: UUID
    proposed_text: str
    problem: str
    action: str
    rationale: str
    missing_information: list[str]
    claims: list[dict[str, Any]]


class EvidenceAnswerInput(StrictModel):
    question: str
    fact_ids: list[UUID]
    evidence_ids: list[UUID]


class EvidenceAnswerResult(StrictModel):
    answer: str
    limitations: list[str]
    claims: list[dict[str, Any]]


READ_INTENTS = frozenset(
    {
        AgentIntent.TARGETED_RESUME_ADVICE,
        AgentIntent.EVIDENCE_QA,
        AgentIntent.JD_COLLABORATION,
    }
)
READ_STATES = frozenset({AgentRunState.PLANNING, AgentRunState.RETRIEVING})


def _resume_version(ctx: ToolExecutionContext, args: ResumeVersionInput) -> ToolResult[ResumeVersionOutput]:
    row = ctx.session.execute(
        select(MaterialVersion, Material)
        .join(Material, Material.id == MaterialVersion.material_id)
        .where(
            MaterialVersion.id == args.material_version_id,
            MaterialVersion.profile_id == ctx.profile_id,
            Material.kind == MaterialKind.RESUME,
            Material.status == MaterialStatus.ACTIVE,
            MaterialVersion.status == MaterialVersionStatus.READY,
        )
    ).first()
    if row is None:
        return ToolResult.failure(version="v1", error=ToolError(code="NOT_FOUND", message="未找到可用的简历版本。"))
    version, material = row
    evidence = list(ctx.session.scalars(select(Evidence).where(
        Evidence.profile_id == ctx.profile_id,
        Evidence.material_version_id == version.id,
        Evidence.enabled.is_(True),
    ).order_by(Evidence.created_at, Evidence.id)))
    blocks = [{"evidence_id": str(item.id), "kind": item.kind.value, "text_preview": item.text[:240], "text_hash": item.text_hash, "locator": item.locator_json} for item in evidence]
    data = ResumeVersionOutput(material_id=material.id, material_version_id=version.id, display_name=material.display_name, version_no=version.version_no, content_hash=version.content_hash, parser_version=version.parser_version, is_active=material.active_version_id == version.id, blocks=blocks)
    return ToolResult.success(version="v1", data=data, usage=ToolUsage(items=len(blocks), characters=sum(len(x["text_preview"]) for x in blocks)))


def _resolve_target(ctx: ToolExecutionContext, args: ResolveTargetInput) -> ToolResult[ResolveTargetOutput]:
    evidence = list(ctx.session.scalars(select(Evidence).where(
        Evidence.profile_id == ctx.profile_id,
        Evidence.material_version_id == args.material_version_id,
        Evidence.enabled.is_(True),
    ).order_by(Evidence.created_at, Evidence.id)))
    candidates = [{"evidence_id": str(item.id), "text": item.text[:500], "kind": item.kind.value, "locator": item.locator_json} for item in evidence[:80]]
    hinted_id = str((args.locator_hint or {}).get("evidence_id") or "")
    hinted = next((item for item in evidence if str(item.id) == hinted_id), None)
    if hinted is not None:
        data = ResolveTargetOutput(
            status="resolved",
            evidence_id=hinted.id,
            candidates=[{"evidence_id": hinted.id, "text_preview": hinted.text[:240], "locator": hinted.locator_json, "text_hash": hinted.text_hash}],
            reason="使用已校验的简历入口定位目标。",
        )
        return ToolResult.success(version="v1", data=data, usage=ToolUsage(items=1, characters=len(hinted.text)))
    decision = resolve_resume_target_with_model(query=args.target_description, candidates=candidates, locator_hint=args.locator_hint)
    valid = {str(item.id): item for item in evidence}
    resolved = valid.get(decision.evidence_id or "") if decision.status == "resolved" else None
    candidate_ids = [item for item in decision.candidate_ids if item in valid]
    if resolved is None and decision.status == "resolved":
        decision.status = "not_found"
    output_candidates = [{"evidence_id": valid[item].id, "text_preview": valid[item].text[:240], "locator": valid[item].locator_json, "text_hash": valid[item].text_hash} for item in candidate_ids[:5]]
    if resolved is not None:
        output_candidates = [{"evidence_id": resolved.id, "text_preview": resolved.text[:240], "locator": resolved.locator_json, "text_hash": resolved.text_hash}]
    data = ResolveTargetOutput(status=decision.status, evidence_id=resolved.id if resolved else None, candidates=output_candidates, reason=decision.reason)
    return ToolResult.success(version="v1", data=data, usage=ToolUsage(items=len(candidates), characters=sum(len(x["text"]) for x in candidates)))


def _target_text(ctx: ToolExecutionContext, args: TargetTextInput) -> ToolResult[TargetTextOutput]:
    evidence = ctx.session.scalar(select(Evidence).where(Evidence.id == args.evidence_id, Evidence.profile_id == ctx.profile_id, Evidence.material_version_id == args.material_version_id, Evidence.enabled.is_(True)))
    if evidence is None:
        return ToolResult.failure(version="v1", error=ToolError(code="TARGET_NOT_FOUND", message="目标位置不存在或已失效。"))
    if args.expected_text_hash and args.expected_text_hash != evidence.text_hash:
        return ToolResult.failure(version="v1", error=ToolError(code="TARGET_STALE", message="目标原文已发生变化。"))
    data = TargetTextOutput(evidence_id=evidence.id, current_text=evidence.text, canonical_locator={**evidence.locator_json, "evidence_id": str(evidence.id), "text_hash": evidence.text_hash}, text_hash=evidence.text_hash, surrounding_heading=evidence.locator_json.get("heading_path", []))
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "evidence", "id": str(evidence.id)}], usage=ToolUsage(items=1, characters=len(evidence.text)))


def _get_analysis(ctx: ToolExecutionContext, args: AnalysisInput) -> ToolResult[AnalysisOutput]:
    analysis = ctx.session.scalar(select(Analysis).where(Analysis.id == args.analysis_id, Analysis.profile_id == ctx.profile_id))
    if analysis is None:
        return ToolResult.failure(version="v1", error=ToolError(code="NOT_FOUND", message="未找到 Analysis。"))
    profile = ctx.session.get(Profile, ctx.profile_id)
    stale = []
    if profile and profile.corpus_revision != analysis.corpus_revision:
        stale.append("corpus_revision_changed")
    data = AnalysisOutput(analysis_id=analysis.id, jd_version_id=analysis.jd_version_id, target_material_version_id=analysis.target_material_version_id, corpus_revision=analysis.corpus_revision, status=analysis.status.value, stale_reasons=stale)
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "analysis", "id": str(analysis.id)}])


def _get_matches(ctx: ToolExecutionContext, args: MatchesInput) -> ToolResult[MatchesOutput]:
    rows = ctx.session.execute(select(Match, Requirement).join(Requirement, Requirement.id == Match.requirement_id).where(Match.analysis_id == args.analysis_id, Match.profile_id == ctx.profile_id).order_by(Requirement.importance, Match.created_at)).all()
    matches = []
    for match, requirement in rows:
        fact_ids = list(ctx.session.scalars(select(MatchFact.career_fact_id).where(MatchFact.match_id == match.id)))
        evidence_ids = list(ctx.session.scalars(select(MatchEvidence.evidence_id).where(MatchEvidence.match_id == match.id)))
        matches.append({"id": str(match.id), "requirement_id": str(requirement.id), "requirement": requirement.statement, "importance": requirement.importance.value, "keywords": requirement.keywords, "conclusion": match.conclusion.value, "sufficiency": match.sufficiency, "reason": match.reason, "expression_boundary": match.expression_boundary_json, "clarification_question": match.clarification_question, "fact_ids": [str(item) for item in fact_ids], "evidence_ids": [str(item) for item in evidence_ids]})
    return ToolResult.success(version="v1", data=MatchesOutput(matches=matches), source_refs=[{"type": "match", "id": item["id"]} for item in matches], usage=ToolUsage(items=len(matches)))


def _search_claims(ctx: ToolExecutionContext, args: SearchClaimsInput) -> ToolResult[SearchClaimsOutput]:
    query = args.query.lower()
    requirements = list(ctx.session.scalars(select(Requirement).where(Requirement.id.in_(args.requirement_ids), Requirement.profile_id == ctx.profile_id))) if args.requirement_ids else []
    terms = {word.lower() for word in re.findall(r"[a-z][a-z0-9+.#_-]+|[\u4e00-\u9fff]{2,}", query)}
    for chunk in tuple(terms):
        if re.fullmatch(r"[\u4e00-\u9fff]+", chunk):
            terms.update(chunk[index:index + size] for size in (2, 3, 4) for index in range(max(0, len(chunk) - size + 1)))
    for requirement in requirements:
        terms.update(str(word).lower() for word in requirement.keywords)
        terms.update(word.lower() for word in requirement.statement.split() if len(word) >= 2)
    facts = list(ctx.session.scalars(select(CareerFact).where(
        CareerFact.profile_id == ctx.profile_id,
        CareerFact.enabled.is_(True),
        CareerFact.review_status.in_((CareerFactReviewStatus.CONFIRMED, CareerFactReviewStatus.EDITED_CONFIRMED)),
        CareerFact.support_status == CareerFactSupportStatus.VALID,
    )))
    linked_versions: dict[UUID, set[UUID]] = {}
    if facts:
        for fact_id, material_version_id in ctx.session.execute(
            select(CareerFactEvidence.career_fact_id, Evidence.material_version_id)
            .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
            .where(
                CareerFactEvidence.career_fact_id.in_([fact.id for fact in facts]),
                Evidence.enabled.is_(True),
            )
        ):
            linked_versions.setdefault(fact_id, set()).add(material_version_id)
    scored = []
    for fact in facts:
        haystack = f"{fact.statement} {fact.attributes_json}".lower()
        lexical_score = sum(1 for term in terms if term and term in haystack)
        scope_bonus = 20 if args.preferred_material_version_id in linked_versions.get(fact.id, set()) else 0
        score = lexical_score + scope_bonus
        if lexical_score:
            scored.append((score, fact))
    selected = [fact for _, fact in sorted(scored, key=lambda row: (row[0], row[1].created_at), reverse=True)[:args.limit]]
    data = SearchClaimsOutput(facts=[{"id": str(fact.id), "revision": fact.revision, "statement": fact.statement, "fact_type": fact.fact_type.value, "review_status": fact.review_status.value, "support_status": fact.support_status.value, "source_type": fact.source_type.value} for fact in selected])
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "career_fact", "id": str(fact.id)} for fact in selected], usage=ToolUsage(items=len(selected), characters=sum(len(fact.statement) for fact in selected)))


def _expand_evidence(ctx: ToolExecutionContext, args: ExpandEvidenceInput) -> ToolResult[ExpandEvidenceOutput]:
    rows = ctx.session.execute(select(CareerFactEvidence, Evidence, MaterialVersion, Material).join(Evidence, Evidence.id == CareerFactEvidence.evidence_id).join(MaterialVersion, MaterialVersion.id == Evidence.material_version_id).join(Material, Material.id == MaterialVersion.material_id).where(
        CareerFactEvidence.career_fact_id.in_(args.fact_ids), Evidence.profile_id == ctx.profile_id,
        Evidence.enabled.is_(True), Material.status == MaterialStatus.ACTIVE,
        MaterialVersion.status == MaterialVersionStatus.READY,
        CareerFactEvidence.support_type.in_((FactEvidenceSupportType.DIRECT, FactEvidenceSupportType.PARTIAL)),
    )).all()
    selected = rows[:args.max_items]
    items = [{"id": str(evidence.id), "fact_id": str(link.career_fact_id), "text": evidence.text, "text_hash": evidence.text_hash, "locator": evidence.locator_json, "support_type": link.support_type.value, "material_version_id": str(version.id)} for link, evidence, version, _ in selected]
    data = ExpandEvidenceOutput(evidence=items, truncated=len(rows) > len(selected))
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "evidence", "id": item["id"]} for item in items], usage=ToolUsage(items=len(items), characters=sum(len(item["text"]) for item in items)), truncated=data.truncated)


def _generate(ctx: ToolExecutionContext, args: GenerateTargetedSuggestionInput) -> ToolResult[GenerateTargetedSuggestionOutput]:
    analysis = ctx.session.scalar(select(Analysis).where(Analysis.id == args.analysis_id, Analysis.profile_id == ctx.profile_id, Analysis.target_material_version_id == args.target_material_version_id))
    match_row = ctx.session.execute(select(Match, Requirement).join(Requirement, Requirement.id == Match.requirement_id).where(Match.id == args.match_id, Match.analysis_id == args.analysis_id, Match.profile_id == ctx.profile_id)).first()
    target = ctx.session.scalar(select(Evidence).where(Evidence.id == args.target_evidence_id, Evidence.profile_id == ctx.profile_id, Evidence.material_version_id == args.target_material_version_id, Evidence.enabled.is_(True)))
    if analysis is None or match_row is None or target is None:
        return ToolResult.failure(version="v1", error=ToolError(code="STALE_INPUT", message="建议依赖的目标或分析已失效。"))
    if target.text_hash != args.expected_text_hash:
        return ToolResult.failure(version="v1", error=ToolError(code="TARGET_STALE", message="目标原文已变化。"))
    match, requirement = match_row
    facts = list(ctx.session.scalars(select(CareerFact).where(CareerFact.id.in_(args.fact_ids), CareerFact.profile_id == ctx.profile_id, CareerFact.enabled.is_(True), CareerFact.support_status == CareerFactSupportStatus.VALID)))
    evidence = list(ctx.session.scalars(select(Evidence).where(Evidence.id.in_(args.evidence_ids), Evidence.profile_id == ctx.profile_id, Evidence.enabled.is_(True))))
    preferences = list(ctx.session.scalars(select(PreferenceRule).where(
        PreferenceRule.profile_id == ctx.profile_id,
        PreferenceRule.enabled.is_(True),
    ).order_by(PreferenceRule.created_at)))
    preference_constraints = [f"用户已确认的稳定偏好：{item.rule_text}" for item in preferences]
    output = generate_targeted_copilot_suggestion(
        user_request=args.user_request,
        target={"text": target.text, "locator": target.locator_json, "text_hash": target.text_hash},
        requirement={"id": str(requirement.id), "statement": requirement.statement, "importance": requirement.importance.value},
        match={"id": str(match.id), "conclusion": match.conclusion.value, "reason": match.reason, "expression_boundary": match.expression_boundary_json},
        facts=[{"id": str(fact.id), "statement": fact.statement, "revision": fact.revision} for fact in facts],
        evidence=[{"id": str(item.id), "text": item.text, "text_hash": item.text_hash} for item in evidence],
        rewrite_constraints=[*preference_constraints, *args.rewrite_constraints],
    )
    valid_fact_ids = {str(item.id) for item in facts}
    valid_evidence_ids = {str(item.id) for item in evidence}
    claims = []
    for claim in output.claims:
        claims.append({**claim.model_dump(), "fact_ids": [item for item in claim.fact_ids if item in valid_fact_ids], "evidence_ids": [item for item in claim.evidence_ids if item in valid_evidence_ids]})
    profile = ctx.session.get(Profile, ctx.profile_id)
    previous = ctx.session.scalar(
        select(Suggestion).where(
            Suggestion.id == args.supersedes_suggestion_id,
            Suggestion.profile_id == ctx.profile_id,
        )
    ) if args.supersedes_suggestion_id else None
    if args.supersedes_suggestion_id and previous is None:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="要替代的建议版本不存在。"),
        )
    suggestion = Suggestion(
        id=uuid4(), profile_id=ctx.profile_id, analysis_id=analysis.id,
        requirement_id=requirement.id, match_id=match.id,
        target_material_version_id=target.material_version_id,
        target_locator_json={**target.locator_json, "evidence_id": str(target.id)},
        target_text_hash=target.text_hash,
        preference_revision=profile.preference_revision if profile else 0,
        revision=(previous.revision + 1) if previous else 1,
        suggestion_type=SuggestionType.REWRITE_PROJECT,
        original_text=target.text, proposed_text=output.proposed_text,
        rationale=output.rationale,
        expression_boundary_snapshot_json=match.expression_boundary_json,
        generation_status=SuggestionGenerationStatus.READY,
        current_decision=SuggestionDecision.PENDING,
        prompt_version="copilot-targeted-suggestion-v1",
        model_config_json={"provider": "moonshot", "mode": "career_copilot_c1"},
        requested_changes_json=[*preference_constraints, *args.rewrite_constraints],
        change_summary="按 Evidence Guard 约束进行安全修正" if previous else "初始定点建议",
        supersedes_suggestion_id=args.supersedes_suggestion_id,
    )
    ctx.session.add(suggestion)
    ctx.session.flush()
    used_fact_ids = {UUID(item) for claim in claims for item in claim["fact_ids"]}
    used_evidence_ids = {UUID(item) for claim in claims for item in claim["evidence_ids"]}
    ctx.session.add_all(SuggestionFact(suggestion_id=suggestion.id, career_fact_id=item, role="supporting") for item in used_fact_ids)
    ctx.session.add_all(SuggestionEvidence(suggestion_id=suggestion.id, evidence_id=item, role="direct") for item in used_evidence_ids)
    data = GenerateTargetedSuggestionOutput(suggestion_id=suggestion.id, proposed_text=output.proposed_text, problem=output.problem, action=output.action, rationale=output.rationale, missing_information=output.missing_information, claims=claims)
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "suggestion", "id": str(suggestion.id)}])


def _answer_evidence(ctx: ToolExecutionContext, args: EvidenceAnswerInput) -> ToolResult[EvidenceAnswerResult]:
    facts = list(ctx.session.scalars(select(CareerFact).where(CareerFact.id.in_(args.fact_ids), CareerFact.profile_id == ctx.profile_id, CareerFact.enabled.is_(True), CareerFact.support_status == CareerFactSupportStatus.VALID)))
    evidence = list(ctx.session.scalars(select(Evidence).where(Evidence.id.in_(args.evidence_ids), Evidence.profile_id == ctx.profile_id, Evidence.enabled.is_(True))))
    fact_data = [{"id": str(item.id), "statement": item.statement[:800], "revision": item.revision} for item in facts[:6]]
    evidence_data = [{"id": str(item.id), "text": item.text[:1200], "text_hash": item.text_hash} for item in evidence[:8]]
    output = answer_evidence_question(question=args.question, facts=fact_data, evidence=evidence_data)
    valid_facts = {item["id"] for item in fact_data}
    valid_evidence = {item["id"] for item in evidence_data}
    claims = [{**item.model_dump(), "fact_ids": [ref for ref in item.fact_ids if ref in valid_facts], "evidence_ids": [ref for ref in item.evidence_ids if ref in valid_evidence]} for item in output.claims]
    data = EvidenceAnswerResult(answer=output.answer, limitations=output.limitations, claims=claims)
    return ToolResult.success(version="v1", data=data, source_refs=[{"type": "career_fact", "id": item["id"]} for item in fact_data] + [{"type": "evidence", "id": item["id"]} for item in evidence_data])


def _register(spec: ToolSpec) -> None:
    try:
        registry.register(spec)
    except ValueError:
        pass


for spec in (
    ToolSpec("get_resume_version", "v1", "读取简历版本结构摘要", ResumeVersionInput, ResumeVersionOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, result_size_limit=100000, handler=_resume_version),
    ToolSpec("resolve_resume_target", "v1", "解析用户指定的简历位置", ResolveTargetInput, ResolveTargetOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, timeout_ms=30000, result_size_limit=100000, handler=_resolve_target),
    ToolSpec("get_target_text", "v1", "读取并校验目标原文", TargetTextInput, TargetTextOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, handler=_target_text),
    ToolSpec("get_analysis", "v1", "读取分析快照和失效原因", AnalysisInput, AnalysisOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, handler=_get_analysis),
    ToolSpec("get_matches", "v1", "读取岗位要求匹配结论", MatchesInput, MatchesOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, result_size_limit=100000, handler=_get_matches),
    ToolSpec("search_claims", "v1", "召回可信职业事实", SearchClaimsInput, SearchClaimsOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, handler=_search_claims),
    ToolSpec("expand_evidence", "v1", "展开事实的原始证据", ExpandEvidenceInput, ExpandEvidenceOutput, ToolPermissionLevel.READ, READ_INTENTS, READ_STATES, result_size_limit=100000, handler=_expand_evidence),
    ToolSpec("generate_targeted_suggestion", "v1", "生成并保存定点简历建议", GenerateTargetedSuggestionInput, GenerateTargetedSuggestionOutput, ToolPermissionLevel.TASK_CREATE, frozenset({AgentIntent.TARGETED_RESUME_ADVICE, AgentIntent.JD_COLLABORATION}), frozenset({AgentRunState.EXECUTING}), side_effect=True, idempotency_required=True, timeout_ms=60000, handler=_generate),
    ToolSpec("answer_evidence_question", "v1", "基于可信来源回答职业证据问题", EvidenceAnswerInput, EvidenceAnswerResult, ToolPermissionLevel.READ, frozenset({AgentIntent.EVIDENCE_QA}), frozenset({AgentRunState.EXECUTING}), timeout_ms=60000, handler=_answer_evidence),
):
    _register(spec)
