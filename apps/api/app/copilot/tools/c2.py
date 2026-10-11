from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.copilot.controlled_edit import (
    deterministic_context_trim,
    is_meaningfully_shorter,
    requests_shortening,
    shortening_target,
    visible_length,
)
from app.copilot.db_models import PreferenceRule
from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    GuardOverallStatus,
    ToolPermissionLevel,
)
from app.copilot.tools.registry import registry
from app.copilot.tools.types import (
    ToolError,
    ToolExecutionContext,
    ToolResult,
    ToolSpec,
    ToolUsage,
)
from app.db.models import (
    Analysis,
    CareerFact,
    CareerFactReviewStatus,
    CareerFactSupportStatus,
    Evidence,
    Match,
    MatchEvidence,
    MatchFact,
    Profile,
    Requirement,
    Suggestion,
    SuggestionDecision,
    SuggestionEvidence,
    SuggestionFact,
    SuggestionFeedback,
    SuggestionGenerationStatus,
)
from app.providers.moonshot import RevisedCopilotSuggestionOutput, revise_copilot_suggestion
from app.services.suggestions import record_feedback, suggestion_stale_reasons


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SuggestionContextInput(StrictModel):
    suggestion_id: UUID
    include_match_sources: bool = False


class SuggestionContextOutput(StrictModel):
    suggestion_id: UUID
    revision: int
    supersedes_suggestion_id: UUID | None
    current_decision: str
    guard_status: str | None
    original_text: str | None
    proposed_text: str
    rationale: str
    change_summary: str | None
    analysis_id: UUID
    match_id: UUID
    requirement_id: UUID
    requirement: str
    target_material_version_id: UUID
    target_locator: dict[str, Any]
    target_text_hash: str | None
    preference_revision: int | None
    expression_boundary: dict[str, Any]
    facts: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    stale_reasons: list[str]
    has_newer_revision: bool


class ReviseSuggestionInput(StrictModel):
    suggestion_id: UUID
    expected_revision: int = Field(ge=1)
    expected_target_hash: str
    requested_changes: list[str] = Field(min_length=1, max_length=8)
    rewrite_constraints: list[str] = Field(default_factory=list, max_length=20)
    guard_repair: bool = False
    allow_source_refresh: bool = False
    allow_preference_refresh: bool = False
    allow_corpus_refresh: bool = False
    analysis_id_override: UUID | None = None
    match_id_override: UUID | None = None


class ReviseSuggestionOutput(StrictModel):
    suggestion_id: UUID
    supersedes_suggestion_id: UUID
    revision: int
    proposed_text: str
    rationale: str
    change_summary: str
    claims: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    evidence: list[dict[str, Any]]


class SuggestionFeedbackInput(StrictModel):
    suggestion_id: UUID
    expected_decision: str = "pending"
    action: str
    final_text: str | None = Field(default=None, min_length=1, max_length=10_000)
    reason: str | None = Field(default=None, max_length=2_000)


class SuggestionFeedbackOutput(StrictModel):
    feedback_id: UUID
    suggestion_id: UUID
    decision: str


COLLABORATION_INTENTS = frozenset({AgentIntent.SUGGESTION_COLLABORATION})
CONTEXT_STATES = frozenset(
    {AgentRunState.PLANNING, AgentRunState.RETRIEVING, AgentRunState.EXECUTING}
)
STRONG_TERMS = ("精通", "主导", "全面负责", "独立负责", "显著提升", "大幅提升")


