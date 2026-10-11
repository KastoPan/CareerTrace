from difflib import SequenceMatcher
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.db_models import (
    AgentRun,
    SuggestionPlan,
    SuggestionPlanItem,
    SuggestionPlanItemDecision,
    SuggestionPlanItemRequirement,
    ResumeVersionComparison,
)
from app.copilot.errors import CopilotNotFoundError, InvalidInputError
from app.copilot.hashing import payload_hash
from app.copilot.domain import ExecutionStatus, GuardOverallStatus
from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    Evidence,
    Material,
    MaterialVersion,
    MaterialKind,
    MaterialStatus,
    Profile,
    Requirement,
    Suggestion,
    SuggestionDecision,
    SuggestionFeedback,
)

PLAN_ITEM_ACTIONS = {"accepted", "ignored", "disliked", "regenerate", "resolve_conflict"}


def get_suggestion_plan(
    session: Session,
    plan_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    for_update: bool = False,
) -> SuggestionPlan:
    statement = select(SuggestionPlan).where(
        SuggestionPlan.id == plan_id,
        SuggestionPlan.profile_id == profile_id,
    )
    if for_update:
        statement = statement.with_for_update()
    plan = session.scalar(statement)
    if plan is None:
        raise CopilotNotFoundError("未找到该整份简历修改计划。")
    return plan


