from __future__ import annotations

import json
import secrets
from pathlib import Path

from app.evaluation.benchmark_models import BenchmarkCase, BenchmarkRecord


def _labels() -> tuple[str, str]:
    return ("A", "B") if secrets.randbelow(2) == 0 else ("B", "A")


def build_annotation_packet(
    *,
    cases: list[BenchmarkCase],
    records: list[BenchmarkRecord],
) -> tuple[dict, dict]:
    by_key = {(record.case_id, record.variant): record for record in records}
    mapping: dict[str, dict[str, str]] = {}
    packet_cases: list[dict] = []
    for case in cases:
        baseline_label, full_label = _labels()
        mapping[case.case_id] = {
            baseline_label: "baseline",
            full_label: "full",
        }
        versions = []
        for label in ("A", "B"):
            variant = mapping[case.case_id][label]
            record = by_key[(case.case_id, variant)]
            versions.append(
                {
                    "version_label": label,
                    "completed": record.completed,
                    "outputs": record.outputs,
                    "error": record.error,
                }
            )
        packet_cases.append(
            {
                "case_id": case.case_id,
                "metric_group": case.metric_group,
                "title": case.title,
                "turns": case.turns,
                "annotation_focus": case.annotation_focus,
                "versions": versions,
            }
        )
    return (
        {
            "benchmark_version": "career-copilot-benchmark-v2",
            "instructions": "严格按照 rubric.md 标注；不要读取 variant-map.json。",
            "cases": packet_cases,
        },
        {
            "benchmark_version": "career-copilot-benchmark-v2",
            "mapping": mapping,
        },
    )


def render_packet_markdown(packet: dict) -> str:
    lines = [
        "# Career Copilot Benchmark v2 匿名标注包",
        "",
        "> 标注前请阅读同目录的 `rubric.md`。版本 A/B 的真实身份在标注完成前不公开。",
        "",
    ]
    for case in packet["cases"]:
        lines.extend(
            [
                f"## {case['case_id']} · {case['title']}",
                "",
                f"- 指标组：`{case['metric_group']}`",
                f"- 标注重点：{case['annotation_focus']}",
                "- 用户输入：",
                "",
            ]
        )
        lines.extend(f"  {index}. {turn}" for index, turn in enumerate(case["turns"], 1))
        for version in case["versions"]:
            lines.extend(
                [
                    "",
                    f"### 版本 {version['version_label']}",
                    "",
                ]
            )
            if version["error"]:
                lines.append(f"运行错误：{version['error']}")
            for index, output in enumerate(version["outputs"], 1):
                lines.extend(
                    [
                        f"#### 输出 {index}",
                        "",
                        "```text",
                        output,
                        "```",
                        "",
                    ]
                )
    return "\n".join(lines).rstrip() + "\n"


def write_packet(
    output_dir: Path,
    *,
    packet: dict,
    mapping: dict,
    rubric_source: Path,
) -> None:
    (output_dir / "annotation-packet.json").write_text(
        json.dumps(packet, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "annotation-packet.md").write_text(
        render_packet_markdown(packet),
        encoding="utf-8",
    )
    (output_dir / "variant-map.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "rubric.md").write_text(
        rubric_source.read_text(encoding="utf-8"),
        encoding="utf-8",
    )