def _context_labels(locator: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for key in ("project_name", "section", "title"):
        value = locator.get(key)
        if isinstance(value, str):
            labels.append(value)
    heading_path = locator.get("heading_path") or []
    if isinstance(heading_path, list):
        labels.extend(item for item in heading_path if isinstance(item, str))
    return labels


def _context(
    ctx: ToolExecutionContext,
    suggestion_id: UUID,
    *,
    for_update: bool = False,
    include_match_sources: bool = False,
) -> SuggestionContextOutput | None:
    statement = select(Suggestion).where(
        Suggestion.id == suggestion_id,
        Suggestion.profile_id == ctx.profile_id,
    )
    if for_update:
        statement = statement.with_for_update()
    suggestion = ctx.session.scalar(statement)
    if suggestion is None:
        return None
    match_row = ctx.session.execute(
        select(Match, Requirement)
        .join(Requirement, Requirement.id == Match.requirement_id)
        .where(
            Match.id == suggestion.match_id,
            Match.profile_id == ctx.profile_id,
            Requirement.profile_id == ctx.profile_id,
        )
    ).first()
    if match_row is None:
        return None
    match, requirement = match_row
    current_fact_rows = ctx.session.execute(
        select(SuggestionFact, CareerFact)
        .join(CareerFact, CareerFact.id == SuggestionFact.career_fact_id)
        .where(SuggestionFact.suggestion_id == suggestion.id)
    ).all()
    current_evidence_rows = ctx.session.execute(
        select(SuggestionEvidence, Evidence)
        .join(Evidence, Evidence.id == SuggestionEvidence.evidence_id)
        .where(SuggestionEvidence.suggestion_id == suggestion.id)
    ).all()
    fact_rows = current_fact_rows
    evidence_rows = current_evidence_rows
    if include_match_sources:
        refreshed_facts = ctx.session.execute(
            select(MatchFact, CareerFact)
            .join(CareerFact, CareerFact.id == MatchFact.career_fact_id)
            .where(
                MatchFact.match_id == suggestion.match_id,
                CareerFact.profile_id == ctx.profile_id,
                CareerFact.enabled.is_(True),
                CareerFact.review_status.in_(
                    {
                        CareerFactReviewStatus.CONFIRMED,
                        CareerFactReviewStatus.EDITED_CONFIRMED,
                    }
                ),
                CareerFact.support_status == CareerFactSupportStatus.VALID,
            )
        ).all()
        refreshed_evidence = ctx.session.execute(
            select(MatchEvidence, Evidence)
            .join(Evidence, Evidence.id == MatchEvidence.evidence_id)
            .where(
                MatchEvidence.match_id == suggestion.match_id,
                Evidence.profile_id == ctx.profile_id,
                Evidence.enabled.is_(True),
            )
        ).all()
        if refreshed_facts:
            fact_rows = refreshed_facts
        if refreshed_evidence:
            evidence_rows = refreshed_evidence
    facts = [
        {
            "id": str(fact.id),
            "statement": fact.statement,
            "revision": fact.revision,
            "review_status": fact.review_status.value,
            "support_status": fact.support_status.value,
            "source_type": fact.source_type.value,
            "enabled": fact.enabled,
            "role": link.role,
        }
        for link, fact in fact_rows
    ]
    evidence = [
        {
            "id": str(item.id),
            "text": item.text,
            "text_hash": item.text_hash,
            "enabled": item.enabled,
            "locator": item.locator_json,
            "material_version_id": str(item.material_version_id),
            "role": link.role,
        }
        for link, item in evidence_rows
    ]
    stale = suggestion_stale_reasons(
        ctx.session, suggestion, profile_id=ctx.profile_id
    )
    profile = ctx.session.get(Profile, ctx.profile_id)
    analysis = ctx.session.scalar(
        select(Analysis).where(
            Analysis.id == suggestion.analysis_id,
            Analysis.profile_id == ctx.profile_id,
        )
    )
    if analysis is None or (
        profile is not None and analysis.corpus_revision != profile.corpus_revision
    ):
        stale.append("corpus_revision_changed")
    if any(
        not item[1].enabled
        or item[1].review_status
        not in {
            CareerFactReviewStatus.CONFIRMED,
            CareerFactReviewStatus.EDITED_CONFIRMED,
        }
        or item[1].support_status != CareerFactSupportStatus.VALID
        for item in current_fact_rows
    ):
        stale.append("fact_source_changed")
    if any(not item[1].enabled for item in current_evidence_rows):
        stale.append("evidence_source_changed")
    newer = ctx.session.scalar(
        select(Suggestion.id).where(
            Suggestion.profile_id == ctx.profile_id,
            Suggestion.match_id == suggestion.match_id,
            Suggestion.target_material_version_id
            == suggestion.target_material_version_id,
            Suggestion.target_text_hash == suggestion.target_text_hash,
            Suggestion.revision > suggestion.revision,
            Suggestion.guard_status == GuardOverallStatus.PASS,
        )
    )
    return SuggestionContextOutput(
        suggestion_id=suggestion.id,
        revision=suggestion.revision,
        supersedes_suggestion_id=suggestion.supersedes_suggestion_id,
        current_decision=suggestion.current_decision.value,
        guard_status=suggestion.guard_status.value if suggestion.guard_status else None,
        original_text=suggestion.original_text,
        proposed_text=suggestion.proposed_text,
        rationale=suggestion.rationale,
        change_summary=suggestion.change_summary,
        analysis_id=suggestion.analysis_id,
        match_id=suggestion.match_id,
        requirement_id=suggestion.requirement_id,
        requirement=requirement.statement,
        target_material_version_id=suggestion.target_material_version_id,
        target_locator=suggestion.target_locator_json or {},
        target_text_hash=suggestion.target_text_hash,
        preference_revision=suggestion.preference_revision,
        expression_boundary=match.expression_boundary_json,
        facts=facts,
        evidence=evidence,
        stale_reasons=list(dict.fromkeys(stale)),
        has_newer_revision=newer is not None,
    )


def _get_suggestion(
    ctx: ToolExecutionContext, args: SuggestionContextInput
) -> ToolResult[SuggestionContextOutput]:
    data = _context(
        ctx,
        args.suggestion_id,
        include_match_sources=args.include_match_sources,
    )
    if data is None:
        return ToolResult.failure(
            version="v1", error=ToolError(code="NOT_FOUND", message="未找到当前建议。")
        )
    return ToolResult.success(
        version="v1",
        data=data,
        source_refs=[{"type": "suggestion", "id": str(data.suggestion_id)}],
        usage=ToolUsage(items=1 + len(data.facts) + len(data.evidence)),
    )


def _revise_suggestion(
    ctx: ToolExecutionContext, args: ReviseSuggestionInput
) -> ToolResult[ReviseSuggestionOutput]:
    current = _context(
        ctx,
        args.suggestion_id,
        for_update=True,
        include_match_sources=args.allow_source_refresh,
    )
    if current is None:
        return ToolResult.failure(
            version="v1", error=ToolError(code="NOT_FOUND", message="未找到当前建议。")
        )
    if current.revision != args.expected_revision:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="建议 revision 已变化，请刷新后重试。"),
        )
    if current.target_text_hash != args.expected_target_hash:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="TARGET_STALE", message="目标原文快照不一致。"),
        )
    if bool(args.analysis_id_override) != bool(args.match_id_override):
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="INVALID_INPUT", message="analysis_id_override 与 match_id_override 必须同时提供。"),
        )
    replacement_match = None
    if args.analysis_id_override and args.match_id_override:
        replacement_match = ctx.session.scalar(select(Match).where(
            Match.id == args.match_id_override,
            Match.analysis_id == args.analysis_id_override,
            Match.requirement_id == current.requirement_id,
            Match.profile_id == ctx.profile_id,
        ))
        if replacement_match is None:
            return ToolResult.failure(
                version="v1",
                error=ToolError(code="STALE_INPUT", message="局部重算后的 Match 不存在或与原 Requirement 不一致。"),
            )
    blocking_stale_reasons = [
        item for item in current.stale_reasons
        if not (args.allow_preference_refresh and item == "preference_revision_changed")
        and not (args.allow_corpus_refresh and replacement_match is not None and item == "corpus_revision_changed")
    ]
    if blocking_stale_reasons or current.has_newer_revision:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="建议依赖已变化或已有更新版本。"),
        )
    if current.current_decision != SuggestionDecision.PENDING.value:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="ALREADY_DECIDED", message="已提交反馈的建议不能继续调整。"),
        )
    allowed_guard_statuses = {GuardOverallStatus.PASS.value}
    if args.guard_repair:
        allowed_guard_statuses.update(
            {GuardOverallStatus.REVISE.value, GuardOverallStatus.BLOCK.value}
        )
    if current.guard_status not in allowed_guard_statuses:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="GUARD_REQUIRED", message="只有通过 Guard 的建议才能继续调整。"),
        )

    available_facts = current.facts
    available_evidence = current.evidence
    if replacement_match is not None:
        refreshed_facts = ctx.session.execute(
            select(MatchFact, CareerFact)
            .join(CareerFact, CareerFact.id == MatchFact.career_fact_id)
            .where(
                MatchFact.match_id == replacement_match.id,
                CareerFact.profile_id == ctx.profile_id,
                CareerFact.enabled.is_(True),
                CareerFact.review_status.in_({CareerFactReviewStatus.CONFIRMED, CareerFactReviewStatus.EDITED_CONFIRMED}),
                CareerFact.support_status == CareerFactSupportStatus.VALID,
            )
        ).all()
        refreshed_evidence = ctx.session.execute(
            select(MatchEvidence, Evidence)
            .join(Evidence, Evidence.id == MatchEvidence.evidence_id)
            .where(MatchEvidence.match_id == replacement_match.id, Evidence.profile_id == ctx.profile_id, Evidence.enabled.is_(True))
        ).all()
        available_facts = [{"id": str(fact.id), "statement": fact.statement, "revision": fact.revision, "review_status": fact.review_status.value, "support_status": fact.support_status.value, "source_type": fact.source_type.value, "enabled": fact.enabled, "role": link.role} for link, fact in refreshed_facts]
        available_evidence = [{"id": str(item.id), "text": item.text, "text_hash": item.text_hash, "enabled": item.enabled, "locator": item.locator_json, "material_version_id": str(item.material_version_id), "role": link.role} for link, item in refreshed_evidence]
    if args.guard_repair and current.supersedes_suggestion_id:
        parent = _context(ctx, current.supersedes_suggestion_id)
        if parent is not None and not parent.stale_reasons:
            available_facts = list(
                {item["id"]: item for item in [*parent.facts, *current.facts]}.values()
            )
            available_evidence = list(
                {
                    item["id"]: item
                    for item in [*parent.evidence, *current.evidence]
                }.values()
            )

    preferences = list(ctx.session.scalars(select(PreferenceRule).where(
        PreferenceRule.profile_id == ctx.profile_id,
        PreferenceRule.enabled.is_(True),
    ).order_by(PreferenceRule.created_at)))
    preference_constraints = [f"用户已确认的稳定偏好：{item.rule_text}" for item in preferences]
    request_text = " ".join(args.requested_changes).lower()
    shorten_requested = requests_shortening(request_text)
    target_characters = shortening_target(current.proposed_text) if shorten_requested else None
    shortening_constraints = (
        [
            f"这是硬性长度约束：proposed_text 的可见字符数不得超过 {target_characters}；"
            f"当前版本为 {visible_length(current.proposed_text)}。优先删除冗余上下文和修饰语，"
            "不得只删除标点或 Markdown 符号来满足长度要求。"
        ]
        if shorten_requested
        else []
    )
    base_constraints = [
        *preference_constraints,
        *args.rewrite_constraints,
        *shortening_constraints,
    ]
    output = revise_copilot_suggestion(
        current_suggestion={
            "proposed_text": current.proposed_text,
            "rationale": current.rationale,
        },
        requested_changes=args.requested_changes,
        requirement={"id": str(current.requirement_id), "statement": current.requirement},
        match={
            "id": str(replacement_match.id if replacement_match else current.match_id),
            "expression_boundary": replacement_match.expression_boundary_json if replacement_match else current.expression_boundary,
        },
        facts=available_facts,
        evidence=available_evidence,
        rewrite_constraints=base_constraints,
    )
    revision_strategy = "model"
    if shorten_requested and not is_meaningfully_shorter(
        output.proposed_text, current.proposed_text
    ):
        output = revise_copilot_suggestion(
            current_suggestion={
                "proposed_text": current.proposed_text,
                "rationale": current.rationale,
            },
            requested_changes=[
                *args.requested_changes,
                "上一次候选没有真正缩短。必须重新压缩句子并满足字符预算。",
            ],
            requirement={
                "id": str(current.requirement_id),
                "statement": current.requirement,
            },
            match={
                "id": str(replacement_match.id if replacement_match else current.match_id),
                "expression_boundary": (
                    replacement_match.expression_boundary_json
                    if replacement_match
                    else current.expression_boundary
                ),
            },
            facts=available_facts,
            evidence=available_evidence,
            rewrite_constraints=[
                *base_constraints,
                "不得原样返回 current_suggestion，不得仅改变空格、标点或 Markdown。",
            ],
        )
        revision_strategy = "model_retry"
    if shorten_requested and not is_meaningfully_shorter(
        output.proposed_text, current.proposed_text
    ):
        fallback = deterministic_context_trim(
            current.proposed_text,
            removable_context_labels=_context_labels(current.target_locator),
        )
        if fallback is None:
            return ToolResult.failure(
                version="v1",
                error=ToolError(
                    code="REVISION_MINIMUM_REACHED",
                    message=(
                        "当前建议已经接近可安全保留事实的最短形式；模型重试后仍无法"
                        "在不丢失事实的前提下继续缩短。"
                    ),
                    suggested_action="保留当前版本，或明确允许删除哪一项已支持事实。",
                ),
            )
        output = RevisedCopilotSuggestionOutput.model_validate(
            {
                "proposed_text": fallback,
                "rationale": "仅删除已由简历定位器提供的项目上下文，未改变事实主张。",
                "change_summary": "删除重复的项目上下文并保留原有事实。",
                "claims": [
                    {
                        "text": fallback,
                        "claim_type": "experience",
                        "strength": "supported",
                        "fact_ids": [item["id"] for item in available_facts],
                        "evidence_ids": [item["id"] for item in available_evidence],
                    }
                ],
            }
        )
        revision_strategy = "deterministic_context_trim"
    if any(term in request_text for term in ("保守", "克制", "降低强度")):
        newly_strong = [
            term
            for term in STRONG_TERMS
            if term in output.proposed_text and term not in current.proposed_text
        ]
        if newly_strong:
            return ToolResult.failure(
                version="v1",
                error=ToolError(
                    code="STRENGTH_INCREASED",
                    message="保守改写出现了更强措辞，本次未创建新版本。",
                ),
            )

    valid_fact_ids = {item["id"] for item in available_facts}
    valid_evidence_ids = {item["id"] for item in available_evidence}
    claims = [
        {
            **claim.model_dump(),
            "fact_ids": [item for item in claim.fact_ids if item in valid_fact_ids],
            "evidence_ids": [
                item for item in claim.evidence_ids if item in valid_evidence_ids
            ],
        }
        for claim in output.claims
    ]
    profile = ctx.session.get(Profile, ctx.profile_id)
    previous = ctx.session.get(Suggestion, current.suggestion_id)
    latest_revision = ctx.session.scalar(
        select(func.max(Suggestion.revision)).where(
            Suggestion.profile_id == ctx.profile_id,
            Suggestion.match_id == current.match_id,
            Suggestion.target_material_version_id
            == current.target_material_version_id,
            Suggestion.target_text_hash == current.target_text_hash,
        )
    )
    suggestion = Suggestion(
        id=uuid4(),
        profile_id=ctx.profile_id,
        analysis_id=args.analysis_id_override or current.analysis_id,
        requirement_id=current.requirement_id,
        match_id=args.match_id_override or current.match_id,
        target_material_version_id=current.target_material_version_id,
        target_locator_json=current.target_locator,
        target_text_hash=current.target_text_hash,
        preference_revision=profile.preference_revision if profile else 0,
        revision=(latest_revision or 0) + 1,
        guard_status=None,
        suggestion_type=previous.suggestion_type,
        original_text=current.original_text,
        proposed_text=output.proposed_text,
        rationale=output.rationale,
        expression_boundary_snapshot_json=replacement_match.expression_boundary_json if replacement_match else current.expression_boundary,
        generation_status=SuggestionGenerationStatus.READY,
        current_decision=SuggestionDecision.PENDING,
        prompt_version="copilot-suggestion-revision-c2-v1",
        model_config_json={
            "provider": "moonshot",
            "mode": "career_copilot_c2",
            "revision_strategy": revision_strategy,
            "shortening_target_characters": target_characters,
            "previous_visible_characters": visible_length(current.proposed_text),
            "revised_visible_characters": visible_length(output.proposed_text),
        },
        requested_changes_json=args.requested_changes,
        change_summary=output.change_summary,
        supersedes_suggestion_id=current.suggestion_id,
    )
    ctx.session.add(suggestion)
    ctx.session.flush()
    used_fact_ids = {UUID(item) for claim in claims for item in claim["fact_ids"]}
    used_evidence_ids = {
        UUID(item) for claim in claims for item in claim["evidence_ids"]
    }
    ctx.session.add_all(
        SuggestionFact(
            suggestion_id=suggestion.id, career_fact_id=item, role="supporting"
        )
        for item in used_fact_ids
    )
    ctx.session.add_all(
        SuggestionEvidence(
            suggestion_id=suggestion.id, evidence_id=item, role="direct"
        )
        for item in used_evidence_ids
    )
    ctx.session.flush()
    return ToolResult.success(
        version="v1",
        data=ReviseSuggestionOutput(
            suggestion_id=suggestion.id,
            supersedes_suggestion_id=current.suggestion_id,
            revision=suggestion.revision,
            proposed_text=suggestion.proposed_text,
            rationale=suggestion.rationale,
            change_summary=output.change_summary,
            claims=claims,
            facts=available_facts,
            evidence=available_evidence,
        ),
        source_refs=[{"type": "suggestion", "id": str(suggestion.id)}],
        warnings=(
            ["模型重试后使用了仅删除重复上下文的确定性安全精简。"]
            if revision_strategy == "deterministic_context_trim"
            else []
        ),
    )


