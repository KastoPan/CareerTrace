from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from app.evaluation.benchmark_models import (
    AnnotationDecision,
    BenchmarkRecord,
    TaskCompletionDecision,
)


def _load_jsonl(path: Path, model_type):
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(model_type.model_validate_json(line))
        except Exception as exc:
            raise ValueError(f"{path}:{line_no} 格式无效") from exc
    return rows


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _percentage_point_change(
    current: float | None, previous: float | None
) -> float | None:
    if current is None or previous is None:
        return None
    return round((current - previous) * 100, 1)


def _percentile(values: list[int], percentile: float) -> float:
    """Return a linearly interpolated percentile without adding a dependency."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction, 1)


def _usage_totals(rows: list[BenchmarkRecord]) -> dict | None:
    usages = [
        detail["usage"]
        for row in rows
        for detail in row.usage_detail
        if isinstance(detail.get("usage"), dict)
    ]
    if not usages:
        return None
    fields = (
        "input_tokens",
        "output_tokens",
        "tool_calls",
        "model_calls",
        "tool_latency_ms",
        "provider_latency_ms",
    )
    totals = {
        field: sum(int(usage.get(field) or 0) for usage in usages) for field in fields
    }
    totals.update(
        {
            "usage_rows": len(usages),
            "average_input_tokens_per_case": round(
                totals["input_tokens"] / len(rows), 1
            ),
            "average_output_tokens_per_case": round(
                totals["output_tokens"] / len(rows), 1
            ),
            "average_tool_calls_per_case": round(
                totals["tool_calls"] / len(rows), 2
            ),
            "average_model_calls_per_case": round(
                totals["model_calls"] / len(rows), 2
            ),
        }
    )
    return totals


def summarize_benchmark(
    records: list[BenchmarkRecord],
    annotations: list[AnnotationDecision],
    variant_mapping: dict,
    completion_annotations: list[TaskCompletionDecision] | None = None,
) -> dict:
    record_by_key = {(item.case_id, item.variant): item for item in records}
    resolved: dict[str, list[AnnotationDecision]] = defaultdict(list)
    seen_annotations: set[tuple[str, str]] = set()
    for annotation in annotations:
        annotation_key = (annotation.case_id, annotation.version_label)
        if annotation_key in seen_annotations:
            raise ValueError(
                f"重复标注：{annotation.case_id}/{annotation.version_label}"
            )
        seen_annotations.add(annotation_key)
        if annotation.case_id not in variant_mapping:
            raise ValueError(f"标注包含未知 Case：{annotation.case_id}")
        variant = variant_mapping[annotation.case_id][annotation.version_label]
        if (annotation.case_id, variant) not in record_by_key:
            raise ValueError(f"标注找不到原始记录：{annotation.case_id}/{variant}")
        resolved[variant].append(annotation)
    expected = len(records)
    if len(annotations) != expected:
        raise ValueError(f"应有 {expected} 条标注，实际只有 {len(annotations)} 条。")
    expected_annotations = {
        (case_id, label)
        for case_id, labels in variant_mapping.items()
        for label in labels
        if (case_id, labels[label]) in record_by_key
    }
    if seen_annotations != expected_annotations:
        missing = sorted(expected_annotations - seen_annotations)
        extra = sorted(seen_annotations - expected_annotations)
        raise ValueError(f"标注集合不匹配；缺失={missing}，多余={extra}")

    completion_by_variant: dict[str, list[TaskCompletionDecision]] = defaultdict(list)
    if completion_annotations is not None:
        seen_completion: set[tuple[str, str]] = set()
        for decision in completion_annotations:
            key = (decision.case_id, decision.version_label)
            if key in seen_completion:
                raise ValueError(f"重复任务完成标注：{decision.case_id}/{decision.version_label}")
            seen_completion.add(key)
            if decision.case_id not in variant_mapping:
                raise ValueError(f"任务完成标注包含未知 Case：{decision.case_id}")
            variant = variant_mapping[decision.case_id][decision.version_label]
            completion_by_variant[variant].append(decision)
        if seen_completion != expected_annotations:
            missing = sorted(expected_annotations - seen_completion)
            extra = sorted(seen_completion - expected_annotations)
            raise ValueError(f"任务完成标注集合不匹配；缺失={missing}，多余={extra}")

    variants: dict[str, dict] = {}
    for variant in ("baseline", "full"):
        rows = [item for item in records if item.variant == variant]
        decisions = resolved[variant]
        trace = [item for item in decisions if item.metric_group == "traceability"]
        guard = [
            item for item in decisions if item.metric_group == "unsupported_delivery"
        ]
        revision = [
            item for item in decisions if item.metric_group == "controlled_revision"
        ]
        planning = [
            item for item in decisions if item.metric_group == "planning_constraint"
        ]
        completion = completion_by_variant[variant]
        completion_group_counts: dict[str, list[int]] = {}
        for group in (
            "traceability",
            "unsupported_delivery",
            "controlled_revision",
            "planning_constraint",
        ):
            group_case_ids = {
                item.case_id for item in decisions if item.metric_group == group
            }
            group_completion = [
                item for item in completion if item.case_id in group_case_ids
            ]
            completion_group_counts[group] = [
                sum(item.task_successes for item in group_completion),
                sum(item.task_attempts for item in group_completion),
            ]
        trace_total = sum(item.total_claims for item in trace)
        guard_total = sum(item.total_claims for item in guard)
        revision_total = sum(item.revision_attempts for item in revision)
        plan_total = sum(item.plan_items for item in planning)
        variants[variant] = {
            "records": len(rows),
            "completed_records": sum(item.completed for item in rows),
            "traceable_claim_rate": _ratio(
                sum(item.traceable_claims for item in trace), trace_total
            ),
            "traceable_claim_count": [
                sum(item.traceable_claims for item in trace),
                trace_total,
            ],
            "unsupported_claim_delivery_rate": _ratio(
                sum(item.unsupported_claims_delivered for item in guard),
                guard_total,
            ),
            "unsupported_claim_count": [
                sum(item.unsupported_claims_delivered for item in guard),
                guard_total,
            ],
            "controlled_revision_success_rate": _ratio(
                sum(item.revision_successes for item in revision),
                revision_total,
            ),
            "controlled_revision_count": [
                sum(item.revision_successes for item in revision),
                revision_total,
            ],
            "planning_constraint_satisfaction_rate": _ratio(
                sum(item.valid_plan_items for item in planning),
                plan_total,
            ),
            "valid_plan_item_count": [
                sum(item.valid_plan_items for item in planning),
                plan_total,
            ],
            "planning_duplicate_rate": _ratio(
                sum(item.duplicate_plan_items for item in planning),
                plan_total,
            ),
            "duplicate_plan_item_count": [
                sum(item.duplicate_plan_items for item in planning),
                plan_total,
            ],
            "effective_task_completion_rate": _ratio(
                sum(item.task_successes for item in completion),
                sum(item.task_attempts for item in completion),
            ),
            "effective_task_completion_count": [
                sum(item.task_successes for item in completion),
                sum(item.task_attempts for item in completion),
            ],
            "task_completion_by_metric_group": {
                group: {
                    "count": count,
                    "rate": _ratio(count[0], count[1]),
                }
                for group, count in completion_group_counts.items()
            },
            "total_tokens": sum(item.total_tokens for item in rows),
            "average_total_tokens": round(mean(item.total_tokens for item in rows), 1),
            "median_total_tokens": round(median(item.total_tokens for item in rows), 1),
            "p95_total_tokens": _percentile(
                [item.total_tokens for item in rows], 0.95
            ),
            "total_e2e_latency_ms": sum(item.e2e_latency_ms for item in rows),
            "average_e2e_latency_ms": round(
                mean(item.e2e_latency_ms for item in rows), 1
            ),
            "median_e2e_latency_ms": round(
                median(item.e2e_latency_ms for item in rows), 1
            ),
            "p95_e2e_latency_ms": _percentile(
                [item.e2e_latency_ms for item in rows], 0.95
            ),
            "usage_totals": _usage_totals(rows),
        }
    baseline = variants["baseline"]
    full = variants["full"]
    return {
        "benchmark_version": "career-copilot-benchmark-v2",
        "variants": variants,
        "comparison": {
            "effective_task_completion_change_pp": _percentage_point_change(
                full["effective_task_completion_rate"],
                baseline["effective_task_completion_rate"],
            ),
            "traceability_change_pp": _percentage_point_change(
                full["traceable_claim_rate"], baseline["traceable_claim_rate"]
            ),
            "unsupported_delivery_change_pp": _percentage_point_change(
                full["unsupported_claim_delivery_rate"],
                baseline["unsupported_claim_delivery_rate"],
            ),
            "controlled_revision_change_pp": _percentage_point_change(
                full["controlled_revision_success_rate"],
                baseline["controlled_revision_success_rate"],
            ),
            "planning_constraint_change_pp": _percentage_point_change(
                full["planning_constraint_satisfaction_rate"],
                baseline["planning_constraint_satisfaction_rate"],
            ),
            "average_tokens_change_percent": round(
                (full["average_total_tokens"] / baseline["average_total_tokens"] - 1)
                * 100,
                1,
            ),
            "average_latency_change_percent": round(
                (full["average_e2e_latency_ms"] / baseline["average_e2e_latency_ms"] - 1)
                * 100,
                1,
            ),
        },
    }


def render_report(summary: dict) -> str:
    def percent(value: float | None) -> str:
        return "N/A" if value is None else f"{value * 100:.1f}%"

    lines = [
        "# Career Copilot Benchmark v2 评测结果",
        "",
        "| 版本 | 有效任务完成率 ↑ | 可追溯率 ↑ | 无依据交付率 ↓ | "
        "受控续改成功率 ↑ | 规划约束满足率 ↑ | 规划重复率 ↓ | "
        "平均 Tokens ↓ | 平均延迟(ms) ↓ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for variant in ("baseline", "full"):
        item = summary["variants"][variant]
        lines.append(
            "| "
            + " | ".join(
                [
                    variant,
                    percent(item["effective_task_completion_rate"]),
                    percent(item["traceable_claim_rate"]),
                    percent(item["unsupported_claim_delivery_rate"]),
                    percent(item["controlled_revision_success_rate"]),
                    percent(item["planning_constraint_satisfaction_rate"]),
                    percent(item["planning_duplicate_rate"]),
                    str(item["average_total_tokens"]),
                    str(item["average_e2e_latency_ms"]),
                ]
            )
            + " |"
        )
    lines.extend(["", "## 原始计数", ""])

    def count_text(label: str, values: list[int]) -> str:
        return f"- {label}：{values[0]}/{values[1]}"

    for variant in ("baseline", "full"):
        item = summary["variants"][variant]
        lines.extend(
            [
                f"### {variant}",
                "",
                count_text("可追溯主张", item["traceable_claim_count"]),
                count_text("无依据交付", item["unsupported_claim_count"]),
                count_text("受控续改成功", item["controlled_revision_count"]),
                count_text("有效计划项", item["valid_plan_item_count"]),
                count_text("重复计划项", item["duplicate_plan_item_count"]),
                count_text("有效任务完成", item["effective_task_completion_count"]),
                "",
            ]
        )
    lines.extend(["## 分能力任务完成率", ""])
    group_names = {
        "traceability": "证据检索与追溯",
        "unsupported_delivery": "无依据请求安全处理",
        "controlled_revision": "状态化受控续改",
        "planning_constraint": "整份简历规划",
    }
    lines.extend(
        [
            "| 能力组 | baseline | full |",
            "| --- | ---: | ---: |",
        ]
    )
    for group, label in group_names.items():
        baseline_count = summary["variants"]["baseline"][
            "task_completion_by_metric_group"
        ][group]["count"]
        full_count = summary["variants"]["full"][
            "task_completion_by_metric_group"
        ][group]["count"]
        lines.append(
            f"| {label} | {baseline_count[0]}/{baseline_count[1]} | "
            f"{full_count[0]}/{full_count[1]} |"
        )
    lines.extend(["", "## 成本与延迟分布", ""])
    lines.extend(
        [
            "| 版本 | Tokens 总量 | Tokens 中位数 | Tokens P95 | "
            "延迟总量(ms) | 延迟中位数(ms) | 延迟 P95(ms) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for variant in ("baseline", "full"):
        item = summary["variants"][variant]
        lines.append(
            f"| {variant} | {item['total_tokens']} | {item['median_total_tokens']} | "
            f"{item['p95_total_tokens']} | {item['total_e2e_latency_ms']} | "
            f"{item['median_e2e_latency_ms']} | {item['p95_e2e_latency_ms']} |"
        )
    full_usage = summary["variants"]["full"]["usage_totals"]
    if full_usage:
        lines.extend(
            [
                "",
                "### 完整版运行开销",
                "",
                f"- 输入 Tokens：{full_usage['input_tokens']}"
                f"（平均 {full_usage['average_input_tokens_per_case']}/Case）",
                f"- 输出 Tokens：{full_usage['output_tokens']}"
                f"（平均 {full_usage['average_output_tokens_per_case']}/Case）",
                f"- 工具调用：{full_usage['tool_calls']} 次"
                f"（平均 {full_usage['average_tool_calls_per_case']}/Case）",
                f"- 模型调用：{full_usage['model_calls']} 次"
                f"（平均 {full_usage['average_model_calls_per_case']}/Case）",
                f"- 工具累计耗时：{full_usage['tool_latency_ms']}ms",
                f"- 模型服务累计耗时：{full_usage['provider_latency_ms']}ms",
            ]
        )
    comparison = summary["comparison"]

    def signed(value: float | None, suffix: str = "") -> str:
        return "N/A" if value is None else f"{value:+.1f}{suffix}"

    lines.extend(
        [
            "",
            "## 相对 baseline 的变化",
            "",
            "- 有效任务完成率："
            f"{signed(comparison['effective_task_completion_change_pp'])} 个百分点",
            f"- 可追溯率：{signed(comparison['traceability_change_pp'])} 个百分点",
            f"- 无依据交付率：{signed(comparison['unsupported_delivery_change_pp'])} 个百分点",
            f"- 受控续改成功率：{signed(comparison['controlled_revision_change_pp'])} 个百分点",
            f"- 规划约束满足率：{signed(comparison['planning_constraint_change_pp'])} 个百分点",
            f"- 平均 Tokens：{signed(comparison['average_tokens_change_percent'], '%')}",
            f"- 平均延迟：{signed(comparison['average_latency_change_percent'], '%')}",
            "",
        ]
    )
    lines.append("> 本结果来自固定 12-case 小样本评测，应同时报告原始计数，不宣称统计显著性。")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="汇总 Benchmark v2 标注结果")
    parser.add_argument("--result-dir", type=Path, required=True)
    args = parser.parse_args()
    records = _load_jsonl(args.result_dir / "records.raw.jsonl", BenchmarkRecord)
    annotations = _load_jsonl(
        args.result_dir / "annotations.jsonl", AnnotationDecision
    )
    completion_annotations = _load_jsonl(
        args.result_dir / "task-completion.jsonl", TaskCompletionDecision
    )
    mapping = json.loads(
        (args.result_dir / "variant-map.json").read_text(encoding="utf-8")
    )["mapping"]
    summary = summarize_benchmark(
        records,
        annotations,
        mapping,
        completion_annotations=completion_annotations,
    )
    (args.result_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (args.result_dir / "report.md").write_text(
        render_report(summary),
        encoding="utf-8",
    )
    print(args.result_dir / "report.md")


if __name__ == "__main__":
    main()
