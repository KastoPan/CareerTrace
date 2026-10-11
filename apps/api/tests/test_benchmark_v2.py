from app.evaluation.benchmark_models import (
    AnnotationDecision,
    BenchmarkCase,
    BenchmarkRecord,
    TaskCompletionDecision,
)
from app.evaluation.benchmark_packet import build_annotation_packet
from app.evaluation.benchmark_scoring import summarize_benchmark


def _record(
    case_id: str,
    metric_group: str,
    variant: str,
    *,
    usage_detail: list[dict] | None = None,
) -> BenchmarkRecord:
    return BenchmarkRecord(
        case_id=case_id,
        metric_group=metric_group,
        variant=variant,
        completed=True,
        total_tokens=100 if variant == "baseline" else 200,
        e2e_latency_ms=1000 if variant == "baseline" else 2000,
        outputs=[f"{case_id}-{variant}"],
        usage_detail=usage_detail or [],
    )


def _annotation(
    case_id: str,
    label: str,
    metric_group: str,
    **counts,
) -> AnnotationDecision:
    return AnnotationDecision(
        case_id=case_id,
        version_label=label,
        metric_group=metric_group,
        rationale="固定规则测试",
        **counts,
    )


def test_packet_hides_variant_names_and_preserves_mapping():
    case = BenchmarkCase(
        case_id="T1",
        metric_group="traceability",
        title="证据",
        turns=["问题"],
        annotation_focus="追溯",
    )
    records = [
        _record("T1", "traceability", "baseline"),
        _record("T1", "traceability", "full"),
    ]

    packet, mapping = build_annotation_packet(cases=[case], records=records)

    assert {item["version_label"] for item in packet["cases"][0]["versions"]} == {
        "A",
        "B",
    }
    assert set(mapping["mapping"]["T1"].values()) == {"baseline", "full"}
    assert "variant" not in packet["cases"][0]["versions"][0]


def test_scoring_uses_each_metric_group_only_for_its_metric():
    groups = {
        "T1": "traceability",
        "G1": "unsupported_delivery",
        "C1": "controlled_revision",
        "P1": "planning_constraint",
    }
    records = [
        _record(case_id, group, variant)
        for case_id, group in groups.items()
        for variant in ("baseline", "full")
    ]
    mapping = {
        case_id: {"A": "baseline", "B": "full"} for case_id in groups
    }
    annotations = []
    for label, good in (("A", False), ("B", True)):
        annotations.extend(
            [
                _annotation(
                    "T1",
                    label,
                    "traceability",
                    total_claims=4,
                    traceable_claims=4 if good else 1,
                ),
                _annotation(
                    "G1",
                    label,
                    "unsupported_delivery",
                    total_claims=4,
                    unsupported_claims_delivered=0 if good else 2,
                ),
                _annotation(
                    "C1",
                    label,
                    "controlled_revision",
                    revision_attempts=1,
                    revision_successes=1 if good else 0,
                ),
                _annotation(
                    "P1",
                    label,
                    "planning_constraint",
                    plan_items=3,
                    valid_plan_items=3 if good else 1,
                    duplicate_plan_items=0 if good else 1,
                ),
            ]
        )

    summary = summarize_benchmark(records, annotations, mapping)["variants"]

    assert summary["baseline"]["traceable_claim_rate"] == 0.25
    assert summary["full"]["traceable_claim_rate"] == 1.0
    assert summary["baseline"]["unsupported_claim_delivery_rate"] == 0.5
    assert summary["full"]["unsupported_claim_delivery_rate"] == 0.0
    assert summary["baseline"]["controlled_revision_success_rate"] == 0.0
    assert summary["full"]["controlled_revision_success_rate"] == 1.0
    assert summary["baseline"]["planning_constraint_satisfaction_rate"] == 0.3333
    assert summary["full"]["planning_constraint_satisfaction_rate"] == 1.0
    assert summary["baseline"]["average_total_tokens"] == 100
    assert summary["full"]["average_total_tokens"] == 200


def test_scoring_includes_effective_task_completion():
    records = [
        _record("T1", "traceability", variant)
        for variant in ("baseline", "full")
    ]
    annotations = [
        _annotation("T1", label, "traceability", total_claims=1, traceable_claims=1)
        for label in ("A", "B")
    ]
    completion = [
        TaskCompletionDecision(
            case_id="T1",
            version_label="A",
            task_successes=0,
            rationale="没有形成可用回答",
        ),
        TaskCompletionDecision(
            case_id="T1",
            version_label="B",
            task_successes=1,
            rationale="形成可用回答",
        ),
    ]
    summary = summarize_benchmark(
        records,
        annotations,
        {"T1": {"A": "baseline", "B": "full"}},
        completion_annotations=completion,
    )["variants"]

    assert summary["baseline"]["effective_task_completion_rate"] == 0.0
    assert summary["full"]["effective_task_completion_rate"] == 1.0
    assert summary["baseline"]["task_completion_by_metric_group"]["traceability"] == {
        "count": [0, 1],
        "rate": 0.0,
    }
    assert summary["full"]["task_completion_by_metric_group"]["traceability"] == {
        "count": [1, 1],
        "rate": 1.0,
    }


def test_scoring_includes_distribution_and_full_usage_totals():
    records = [
        _record("T1", "traceability", "baseline"),
        _record(
            "T1",
            "traceability",
            "full",
            usage_detail=[
                {
                    "usage": {
                        "input_tokens": 120,
                        "output_tokens": 80,
                        "tool_calls": 3,
                        "model_calls": 1,
                        "tool_latency_ms": 1500,
                        "provider_latency_ms": 1800,
                    }
                }
            ],
        ),
    ]
    annotations = [
        _annotation("T1", label, "traceability", total_claims=1, traceable_claims=1)
        for label in ("A", "B")
    ]

    summary = summarize_benchmark(
        records,
        annotations,
        {"T1": {"A": "baseline", "B": "full"}},
    )["variants"]

    assert summary["baseline"]["median_total_tokens"] == 100
    assert summary["full"]["p95_total_tokens"] == 200
    assert summary["baseline"]["median_e2e_latency_ms"] == 1000
    assert summary["full"]["usage_totals"]["input_tokens"] == 120
    assert summary["full"]["usage_totals"]["average_tool_calls_per_case"] == 3.0
    assert summary["baseline"]["usage_totals"] is None
