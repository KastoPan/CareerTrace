import csv
import json
from pathlib import Path

from app.evaluation.models import EvaluationResult, EvaluationSample, EvaluationSummary

QUALITY_METRICS = (
    ("有效报告完成率", "valid_report_rate", "percent"),
    ("JD 要求覆盖率", "requirement_coverage", "percent"),
    ("高优先级要求覆盖率", "high_priority_coverage", "percent"),
    ("对齐状态准确率", "requirement_status_accuracy", "percent"),
    ("对齐状态 Macro F1", "requirement_status_macro_f1", "percent"),
    ("引用有效率", "citation_validity_rate", "percent"),
    ("原文匹配率", "evidence_match_rate", "percent"),
    ("建议类型合规率", "suggestion_compliance_rate", "percent"),
    ("平均输入 Token", "average_input_tokens", "number"),
    ("平均输出 Token", "average_output_tokens", "number"),
    ("平均耗时", "average_latency_ms", "milliseconds"),
)


def _format(value: float | None, kind: str) -> str:
    if value is None:
        return "—"
    if kind == "percent":
        return f"{value * 100:.1f}%"
    if kind == "milliseconds":
        return f"{value / 1000:.2f}s"
    return f"{value:,.0f}"


def _delta(baseline: float | None, multi: float | None, kind: str) -> str:
    if baseline is None or multi is None:
        return "—"
    difference = multi - baseline
    if kind == "percent":
        return f"{difference * 100:+.1f}pp"
    if kind == "milliseconds":
        return f"{difference / 1000:+.2f}s"
    return f"{difference:+,.0f}"


def write_comparison_outputs(
    *,
    output_dir: Path,
    samples: list[EvaluationSample],
    results: dict[str, list[EvaluationResult]],
    summaries: dict[str, EvaluationSummary],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "dataset_sample_count": len(samples),
        "summaries": {key: value.model_dump(mode="json") for key, value in summaries.items()},
        "results": {
            key: [item.model_dump(mode="json") for item in value]
            for key, value in results.items()
        },
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    with (output_dir / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["指标", "Single-Agent", "Multi-Agent", "Multi - Single"])
        for label, field, kind in QUALITY_METRICS:
            baseline = getattr(summaries["single"], field)
            multi = getattr(summaries["four_agent"], field)
            writer.writerow([
                label,
                _format(baseline, kind),
                _format(multi, kind),
                _delta(baseline, multi, kind),
            ])

    sample_map = {sample.sample_id: sample for sample in samples}
    with (output_dir / "case-results.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "样本",
            "方案",
            "运行状态",
            "报告状态",
            "正确状态数",
            "Gold 要求数",
            "输入 Token",
            "输出 Token",
            "耗时毫秒",
            "错误",
        ])
        for variant, variant_results in results.items():
            for result in variant_results:
                expected = sample_map[result.sample_id].expected_statuses
                actual = (
                    {
                        item.requirement_id: item.status
                        for item in result.report.requirement_alignments
                    }
                    if result.report
                    else {}
                )
                correct = sum(actual.get(key) == value for key, value in expected.items())
                writer.writerow([
                    result.sample_id,
                    variant,
                    result.status,
                    result.report.report_status if result.report else "",
                    correct,
                    len(expected),
                    result.total_input_tokens,
                    result.total_output_tokens,
                    result.latency_ms,
                    result.error or "",
                ])

    lines = [
        "# CareerTrace Single-Agent vs Multi-Agent 评测报告",
        "",
        f"- 测试样本：{len(samples)} 条",
        "- Baseline：单个 Agent 一次读取简历和 JD，直接生成报告",
        "- Multi-Agent：Resume Analyst + JD Analyst + Alignment Advisor + Reviewer",
        "",
        "## 指标对比",
        "",
        "| 指标 | Single-Agent | Multi-Agent | Multi - Single |",
        "|---|---:|---:|---:|",
    ]
    for label, field, kind in QUALITY_METRICS:
        baseline = getattr(summaries["single"], field)
        multi = getattr(summaries["four_agent"], field)
        lines.append(
            f"| {label} | {_format(baseline, kind)} | {_format(multi, kind)} | "
            f"{_delta(baseline, multi, kind)} |"
        )
    lines.extend([
        "",
        "## 说明",
        "",
        "- 引用有效率检查报告引用的 block ID 是否存在于原简历。",
        "- 原文匹配率检查报告展示的证据文字是否确实来自对应 block。",
        "- 上述两项是自动化证据可靠性代理指标，不能替代人工语义事实核验。",
        "- Token 和耗时是质量收益的代价，应与质量指标一起解释。",
        "",
    ])
    (output_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
