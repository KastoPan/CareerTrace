import re
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.copilot.db_models import GuardClaim, GuardClaimSource, GuardReport
from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    GuardOverallStatus,
    GuardVerdict,
    ToolPermissionLevel,
)
from app.copilot.hashing import payload_hash
from app.copilot.tools.registry import registry
from app.copilot.tools.types import ToolError, ToolExecutionContext, ToolResult, ToolSpec
from app.db.models import (
    CareerFact,
    Evidence,
    Suggestion,
    SuggestionDecision,
    SuggestionEvidence,
    SuggestionFact,
    SuggestionGenerationStatus,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuardPruneInput(StrictModel):
    guard_report_id: UUID
    suggestion_id: UUID
    expected_revision: int = Field(ge=1)


class GuardPruneOutput(StrictModel):
    suggestion_id: UUID
    supersedes_suggestion_id: UUID
    revision: int
    proposed_text: str
    rationale: str
    change_summary: str
    problem: str
    action: str
    missing_information: list[str]
    claims: list[dict]
    facts: list[dict]
    evidence: list[dict]


def _clean_span(value: str) -> str:
    value = re.sub(r"^[\s\-*•]+", "", value.strip())
    return value.rstrip(" 。；;.")


def _prune_guarded_suggestion(
    ctx: ToolExecutionContext, args: GuardPruneInput
) -> ToolResult[GuardPruneOutput]:
    suggestion = ctx.session.scalar(
        select(Suggestion)
        .where(
            Suggestion.id == args.suggestion_id,
            Suggestion.profile_id == ctx.profile_id,
        )
        .with_for_update()
    )
    report = ctx.session.scalar(
        select(GuardReport).where(
            GuardReport.id == args.guard_report_id,
            GuardReport.profile_id == ctx.profile_id,
            GuardReport.target_type == "suggestion",
            GuardReport.target_ref_id == args.suggestion_id,
        )
    )
    if suggestion is None or report is None:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="NOT_FOUND", message="未找到待修复的建议或 Guard 报告。"),
        )
    if suggestion.revision != args.expected_revision:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="建议 revision 已变化。"),
        )
    if report.overall_status == GuardOverallStatus.PASS:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="ALREADY_SAFE", message="建议已通过 Guard，无需裁剪。"),
        )

    guard_claims = list(
        ctx.session.scalars(
            select(GuardClaim)
            .where(
                GuardClaim.guard_report_id == report.id,
                GuardClaim.verdict == GuardVerdict.ENTAILED,
            )
            .order_by(GuardClaim.start_offset)
        )
    )
    if not guard_claims:
        return ToolResult.failure(
            version="v1",
            error=ToolError(
                code="NO_SAFE_CLAIMS",
                message="Guard 报告中没有可确定保留的主张。",
            ),
        )

    source_rows = ctx.session.execute(
        select(GuardClaimSource).where(
            GuardClaimSource.guard_claim_id.in_([item.id for item in guard_claims])
        )
    ).scalars()
    sources_by_claim: dict[UUID, dict[str, list[UUID]]] = {}
    for source in source_rows:
        grouped = sources_by_claim.setdefault(
            source.guard_claim_id, {"career_fact": [], "evidence": []}
        )
        if source.source_type in grouped:
            grouped[source.source_type].append(source.source_ref_id)

    kept: list[tuple[GuardClaim, str, list[UUID], list[UUID]]] = []
    for claim in guard_claims:
        text = suggestion.proposed_text[claim.start_offset : claim.end_offset]
        refs = sources_by_claim.get(claim.id, {})
        fact_ids = refs.get("career_fact", [])
        evidence_ids = refs.get("evidence", [])
        cleaned = _clean_span(text)
        if (
            cleaned
            and payload_hash(text) == claim.claim_text_hash
            and fact_ids
            and evidence_ids
        ):
            kept.append((claim, cleaned, fact_ids, evidence_ids))
    if not kept:
        return ToolResult.failure(
            version="v1",
            error=ToolError(
                code="NO_SAFE_CLAIMS",
                message="通过的主张缺少完整文本或来源映射。",
            ),
        )

    used_fact_ids = {item for _, _, fact_ids, _ in kept for item in fact_ids}
    used_evidence_ids = {item for _, _, _, evidence_ids in kept for item in evidence_ids}
    facts = list(
        ctx.session.scalars(
            select(CareerFact).where(
                CareerFact.id.in_(used_fact_ids),
                CareerFact.profile_id == ctx.profile_id,
                CareerFact.enabled.is_(True),
            )
        )
    )
    evidence = list(
        ctx.session.scalars(
            select(Evidence).where(
                Evidence.id.in_(used_evidence_ids),
                Evidence.profile_id == ctx.profile_id,
                Evidence.enabled.is_(True),
            )
        )
    )
    valid_fact_ids = {item.id for item in facts}
    valid_evidence_ids = {item.id for item in evidence}
    if valid_fact_ids != used_fact_ids or valid_evidence_ids != used_evidence_ids:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_INPUT", message="Guard 引用的来源已失效。"),
        )

    proposed_text = "- " + "；".join(item[1] for item in kept) + "。"
    claims = [
        {
            "text": text,
            "claim_type": claim.claim_type,
            "strength": claim.max_strength or claim.requested_strength or "mentioned",
            "fact_ids": [str(item) for item in fact_ids],
            "evidence_ids": [str(item) for item in evidence_ids],
        }
        for claim, text, fact_ids, evidence_ids in kept
    ]
    latest_revision = ctx.session.scalar(
        select(func.max(Suggestion.revision)).where(
            Suggestion.profile_id == ctx.profile_id,
            Suggestion.match_id == suggestion.match_id,
            Suggestion.target_material_version_id == suggestion.target_material_version_id,
            Suggestion.target_text_hash == suggestion.target_text_hash,
        )
    )
    pruned = Suggestion(
        id=uuid4(),
        profile_id=ctx.profile_id,
        analysis_id=suggestion.analysis_id,
        requirement_id=suggestion.requirement_id,
        match_id=suggestion.match_id,
        target_material_version_id=suggestion.target_material_version_id,
        target_locator_json=suggestion.target_locator_json,
        target_text_hash=suggestion.target_text_hash,
        preference_revision=suggestion.preference_revision,
        revision=(latest_revision or 0) + 1,
        guard_status=None,
        suggestion_type=suggestion.suggestion_type,
        original_text=suggestion.original_text,
        proposed_text=proposed_text,
        rationale="Evidence Guard 锁定已通过主张，并删除未通过的扩展内容。",
        expression_boundary_snapshot_json=suggestion.expression_boundary_snapshot_json,
        generation_status=SuggestionGenerationStatus.READY,
        current_decision=SuggestionDecision.PENDING,
        prompt_version="guard-pruned-revision-v1",
        model_config_json={"provider": "deterministic", "mode": "guard_claim_prune"},
        requested_changes_json=["Evidence Guard 确定性裁剪"],
        change_summary=f"保留 {len(kept)} 条已通过主张，删除未通过内容",
        supersedes_suggestion_id=suggestion.id,
    )
    ctx.session.add(pruned)
    ctx.session.flush()
    ctx.session.add_all(
        SuggestionFact(
            suggestion_id=pruned.id,
            career_fact_id=item,
            role="supporting",
        )
        for item in used_fact_ids
    )
    ctx.session.add_all(
        SuggestionEvidence(
            suggestion_id=pruned.id,
            evidence_id=item,
            role="direct",
        )
        for item in used_evidence_ids
    )
    fact_output = [
        {
            "id": str(item.id),
            "statement": item.statement,
            "revision": item.revision,
            "review_status": item.review_status.value,
            "support_status": item.support_status.value,
            "source_type": item.source_type.value,
            "enabled": item.enabled,
            "role": "supporting",
        }
        for item in facts
    ]
    evidence_output = [
        {
            "id": str(item.id),
            "text": item.text,
            "text_hash": item.text_hash,
            "enabled": item.enabled,
            "locator": item.locator_json,
            "material_version_id": str(item.material_version_id),
            "role": "direct",
        }
        for item in evidence
    ]
    ctx.session.flush()
    return ToolResult.success(
        version="v1",
        data=GuardPruneOutput(
            suggestion_id=pruned.id,
            supersedes_suggestion_id=suggestion.id,
            revision=pruned.revision,
            proposed_text=pruned.proposed_text,
            rationale=pruned.rationale,
            change_summary=pruned.change_summary or "",
            problem="候选建议同时包含已支持和未支持主张。",
            action="保留已支持主张，删除未通过 Guard 的扩展内容。",
            missing_information=[],
            claims=claims,
            facts=fact_output,
            evidence=evidence_output,
        ),
        source_refs=[{"type": "suggestion", "id": str(pruned.id)}],
    )


try:
    registry.register(
        ToolSpec(
            "prune_suggestion_to_supported_claims",
            "v1",
            "锁定 Guard 已通过主张并确定性删除失败主张",
            GuardPruneInput,
            GuardPruneOutput,
            ToolPermissionLevel.TASK_CREATE,
            frozenset(
                {
                    AgentIntent.TARGETED_RESUME_ADVICE,
                    AgentIntent.SUGGESTION_COLLABORATION,
                }
            ),
            frozenset({AgentRunState.EXECUTING}),
            side_effect=True,
            idempotency_required=True,
            result_size_limit=100_000,
            handler=_prune_guarded_suggestion,
        )
    )
except ValueError:
    pass
