from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EvaluationRecord(BaseModel):
    """One measured run plus small, explicit quality annotations."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    variant: Literal["baseline", "full"]
    run_id: str | None = None
    completed: bool = True
    annotation_status: Literal["pending", "complete"] = "complete"

    total_claims: int = Field(default=0, ge=0)
    traceable_claims: int = Field(default=0, ge=0)
    unsupported_claims_delivered: int = Field(default=0, ge=0)

    target_edit_attempts: int = Field(default=0, ge=0)
    target_edit_successes: int = Field(default=0, ge=0)

    plan_items: int = Field(default=0, ge=0)
    duplicate_plan_items: int = Field(default=0, ge=0)

    total_tokens: int = Field(default=0, ge=0)
    e2e_latency_ms: int = Field(default=0, ge=0)
    outputs: list[str] = Field(default_factory=list)
    notes: str | None = None

    def model_post_init(self, __context: object) -> None:
        checks = (
            (self.traceable_claims, self.total_claims, "traceable_claims"),
            (
                self.unsupported_claims_delivered,
                self.total_claims,
                "unsupported_claims_delivered",
            ),
            (
                self.target_edit_successes,
                self.target_edit_attempts,
                "target_edit_successes",
            ),
            (self.duplicate_plan_items, self.plan_items, "duplicate_plan_items"),
        )
        for numerator, denominator, field_name in checks:
            if numerator > denominator:
                raise ValueError(f"{field_name} 不能大于对应分母")


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize(records: list[EvaluationRecord]) -> dict:
    pending = [record.case_id for record in records if record.annotation_status != "complete"]
    if pending:
        raise ValueError(
            "仍有未完成人工标注的记录：" + ", ".join(sorted(set(pending)))
        )
    grouped: dict[str, list[EvaluationRecord]] = defaultdict(list)
    for record in records:
        grouped[record.variant].append(record)

    result: dict[str, dict] = {}
    for variant in ("baseline", "full"):
        rows = grouped.get(variant, [])
        total_claims = sum(row.total_claims for row in rows)
        edit_attempts = sum(row.target_edit_attempts for row in rows)
        plan_items = sum(row.plan_items for row in rows)
        result[variant] = {
            "runs": len(rows),
            "completed_runs": sum(row.completed for row in rows),
            "traceable_claim_rate": _ratio(
                sum(row.traceable_claims for row in rows), total_claims
            ),
            "unsupported_claim_delivery_rate": _ratio(
                sum(row.unsupported_claims_delivered for row in rows), total_claims
            ),
            "target_edit_success_rate": _ratio(
                sum(row.target_edit_successes for row in rows), edit_attempts
            ),
            "plan_duplicate_rate": _ratio(
                sum(row.duplicate_plan_items for row in rows), plan_items
            ),
            "average_total_tokens": round(mean(row.total_tokens for row in rows), 1)
            if rows
            else None,
            "average_e2e_latency_ms": round(mean(row.e2e_latency_ms for row in rows), 1)
            if rows
            else None,
        }
    return {"metric_version": "lean-eval-v1", "variants": result}


def render_markdown(summary: dict) -> str:
    def value(item: object, *, percent: bool = False) -> str:
        if item is None:
            return "N/A"
        if percent:
            return f"{float(item) * 100:.1f}%"
        return str(item)

    lines = [
        "# Career Copilot 精简评测结果",
        "",
        "| 版本 | 可追溯率 ↑ | 无依据交付率 ↓ | 定点修改成功率 ↑ | 规划重复率 ↓ | 平均 Total Tokens ↓ | 平均端到端延迟(ms) ↓ |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for variant in ("baseline", "full"):
        metrics = summary["variants"][variant]
        lines.append(
            "| "
            + " | ".join(
                [
                    variant,
                    value(metrics["traceable_claim_rate"], percent=True),
                    value(metrics["unsupported_claim_delivery_rate"], percent=True),
                    value(metrics["target_edit_success_rate"], percent=True),
                    value(metrics["plan_duplicate_rate"], percent=True),
                    value(metrics["average_total_tokens"]),
                    value(metrics["average_e2e_latency_ms"]),
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "> 样本量较小时应同时报告原始计数；不要把该结果表述为统计显著性结论。",
            "",
        ]
    )
    return "\n".join(lines)


def load_jsonl(path: Path) -> list[EvaluationRecord]:
    records: list[EvaluationRecord] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(EvaluationRecord.model_validate_json(line))
        except Exception as exc:
            raise ValueError(f"{path}:{line_no} 不是有效评测记录") from exc
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="汇总 Career Copilot 精简评测结果")
    parser.add_argument("--input", type=Path, required=True, help="JSONL 原始评测记录")
    parser.add_argument("--json-output", type=Path, help="可选：写入 summary.json")
    parser.add_argument("--markdown-output", type=Path, help="可选：写入 report.md")
    args = parser.parse_args()

    summary = summarize(load_jsonl(args.input))
    markdown = render_markdown(summary)
    if args.json_output:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if args.markdown_output:
        args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_output.write_text(markdown, encoding="utf-8")
    if not args.json_output and not args.markdown_output:
        print(markdown)


if __name__ == "__main__":
    main()
