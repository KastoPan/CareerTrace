import re

from app.evaluation.models import EvaluationResult, EvaluationSample, EvaluationSummary

ALIGNMENT_STATUSES = (
    "explicitly_covered",
    "partially_expressed",
    "needs_verification",
    "not_observed",
    "conflicting",
)

ALLOWED_SUGGESTIONS = {
    "explicitly_covered": {"keep", "clarify"},
    "partially_expressed": {"clarify", "verify_then_add"},
    "needs_verification": {"verify_then_add", "do_not_claim"},
    "not_observed": {"learn_then_add", "do_not_claim"},
    "conflicting": {"clarify", "learn_then_add", "do_not_claim"},
}


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", value).strip("“”\"'。，；：,. ;:").lower()


def _macro_f1(gold: list[str], predicted: list[str]) -> float | None:
    if not gold:
        return None
    scores = []
    for label in ALIGNMENT_STATUSES:
        true_positive = sum(g == label and p == label for g, p in zip(gold, predicted))
        false_positive = sum(g != label and p == label for g, p in zip(gold, predicted))
        false_negative = sum(g == label and p != label for g, p in zip(gold, predicted))
        if true_positive + false_positive + false_negative == 0:
            continue
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0
        )
        scores.append(2 * precision * recall / (precision + recall) if precision + recall else 0)
    return sum(scores) / len(scores) if scores else None


def summarize(
    *,
    variant: str,
    samples: list[EvaluationSample],
    results: list[EvaluationResult],
) -> EvaluationSummary:
    sample_map = {sample.sample_id: sample for sample in samples}
    completed = [result for result in results if result.status == "completed" and result.report]

    expected_pairs = 0
    correct_pairs = 0
    covered_pairs = 0
    expected_high = 0
    covered_high = 0
    gold_statuses: list[str] = []
    predicted_statuses: list[str] = []
    citation_count = 0
    valid_citation_count = 0
    matched_evidence_count = 0
    suggestion_count = 0
    compliant_suggestion_count = 0
    for result in completed:
        sample = sample_map[result.sample_id]
        actual_items = {item.requirement_id: item for item in result.report.requirement_alignments}
        actual = {key: item.status for key, item in actual_items.items()}
        for requirement_id, expected_status in sample.expected_statuses.items():
            expected_pairs += 1
            covered_pairs += requirement_id in actual
            correct_pairs += actual.get(requirement_id) == expected_status
            gold_statuses.append(expected_status)
            predicted_statuses.append(actual.get(requirement_id, "__missing__"))
        for requirement_id in sample.high_priority_requirement_ids:
            expected_high += 1
            covered_high += requirement_id in actual

        blocks = {block.block_id: block.text for block in sample.parsed_resume.blocks}
        for item in result.report.requirement_alignments:
            suggestion_count += 1
            compliant_suggestion_count += item.suggestion_type in ALLOWED_SUGGESTIONS[item.status]
            for source in item.sources:
                citation_count += 1
                referenced = [blocks.get(block_id) for block_id in source.source_block_ids]
                valid = all(text is not None for text in referenced)
                valid_citation_count += valid
                if valid:
                    evidence = _normalize_text(source.evidence_text)
                    source_text = _normalize_text(" ".join(text or "" for text in referenced))
                    matched_evidence_count += bool(evidence and evidence in source_text)

    completed_count = len(completed)

    return EvaluationSummary(
        variant=variant,
        sample_count=len(samples),
        completed_count=len(completed),
        valid_report_rate=len(completed) / len(samples) if samples else 0,
        requirement_coverage=(covered_pairs / expected_pairs if expected_pairs else None),
        requirement_status_accuracy=(correct_pairs / expected_pairs if expected_pairs else None),
        requirement_status_macro_f1=_macro_f1(gold_statuses, predicted_statuses),
        high_priority_coverage=(covered_high / expected_high if expected_high else None),
        citation_validity_rate=(valid_citation_count / citation_count if citation_count else None),
        evidence_match_rate=(matched_evidence_count / citation_count if citation_count else None),
        suggestion_compliance_rate=(
            compliant_suggestion_count / suggestion_count if suggestion_count else None
        ),
        total_input_tokens=sum(result.total_input_tokens for result in results),
        total_output_tokens=sum(result.total_output_tokens for result in results),
        total_latency_ms=sum(result.latency_ms for result in results),
        average_input_tokens=(
            sum(result.total_input_tokens for result in completed) / completed_count
            if completed_count
            else 0
        ),
        average_output_tokens=(
            sum(result.total_output_tokens for result in completed) / completed_count
            if completed_count
            else 0
        ),
        average_latency_ms=(
            sum(result.latency_ms for result in completed) / completed_count
            if completed_count
            else 0
        ),
    )
