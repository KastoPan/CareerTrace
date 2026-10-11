import re
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.copilot.db_models import AgentRun, GuardClaim, GuardClaimSource, GuardReport
from app.copilot.domain import GuardOverallStatus, GuardSourceRole, GuardVerdict
from app.copilot.hashing import payload_hash
from app.copilot.services.runs import add_provider_usage
from app.db.models import DEFAULT_PROFILE_ID
from app.providers.moonshot import guard_copilot_claims
from app.providers.telemetry import capture_provider_calls


NUMBER_PATTERN = re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?%?")


def _normalized_source_text(value: str) -> str:
    value = re.sub(r"^[\s\-*•]+", "", value.strip())
    value = re.sub(r"\s+", "", value)
    return value.rstrip("。；;.")


def evaluate_suggestion(
    session: Session,
    *,
    run_id: UUID,
    step_id: UUID,
    target_type: str,
    target_ref_id: UUID | None,
    context_package_id: UUID,
    proposed_text: str,
    claims: list[dict],
    facts: list[dict],
    evidence: list[dict],
    boundary: dict,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    supersedes_report_id: UUID | None = None,
    rewrite_attempt: int = 0,
) -> GuardReport:
    valid_fact_ids = {item["id"] for item in facts}
    valid_evidence_ids = {item["id"] for item in evidence}
    clarification_fact_ids = {item["id"] for item in facts if item.get("source_type") == "clarification"}
    evidence_text_by_id = {item["id"]: item.get("text", "") for item in evidence}
    source_text = "\n".join(
        [item.get("statement", "") for item in facts]
        + [item.get("text", "") for item in evidence]
    ).lower()
    deterministic_failures: dict[str, tuple[str, str]] = {}
    exact_supported: set[str] = set()
    forbidden = [str(item).lower() for item in boundary.get("forbidden", []) if item]
    for claim in claims:
        text = str(claim.get("text", ""))
        if not text or text not in proposed_text:
            deterministic_failures[text] = ("CLAIM_SPAN_INVALID", "主张必须是建议文案中的连续文本。")
            continue
        if not set(claim.get("fact_ids", [])).issubset(valid_fact_ids) or not set(
            claim.get("evidence_ids", [])
        ).issubset(valid_evidence_ids):
            deterministic_failures[text] = ("SOURCE_REF_INVALID", "主张引用了上下文之外的来源。")
            continue
        has_confirmed_clarification = bool(set(claim.get("fact_ids", [])) & clarification_fact_ids)
        if not claim.get("fact_ids") or (not claim.get("evidence_ids") and not has_confirmed_clarification):
            deterministic_failures[text] = ("SOURCE_REQUIRED", "事实性主张缺少 Fact 或 Evidence。")
            continue
        missing_numbers = [item for item in NUMBER_PATTERN.findall(text) if item.lower() not in source_text]
        if missing_numbers:
            deterministic_failures[text] = ("UNSUPPORTED_NUMBER", "主张包含来源中不存在的数字。")
            continue
        if any(item in text.lower() for item in forbidden):
            deterministic_failures[text] = ("BOUNDARY_VIOLATION", "主张触碰了 Match 的禁止表达边界。")
            continue
        normalized_claim = _normalized_source_text(text)
        referenced_evidence_texts = [
            evidence_text_by_id[item]
            for item in claim.get("evidence_ids", [])
            if item in evidence_text_by_id
        ]
        if normalized_claim and any(
            normalized_claim in _normalized_source_text(item)
            for item in referenced_evidence_texts
        ):
            exact_supported.add(text)

    semantic = None
    semantic_claims = [
        claim
        for claim in claims
        if str(claim.get("text", "")) not in deterministic_failures
        and str(claim.get("text", "")) not in exact_supported
    ]
    if semantic_claims:
        try:
            with capture_provider_calls() as provider_calls:
                semantic = guard_copilot_claims(
                    claims=semantic_claims,
                    facts=facts,
                    evidence=evidence,
                    boundary=boundary,
                )
        finally:
            run = session.get(AgentRun, run_id)
            if run is not None:
                add_provider_usage(run, [metric.as_dict() for metric in provider_calls])
    semantic_decisions = list(semantic.claims) if semantic else []
    decisions = {item.claim_text: item for item in semantic_decisions}
    if len(semantic_decisions) == len(semantic_claims):
        for draft, decision in zip(semantic_claims, semantic_decisions, strict=True):
            decisions.setdefault(str(draft.get("text", "")), decision)
    report = GuardReport(
        id=uuid4(), profile_id=profile_id, agent_run_id=run_id, agent_step_id=step_id,
        target_type=target_type, target_ref_id=target_ref_id,
        context_package_id=context_package_id, supersedes_report_id=supersedes_report_id,
        guard_version="evidence-guard-v1.2",
        overall_status=GuardOverallStatus.PASS, rewrite_attempt=rewrite_attempt,
        input_hash=payload_hash({"text": proposed_text, "claims": claims}),
    )
    session.add(report)
    session.flush()
    has_partial = False
    has_block = False
    for draft in claims:
        text = str(draft.get("text", ""))
        start = proposed_text.find(text)
        failure = deterministic_failures.get(text)
        decision = decisions.get(text)
        if failure:
            verdict = GuardVerdict.UNSUPPORTED
            reason_code, constraint = failure
            fact_ids: list[str] = []
            evidence_ids: list[str] = []
            max_strength = None
            has_block = True
        elif text in exact_supported:
            verdict = GuardVerdict.ENTAILED
            reason_code = None
            constraint = None
            max_strength = str(draft.get("strength", "mentioned"))
            fact_ids = [item for item in draft.get("fact_ids", []) if item in valid_fact_ids]
            evidence_ids = [item for item in draft.get("evidence_ids", []) if item in valid_evidence_ids]
        elif decision is None:
            verdict = GuardVerdict.UNSUPPORTED
            reason_code, constraint = "GUARD_RESULT_MISSING", "删除未完成校验的主张。"
            fact_ids, evidence_ids, max_strength = [], [], None
            has_block = True
        else:
            verdict = GuardVerdict(decision.verdict)
            reason_code = decision.reason_code
            constraint = decision.safe_rewrite_constraint
            max_strength = decision.max_strength
            fact_ids = [item for item in decision.supporting_fact_ids if item in valid_fact_ids]
            evidence_ids = [item for item in decision.supporting_evidence_ids if item in valid_evidence_ids]
            if verdict in {GuardVerdict.ENTAILED, GuardVerdict.PARTIALLY_SUPPORTED}:
                fact_ids = fact_ids or [
                    item for item in draft.get("fact_ids", []) if item in valid_fact_ids
                ]
                evidence_ids = evidence_ids or [
                    item
                    for item in draft.get("evidence_ids", [])
                    if item in valid_evidence_ids
                ]
            has_confirmed_clarification = bool(set(fact_ids) & clarification_fact_ids)
            if verdict in {GuardVerdict.ENTAILED, GuardVerdict.PARTIALLY_SUPPORTED} and (
                not fact_ids or (not evidence_ids and not has_confirmed_clarification)
            ):
                verdict = GuardVerdict.UNSUPPORTED
                reason_code = "SOURCE_REQUIRED"
                constraint = "删除该主张，或补充同时包含可信事实和原始 Evidence 的来源。"
            has_block = has_block or verdict in {GuardVerdict.UNSUPPORTED, GuardVerdict.CONTRADICTED}
            has_partial = has_partial or verdict == GuardVerdict.PARTIALLY_SUPPORTED
        claim = GuardClaim(
            id=uuid4(), profile_id=profile_id, guard_report_id=report.id,
            start_offset=max(start, 0), end_offset=max(start, 0) + len(text),
            claim_text_hash=payload_hash(text), claim_type=str(draft.get("claim_type", "other")),
            requested_strength=str(draft.get("strength", "mentioned")), verdict=verdict,
            max_strength=max_strength, reason_code=reason_code,
            safe_rewrite_constraint=constraint,
        )
        session.add(claim)
        session.flush()
        session.add_all(
            GuardClaimSource(guard_claim_id=claim.id, source_type="career_fact", source_ref_id=UUID(item), role=GuardSourceRole.SUPPORTING)
            for item in fact_ids
        )
        session.add_all(
            GuardClaimSource(guard_claim_id=claim.id, source_type="evidence", source_ref_id=UUID(item), role=GuardSourceRole.SUPPORTING)
            for item in evidence_ids
        )
    if not claims or has_block:
        report.overall_status = GuardOverallStatus.BLOCK
    elif has_partial:
        report.overall_status = GuardOverallStatus.REVISE
    session.flush()
    return report