def _record_feedback(
    ctx: ToolExecutionContext, args: SuggestionFeedbackInput
) -> ToolResult[SuggestionFeedbackOutput]:
    suggestion = ctx.session.scalar(
        select(Suggestion)
        .where(
            Suggestion.id == args.suggestion_id,
            Suggestion.profile_id == ctx.profile_id,
        )
        .with_for_update()
    )
    if suggestion is None:
        return ToolResult.failure(
            version="v1", error=ToolError(code="NOT_FOUND", message="未找到当前建议。")
        )
    if suggestion.current_decision.value != args.expected_decision:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="建议反馈状态已经变化。"),
        )
    try:
        action = SuggestionDecision(args.action)
    except ValueError:
        return ToolResult.failure(
            version="v1", error=ToolError(code="INVALID_INPUT", message="未知反馈动作。")
        )
    try:
        feedback: SuggestionFeedback = record_feedback(
            ctx.session,
            suggestion_id=suggestion.id,
            action=action,
            final_text=args.final_text,
            reason=args.reason,
            idempotency_key=f"copilot-tool:{ctx.tool_call_id}",
        )
    except ValueError as exc:
        return ToolResult.failure(
            version="v1", error=ToolError(code="INVALID_OPERATION", message=str(exc))
        )
    return ToolResult.success(
        version="v1",
        data=SuggestionFeedbackOutput(
            feedback_id=feedback.id,
            suggestion_id=suggestion.id,
            decision=feedback.action.value,
        ),
        source_refs=[{"type": "suggestion", "id": str(suggestion.id)}],
    )


