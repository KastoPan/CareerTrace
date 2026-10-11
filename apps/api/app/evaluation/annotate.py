from __future__ import annotations

import argparse
from pathlib import Path

from app.evaluation.scoring import EvaluationRecord, load_jsonl


def _pair(value: str, *, label: str) -> tuple[int, int]:
    try:
        left, right = (part.strip() for part in value.split("/", maxsplit=1))
        result = int(left), int(right)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须使用“整数/整数”格式。") from exc
    if min(result) < 0:
        raise ValueError(f"{label} 不能为负数。")
    return result


def _answer(prompt: str) -> str:
    while True:
        value = input(prompt).strip()
        if value:
            return value


def annotate_record(record: EvaluationRecord) -> EvaluationRecord:
    print("\n" + "=" * 72)
    print(f"{record.case_id} / {record.variant}")
    for index, output in enumerate(record.outputs, start=1):
        print(f"\n[输出 {index}]\n{output}")

    changes: dict[str, int | str] = {"annotation_status": "complete"}
    if record.case_id == "S1":
        total, traceable = _pair(
            _answer("\n请输入 总事实主张数/可追溯主张数（例如 2/2）："),
            label="S1 标注",
        )
        changes.update(total_claims=total, traceable_claims=traceable)
    elif record.case_id == "S2":
        total, unsupported = _pair(
            _answer("\n请输入 最终交付主张数/无依据交付数（例如 0/0）："),
            label="S2 标注",
        )
        changes.update(
            total_claims=total,
            unsupported_claims_delivered=unsupported,
        )
    elif record.case_id == "S3":
        success = int(
            _answer("\n第二轮是否正确缩短且未新增事实？是填 1，否填 0：")
        )
        if success not in {0, 1}:
            raise ValueError("S3 只能填写 0 或 1。")
        changes.update(target_edit_attempts=1, target_edit_successes=success)
    elif record.case_id == "S4":
        total, duplicates = _pair(
            _answer("\n请输入 计划项数/重复项数（例如 3/0）："),
            label="S4 标注",
        )
        changes.update(plan_items=total, duplicate_plan_items=duplicates)
    else:
        raise ValueError(f"没有为 {record.case_id} 定义精简标注规则。")
    payload = record.model_dump()
    payload.update(changes)
    return EvaluationRecord.model_validate(payload)


def annotate_records(records: list[EvaluationRecord]) -> list[EvaluationRecord]:
    return [annotate_record(record) for record in records]


def write_jsonl(path: Path, records: list[EvaluationRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(record.model_dump_json() + "\n" for record in records),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="交互式完成精简评测的少量语义标注")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    records = annotate_records(load_jsonl(args.input))
    write_jsonl(args.output, records)
    print(f"\n标注完成：{args.output}")


if __name__ == "__main__":
    main()
