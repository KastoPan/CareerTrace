import re
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.copilot.db_models import (
    SuggestionPlan,
    SuggestionPlanItem,
    SuggestionPlanItemRequirement,
)
from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    ExecutionStatus,
    ToolPermissionLevel,
)
from app.copilot.tools.registry import registry
from app.copilot.tools.types import ToolError, ToolExecutionContext, ToolResult, ToolSpec, ToolUsage
from app.db.models import (
    Analysis,
    AnalysisStatus,
    CareerFact,
    Evidence,
    EvidenceKind,
    Match,
    MatchConclusion,
    MatchEvidence,
    MatchFact,
    Material,
    MaterialStatus,
    MaterialVersion,
    Profile,
    Requirement,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateSuggestionPlanInput(StrictModel):
    analysis_id: UUID
    max_items: int = Field(default=3, ge=1, le=5)
    character_budget_per_item: int = Field(default=180, ge=60, le=500)
    total_character_budget: int = Field(default=420, ge=120, le=1500)


class SuggestionPlanItemOutput(StrictModel):
    item_id: UUID
    priority: int
    primary_match_id: UUID
    target_evidence_id: UUID
    target_text: str
    requirement_ids: list[UUID]
    requirement_statements: list[str]
    fact_ids: list[UUID]
    evidence_ids: list[UUID]
    reason: str


class SuggestionPlanOutput(StrictModel):
    plan_id: UUID
    analysis_id: UUID
    status: ExecutionStatus
    items: list[SuggestionPlanItemOutput]
    skipped_supported_matches: int


def _terms(requirement: Requirement, facts: list[CareerFact]) -> set[str]:
    raw = " ".join(
        [requirement.statement, *[str(item) for item in requirement.keywords]]
        + [fact.statement for fact in facts]
    ).lower()
    terms = set(re.findall(r"[a-z][a-z0-9+.#_-]{1,}|[\u4e00-\u9fff]{2,}", raw))
    for chunk in tuple(terms):
        if re.fullmatch(r"[\u4e00-\u9fff]+", chunk):
            terms.update(
                chunk[index : index + size]
                for size in (2, 3, 4)
                for index in range(max(0, len(chunk) - size + 1))
            )
    return {item for item in terms if len(item) >= 2}


def _target_score(target: Evidence, terms: set[str]) -> int:
    text = target.text.lower()
    lexical = sum(1 for term in terms if term in text)
    kind_bonus = 4 if target.kind == EvidenceKind.BULLET else 0
    return lexical * 5 + kind_bonus


def _importance_score(value: str) -> int:
    return {"critical": 30, "high": 20, "normal": 10}.get(value, 0)


def _boundaries_compatible(left: Match, right: Match) -> bool:
    left_boundary = left.expression_boundary_json or {}
    right_boundary = right.expression_boundary_json or {}
    left_forbidden = set(left_boundary.get("forbidden") or [])
    right_forbidden = set(right_boundary.get("forbidden") or [])
    left_allowed = set(left_boundary.get("allowed") or [])
    right_allowed = set(right_boundary.get("allowed") or [])
    return not (left_forbidden & right_allowed or right_forbidden & left_allowed)


def _allocate_budgets(groups: list[list[dict[str, Any]]], total: int, per_item: int) -> list[int]:
    if not groups:
        return []
    ceiling = min(total, per_item * len(groups))
    minimum = min(80, ceiling // len(groups))
    weights = [max(1, max(item["score"] for item in group)) for group in groups]
    budgets = [minimum for _ in groups]
    remaining = ceiling - sum(budgets)
    while remaining > 0:
        available = [index for index in range(len(groups)) if budgets[index] < per_item]
        if not available:
            break
        index = max(
            available,
            key=lambda candidate: weights[candidate] / (budgets[candidate] - minimum + 1),
        )
        budgets[index] += 1
        remaining -= 1
    return budgets


def _create_plan(
    ctx: ToolExecutionContext,
    args: CreateSuggestionPlanInput,
) -> ToolResult[SuggestionPlanOutput]:
    analysis = ctx.session.scalar(
        select(Analysis).where(
            Analysis.id == args.analysis_id,
            Analysis.profile_id == ctx.profile_id,
            Analysis.status == AnalysisStatus.COMPLETED,
        )
    )
    if analysis is None:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="NOT_FOUND", message="未找到可用于全局规划的 Analysis。"),
        )
    profile = ctx.session.get(Profile, ctx.profile_id)
    if profile is None or profile.corpus_revision != analysis.corpus_revision:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="STALE_ANALYSIS", message="职业档案已变化，请先重新执行岗位匹配。"),
        )
    target_row = ctx.session.execute(
        select(MaterialVersion, Material)
        .join(Material, Material.id == MaterialVersion.material_id)
        .where(
            MaterialVersion.id == analysis.target_material_version_id,
            MaterialVersion.profile_id == ctx.profile_id,
            Material.status == MaterialStatus.ACTIVE,
        )
    ).first()
    if target_row is None:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="TARGET_STALE", message="目标简历版本已失效。"),
        )
    target_version, target_material = target_row
    if target_material.active_version_id != target_version.id:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="TARGET_STALE", message="目标简历已有更新版本，请重新匹配。"),
        )
    targets = list(
        ctx.session.scalars(
            select(Evidence)
            .where(
                Evidence.profile_id == ctx.profile_id,
                Evidence.material_version_id == target_version.id,
                Evidence.enabled.is_(True),
            )
            .order_by(Evidence.created_at, Evidence.id)
        )
    )
    if not targets:
        return ToolResult.failure(
            version="v1",
            error=ToolError(code="NO_RESUME_TARGETS", message="目标简历没有可定位的 Evidence。"),
        )
    editable_targets = [item for item in targets if item.kind == EvidenceKind.BULLET] or targets

    rows = ctx.session.execute(
        select(Match, Requirement)
        .join(Requirement, Requirement.id == Match.requirement_id)
        .where(Match.analysis_id == analysis.id, Match.profile_id == ctx.profile_id)
    ).all()
    candidates: list[dict[str, Any]] = []
    for match, requirement in rows:
        if match.conclusion not in {
            MatchConclusion.FULLY_SUPPORTED,
            MatchConclusion.PARTIALLY_SUPPORTED,
        }:
            continue
        fact_ids = list(
            ctx.session.scalars(
                select(MatchFact.career_fact_id).where(MatchFact.match_id == match.id)
            )
        )
        facts = list(
            ctx.session.scalars(select(CareerFact).where(CareerFact.id.in_(fact_ids)))
        ) if fact_ids else []
        if not facts:
            continue
        evidence_ids = list(
            ctx.session.scalars(
                select(MatchEvidence.evidence_id).where(MatchEvidence.match_id == match.id)
            )
        )
        terms = _terms(requirement, facts)
        ranked_targets = sorted(
            editable_targets,
            key=lambda item: (_target_score(item, terms), item.kind == EvidenceKind.BULLET),
            reverse=True,
        )
        target = ranked_targets[0]
        target_score = _target_score(target, terms)
        conclusion_bonus = 6 if match.conclusion == MatchConclusion.FULLY_SUPPORTED else 3
        candidates.append(
            {
                "score": _importance_score(requirement.importance.value)
                + conclusion_bonus
                + min(target_score, 15),
                "match": match,
                "requirement": requirement,
                "target": target,
                "ranked_targets": ranked_targets,
                "fact_ids": fact_ids,
                "evidence_ids": evidence_ids,
            }
        )

    if not candidates:
        return ToolResult.failure(
            version="v1",
            error=ToolError(
                code="NO_SUPPORTED_PLAN_ITEMS",
                message="当前 Analysis 没有可安全生成简历建议的受支持 Match。",
            ),
        )

    # C4.2: build connected groups around shared facts. A fact is exposed by only one
    # plan item; compatible requirements may share that item, while incompatible
    # expression boundaries are surfaced for a user choice instead of silently merged.
    selected_groups: list[list[dict[str, Any]]] = []
    group_conflicts: list[list[UUID]] = []
    used_target_ids: set[UUID] = set()
    consumed_match_ids: set[UUID] = set()
    affordable_item_count = min(args.max_items, max(1, args.total_character_budget // 60))
    sorted_candidates = sorted(candidates, key=lambda item: item["score"], reverse=True)
    for original in sorted_candidates:
        if original["match"].id in consumed_match_ids:
            continue
        target = next(
            (
                candidate_target
                for candidate_target in original["ranked_targets"]
                if candidate_target.id not in used_target_ids
            ),
            None,
        )
        if target is None:
            continue
        candidate = {**original, "target": target}
        group = [candidate]
        conflicts: list[UUID] = []
        group_fact_ids = set(candidate["fact_ids"])
        for related in sorted_candidates:
            if related["match"].id == candidate["match"].id or related["match"].id in consumed_match_ids:
                continue
            if not group_fact_ids.intersection(related["fact_ids"]):
                continue
            if _boundaries_compatible(candidate["match"], related["match"]):
                group.append({**related, "target": target})
                group_fact_ids.update(related["fact_ids"])
                consumed_match_ids.add(related["match"].id)
            else:
                conflicts.append(related["match"].id)
                consumed_match_ids.add(related["match"].id)
        target_id = target.id
        selected_groups.append(group)
        group_conflicts.append(conflicts)
        consumed_match_ids.add(candidate["match"].id)
        used_target_ids.add(target_id)
        if len(selected_groups) >= affordable_item_count:
            break

    allocated_budgets = _allocate_budgets(
        selected_groups, args.total_character_budget, args.character_budget_per_item
    )

    plan = SuggestionPlan(
        id=uuid4(),
        profile_id=ctx.profile_id,
        agent_run_id=ctx.agent_run_id,
        analysis_id=analysis.id,
        target_material_version_id=target_version.id,
        target_content_hash=target_version.content_hash,
        corpus_revision=profile.corpus_revision,
        preference_revision=profile.preference_revision,
        policy_version="global-suggestion-plan-c4.2-v1",
        budget_json={
            "max_items": args.max_items,
            "character_budget_per_item": args.character_budget_per_item,
            "total_character_budget": args.total_character_budget,
            "allocated_character_budget": sum(allocated_budgets),
            "selected_items": len(selected_groups),
            "fact_exposure_policy": "single_item_or_merged_requirements",
            "weak_evidence_aggregation": "disabled",
        },
        input_snapshot_json={
            "analysis_id": str(analysis.id),
            "target_material_version_id": str(target_version.id),
            "target_content_hash": target_version.content_hash,
            "candidate_match_ids": [str(item["match"].id) for item in candidates],
            "requirement_revisions": {
                str(item["requirement"].id): item["requirement"].revision
                for item in candidates
            },
        },
        status=ExecutionStatus.SUCCEEDED,
    )
    ctx.session.add(plan)
    ctx.session.flush()
    outputs: list[SuggestionPlanItemOutput] = []
    for priority, group in enumerate(selected_groups, start=1):
        primary = group[0]
        requirement_ids = [item["requirement"].id for item in group]
        fact_ids = list(dict.fromkeys(ref for item in group for ref in item["fact_ids"]))
        evidence_ids = list(
            dict.fromkeys(ref for item in group for ref in item["evidence_ids"])
        )
        source_refs = [
            *[{"type": "career_fact", "id": str(item)} for item in fact_ids],
            *[{"type": "evidence", "id": str(item)} for item in evidence_ids],
            *[
                {"type": "conflicting_match", "id": str(item)}
                for item in group_conflicts[priority - 1]
            ],
        ]
        plan_item = SuggestionPlanItem(
            id=uuid4(),
            profile_id=ctx.profile_id,
            suggestion_plan_id=plan.id,
            primary_match_id=primary["match"].id,
            target_evidence_id=primary["target"].id,
            target_locator_json={
                **(primary["target"].locator_json or {}),
                "evidence_id": str(primary["target"].id),
            },
            target_text_hash=primary["target"].text_hash,
            action="rewrite",
            priority=priority,
            character_budget=allocated_budgets[priority - 1],
            dedupe_group=f"fact:{fact_ids[0]}" if fact_ids else None,
            conflict_status=(
                "needs_user_choice" if group_conflicts[priority - 1] else "clear"
            ),
            source_refs_json=source_refs,
            status=ExecutionStatus.PENDING,
        )
        ctx.session.add(plan_item)
        ctx.session.flush()
        ctx.session.add_all(
            SuggestionPlanItemRequirement(
                suggestion_plan_item_id=plan_item.id,
                requirement_id=item["requirement"].id,
                match_id=item["match"].id,
            )
            for item in group
        )
        outputs.append(
            SuggestionPlanItemOutput(
                item_id=plan_item.id,
                priority=priority,
                primary_match_id=primary["match"].id,
                target_evidence_id=primary["target"].id,
                target_text=primary["target"].text,
                requirement_ids=requirement_ids,
                requirement_statements=[item["requirement"].statement for item in group],
                fact_ids=fact_ids,
                evidence_ids=evidence_ids,
                reason=(
                    f"优先覆盖 {primary['requirement'].importance.value} 要求；"
                    f"当前 Match 为 {primary['match'].conclusion.value}；"
                    f"合并覆盖 {len(requirement_ids)} 条兼容 Requirement。"
                ),
            )
        )
    ctx.session.flush()
    return ToolResult.success(
        version="v1",
        data=SuggestionPlanOutput(
            plan_id=plan.id,
            analysis_id=analysis.id,
            status=plan.status,
            items=outputs,
            skipped_supported_matches=max(0, len(candidates) - sum(len(x) for x in selected_groups)),
        ),
        source_refs=[{"type": "suggestion_plan", "id": str(plan.id)}],
        usage=ToolUsage(items=len(outputs), characters=sum(len(x.target_text) for x in outputs)),
    )


def _register(spec: ToolSpec) -> None:
    try:
        registry.register(spec)
    except ValueError:
        pass


_register(
    ToolSpec(
        name="create_suggestion_plan",
        version="v1",
        description="基于完整 Analysis 创建受预算约束的整份简历 Top-N 修改计划。",
        input_model=CreateSuggestionPlanInput,
        output_model=SuggestionPlanOutput,
        permission_level=ToolPermissionLevel.TASK_CREATE,
        allowed_intents=frozenset({AgentIntent.JD_COLLABORATION}),
        allowed_run_states=frozenset({AgentRunState.EXECUTING}),
        side_effect=True,
        idempotency_required=True,
        result_size_limit=100_000,
        handler=_create_plan,
    )
)