def list_conversation_plans(
    session: Session,
    conversation_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> list[SuggestionPlan]:
    return list(
        session.scalars(
            select(SuggestionPlan)
            .join(AgentRun, AgentRun.id == SuggestionPlan.agent_run_id)
            .where(
                SuggestionPlan.profile_id == profile_id,
                AgentRun.conversation_id == conversation_id,
            )
            .order_by(SuggestionPlan.created_at.desc())
        )
    )


def latest_conversation_plan(
    session: Session,
    conversation_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> SuggestionPlan | None:
    plans = list_conversation_plans(session, conversation_id, profile_id=profile_id)
    return plans[0] if plans else None


def decide_plan_item(
    session: Session,
    item_id: UUID,
    *,
    action: str,
    expected_revision: int,
    idempotency_key: str,
    note: str | None = None,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> SuggestionPlanItem:
    existing = session.scalar(
        select(SuggestionPlanItemDecision).where(
            SuggestionPlanItemDecision.profile_id == profile_id,
            SuggestionPlanItemDecision.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        return session.get(SuggestionPlanItem, existing.suggestion_plan_item_id)
    item = session.scalar(
        select(SuggestionPlanItem).where(
            SuggestionPlanItem.id == item_id,
            SuggestionPlanItem.profile_id == profile_id,
        ).with_for_update()
    )
    if item is None:
        raise CopilotNotFoundError("未找到该计划项。")
    if action not in PLAN_ITEM_ACTIONS:
        raise InvalidInputError("不支持的计划项动作。")
    if item.decision_revision != expected_revision:
        raise InvalidInputError("计划项已经变化，请刷新后重试。")
    if action == "accepted" and (
        item.status != ExecutionStatus.SUCCEEDED
        or item.guard_status != GuardOverallStatus.PASS
    ):
        raise InvalidInputError("只有已生成且通过 Evidence Guard 的计划项可以接受。")
    if action == "resolve_conflict" and item.conflict_status != "needs_user_choice":
        raise InvalidInputError("该计划项当前没有待处理冲突。")
    item.decision_revision += 1
    item.decision_note = note
    if action == "regenerate":
        item.current_decision = "pending"
        item.status = ExecutionStatus.PENDING
        item.error_code = None
    elif action == "resolve_conflict":
        item.current_decision = "pending"
        item.conflict_status = "resolved_by_user"
        if item.status == ExecutionStatus.FAILED and item.error_code == "PLAN_ITEM_CONFLICT_UNRESOLVED":
            item.status = ExecutionStatus.PENDING
            item.error_code = None
    else:
        item.current_decision = action
        if item.suggestion_id is not None:
            suggestion = session.get(Suggestion, item.suggestion_id)
            decision = {
                "accepted": SuggestionDecision.ACCEPTED,
                "ignored": SuggestionDecision.IGNORED,
                "disliked": SuggestionDecision.DISLIKED,
            }[action]
            if suggestion is not None:
                suggestion.current_decision = decision
                session.add(
                    SuggestionFeedback(
                        id=uuid4(), profile_id=profile_id, suggestion_id=suggestion.id,
                        action=decision, final_text=None, reason=note,
                        idempotency_key=f"plan-item:{idempotency_key}",
                    )
                )
    session.add(
        SuggestionPlanItemDecision(
            id=uuid4(),
            profile_id=profile_id,
            suggestion_plan_item_id=item.id,
            action=action,
            note=note,
            revision=item.decision_revision,
            idempotency_key=idempotency_key,
        )
    )
    session.flush()
    return item


def revise_plan_priorities(
    session: Session,
    plan_id: UUID,
    ordered_item_ids: list[UUID],
    *,
    idempotency_key: str,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> SuggestionPlan:
    revision_request_hash = payload_hash({
        "plan_id": str(plan_id),
        "ordered_item_ids": [str(item) for item in ordered_item_ids],
        "idempotency_key": idempotency_key,
    })
    existing = session.scalar(select(SuggestionPlan).where(
        SuggestionPlan.profile_id == profile_id,
        SuggestionPlan.revision_request_hash == revision_request_hash,
    ))
    if existing is not None:
        return existing
    plan = get_suggestion_plan(session, plan_id, profile_id=profile_id, for_update=True)
    old_items = list(
        session.scalars(
            select(SuggestionPlanItem)
            .where(SuggestionPlanItem.suggestion_plan_id == plan.id)
            .order_by(SuggestionPlanItem.priority)
        )
    )
    if len(ordered_item_ids) != len(old_items) or set(ordered_item_ids) != {item.id for item in old_items}:
        raise InvalidInputError("必须且只能提交当前计划的全部计划项。")
    by_id = {item.id: item for item in old_items}
    revised = SuggestionPlan(
        id=uuid4(), profile_id=profile_id, agent_run_id=plan.agent_run_id,
        analysis_id=plan.analysis_id, target_material_version_id=plan.target_material_version_id,
        supersedes_plan_id=plan.id, target_content_hash=plan.target_content_hash,
        corpus_revision=plan.corpus_revision, preference_revision=plan.preference_revision,
        policy_version="global-suggestion-plan-c4.3-v1",
        budget_json={**(plan.budget_json or {}), "priority_revised": True},
        input_snapshot_json={**(plan.input_snapshot_json or {}), "supersedes_plan_id": str(plan.id)},
        revision_request_hash=revision_request_hash,
        status=plan.status,
    )
    session.add(revised)
    session.flush()
    for priority, old_id in enumerate(ordered_item_ids, start=1):
        old = by_id[old_id]
        clone = SuggestionPlanItem(
            id=uuid4(), profile_id=profile_id, suggestion_plan_id=revised.id,
            primary_match_id=old.primary_match_id, target_evidence_id=old.target_evidence_id,
            suggestion_id=old.suggestion_id, target_locator_json=old.target_locator_json,
            target_text_hash=old.target_text_hash, action=old.action, priority=priority,
            character_budget=old.character_budget, dedupe_group=old.dedupe_group,
            conflict_status=old.conflict_status, source_refs_json=old.source_refs_json,
            status=old.status, guard_status=old.guard_status, error_code=old.error_code,
            current_decision=old.current_decision, decision_revision=1,
            decision_note=old.decision_note,
        )
        session.add(clone)
        session.flush()
        links = list(session.scalars(select(SuggestionPlanItemRequirement).where(
            SuggestionPlanItemRequirement.suggestion_plan_item_id == old.id
        )))
        session.add_all(SuggestionPlanItemRequirement(
            suggestion_plan_item_id=clone.id,
            requirement_id=link.requirement_id,
            match_id=link.match_id,
        ) for link in links)
    session.flush()
    return revised


def list_resume_versions(session: Session, *, profile_id: UUID = DEFAULT_PROFILE_ID) -> list[dict]:
    rows = session.execute(
        select(MaterialVersion, Material)
        .join(Material, Material.id == MaterialVersion.material_id)
        .where(
            MaterialVersion.profile_id == profile_id,
            Material.kind == MaterialKind.RESUME,
            Material.status == MaterialStatus.ACTIVE,
        )
        .order_by(Material.display_name, MaterialVersion.version_no.desc())
    ).all()
    return [{
        "id": version.id,
        "material_id": material.id,
        "display_name": material.display_name,
        "version_no": version.version_no,
        "content_hash": version.content_hash,
        "is_active": material.active_version_id == version.id,
        "created_at": version.created_at,
    } for version, material in rows]


def compare_resume_versions(
    session: Session,
    left_id: UUID,
    right_id: UUID,
    *,
    analysis_id: UUID | None = None,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> ResumeVersionComparison:
    if left_id == right_id:
        raise InvalidInputError("请选择两个不同的简历版本。")
    versions = list(session.scalars(select(MaterialVersion).where(
        MaterialVersion.id.in_([left_id, right_id]),
        MaterialVersion.profile_id == profile_id,
    )))
    if len(versions) != 2:
        raise CopilotNotFoundError("没有找到待比较的简历版本。")
    by_id = {item.id: item for item in versions}
    left, right = by_id[left_id], by_id[right_id]
    if left.material_id != right.material_id:
        raise InvalidInputError("版本比较要求两个版本属于同一份简历材料。")
    if analysis_id is not None:
        analysis = session.scalar(select(Analysis).where(
            Analysis.id == analysis_id,
            Analysis.profile_id == profile_id,
        ))
        if analysis is None:
            raise CopilotNotFoundError("没有找到版本比较所引用的 Analysis。")
        if analysis.target_material_version_id not in {left_id, right_id}:
            raise InvalidInputError("Analysis 必须绑定到待比较的其中一个简历版本。")
    material_kinds = set(session.scalars(select(Material.kind).where(
        Material.id.in_([left.material_id, right.material_id]),
        Material.profile_id == profile_id,
    )))
    if material_kinds != {MaterialKind.RESUME}:
        raise InvalidInputError("版本比较只支持简历材料。")
    request_hash = payload_hash({"left": str(left_id), "right": str(right_id), "analysis": str(analysis_id) if analysis_id else None})
    existing = session.scalar(select(ResumeVersionComparison).where(
        ResumeVersionComparison.profile_id == profile_id,
        ResumeVersionComparison.request_hash == request_hash,
    ))
    if existing is not None:
        return existing
    left_evidence = list(session.scalars(select(Evidence).where(
        Evidence.material_version_id == left.id
    ).order_by(Evidence.created_at, Evidence.id)))
    right_evidence = list(session.scalars(select(Evidence).where(
        Evidence.material_version_id == right.id
    ).order_by(Evidence.created_at, Evidence.id)))
    left_texts, right_texts = [x.text for x in left_evidence], [x.text for x in right_evidence]
    matcher = SequenceMatcher(a=left_texts, b=right_texts, autojunk=False)
    added: list[str] = []
    removed: list[str] = []
    unchanged = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal": unchanged += i2 - i1
        if tag in {"delete", "replace"}: removed.extend(left_texts[i1:i2])
        if tag in {"insert", "replace"}: added.extend(right_texts[j1:j2])
    def context(version: MaterialVersion, evidence: list[Evidence]) -> dict:
        return {
            "material_version_id": str(version.id), "content_hash": version.content_hash,
            "evidence_refs": [
                {"id": str(item.id), "text_hash": item.text_hash, "enabled": item.enabled}
                for item in evidence
            ],
        }
    comparison = ResumeVersionComparison(
        id=uuid4(), profile_id=profile_id, left_material_version_id=left.id,
        right_material_version_id=right.id, analysis_id=analysis_id,
        request_hash=request_hash, left_context_json=context(left, left_evidence),
        right_context_json=context(right, right_evidence),
        result_json={
            "added": added, "removed": removed, "unchanged_count": unchanged,
            "left_character_count": len(left.normalized_text),
            "right_character_count": len(right.normalized_text),
            "character_delta": len(right.normalized_text) - len(left.normalized_text),
        },
    )
    session.add(comparison)
    session.flush()
    return comparison


def plan_stale_reasons(session: Session, plan: SuggestionPlan) -> list[str]:
    profile = session.get(Profile, plan.profile_id)
    reasons = []
    if profile is None or profile.corpus_revision != plan.corpus_revision:
        reasons.append("corpus_revision_changed")
    if profile is None or profile.preference_revision != plan.preference_revision:
        reasons.append("preference_revision_changed")
    target = session.get(MaterialVersion, plan.target_material_version_id)
    if target is None or target.content_hash != plan.target_content_hash:
        reasons.append("target_content_changed")
    elif (material := session.get(Material, target.material_id)) is None:
        reasons.append("target_material_missing")
    elif material.active_version_id != target.id:
        reasons.append("target_version_inactive")
    expected_revisions = (plan.input_snapshot_json or {}).get("requirement_revisions", {})
    if expected_revisions:
        requirement_ids = [UUID(item) for item in expected_revisions]
        current_revisions = {
            str(requirement.id): requirement.revision
            for requirement in session.scalars(
                select(Requirement).where(Requirement.id.in_(requirement_ids))
            )
        }
        if any(current_revisions.get(item) != revision for item, revision in expected_revisions.items()):
            reasons.append("requirement_revision_changed")
    return reasons


def serialize_suggestion_plan(session: Session, plan: SuggestionPlan) -> dict:
    items = list(
        session.scalars(
            select(SuggestionPlanItem)
            .where(SuggestionPlanItem.suggestion_plan_id == plan.id)
            .order_by(SuggestionPlanItem.priority, SuggestionPlanItem.created_at)
        )
    )
    serialized_items = []
    for item in items:
        target = session.get(Evidence, item.target_evidence_id) if item.target_evidence_id else None
        suggestion = session.get(Suggestion, item.suggestion_id) if item.suggestion_id else None
        seen_suggestion_ids = set()
        while suggestion is not None and suggestion.id not in seen_suggestion_ids:
            seen_suggestion_ids.add(suggestion.id)
            newer = session.scalar(
                select(Suggestion)
                .where(
                    Suggestion.profile_id == plan.profile_id,
                    Suggestion.supersedes_suggestion_id == suggestion.id,
                )
                .order_by(Suggestion.revision.desc())
                .limit(1)
            )
            if newer is None:
                break
            suggestion = newer
        links = session.execute(
            select(SuggestionPlanItemRequirement, Requirement)
            .join(Requirement, Requirement.id == SuggestionPlanItemRequirement.requirement_id)
            .where(SuggestionPlanItemRequirement.suggestion_plan_item_id == item.id)
        ).all()
        serialized_items.append(
            {
                "id": item.id,
                "priority": item.priority,
                "primary_match_id": item.primary_match_id,
                "target_evidence_id": item.target_evidence_id,
                "target_locator_json": item.target_locator_json,
                "target_text_hash": item.target_text_hash,
                "target_text": target.text if target else "",
                "action": item.action,
                "character_budget": item.character_budget,
                "dedupe_group": item.dedupe_group,
                "conflict_status": item.conflict_status,
                "source_refs_json": item.source_refs_json,
                "status": item.status,
                "guard_status": suggestion.guard_status if suggestion else item.guard_status,
                "error_code": item.error_code,
                "current_decision": (
                    suggestion.current_decision.value
                    if suggestion is not None
                    and suggestion.current_decision != SuggestionDecision.PENDING
                    else item.current_decision
                ),
                "decision_revision": item.decision_revision,
                "decision_note": item.decision_note,
                "suggestion_id": suggestion.id if suggestion else item.suggestion_id,
                "suggestion_text": suggestion.proposed_text if suggestion else None,
                "suggestion_rationale": suggestion.rationale if suggestion else None,
                "requirements": [
                    {
                        "id": requirement.id,
                        "match_id": link.match_id,
                        "statement": requirement.statement,
                        "importance": requirement.importance.value,
                    }
                    for link, requirement in links
                ],
            }
        )
    return {
        "id": plan.id,
        "agent_run_id": plan.agent_run_id,
        "analysis_id": plan.analysis_id,
        "target_material_version_id": plan.target_material_version_id,
        "supersedes_plan_id": plan.supersedes_plan_id,
        "target_content_hash": plan.target_content_hash,
        "corpus_revision": plan.corpus_revision,
        "preference_revision": plan.preference_revision,
        "policy_version": plan.policy_version,
        "budget_json": plan.budget_json,
        "status": plan.status,
        "stale_reasons": plan_stale_reasons(session, plan),
        "created_at": plan.created_at,
        "items": serialized_items,
    }