def _register(spec: ToolSpec) -> None:
    try:
        registry.register(spec)
    except ValueError:
        pass


for spec in (
    ToolSpec(
        "get_suggestion",
        "v1",
        "读取当前建议、版本快照、来源与失效状态",
        SuggestionContextInput,
        SuggestionContextOutput,
        ToolPermissionLevel.READ,
        COLLABORATION_INTENTS,
        CONTEXT_STATES,
        result_size_limit=100_000,
        handler=_get_suggestion,
    ),
    ToolSpec(
        "revise_suggestion",
        "v1",
        "在当前受支持主张范围内创建新的建议版本",
        ReviseSuggestionInput,
        ReviseSuggestionOutput,
        ToolPermissionLevel.TASK_CREATE,
        COLLABORATION_INTENTS,
        frozenset({AgentRunState.EXECUTING}),
        side_effect=True,
        idempotency_required=True,
        timeout_ms=45_000,
        result_size_limit=100_000,
        handler=_revise_suggestion,
    ),
    ToolSpec(
        "record_suggestion_feedback",
        "v1",
        "记录用户明确提交的建议反馈",
        SuggestionFeedbackInput,
        SuggestionFeedbackOutput,
        ToolPermissionLevel.USER_ACTION,
        COLLABORATION_INTENTS,
        frozenset({AgentRunState.EXECUTING}),
        side_effect=True,
        idempotency_required=True,
        handler=_record_feedback,
    ),
):
    _register(spec)
