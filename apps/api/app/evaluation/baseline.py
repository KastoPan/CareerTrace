from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from openai import OpenAI

from app.core.config import settings
from app.evaluation.scoring import EvaluationRecord


SYSTEM_PROMPT = """你是一个普通的简历修改助手。根据用户提供的简历、JD 和后续要求直接回答。
你没有外部工具、职业事实库、Evidence Guard 或全局规划器。不要声称使用了这些能力；不要故意编造
输入中不存在的经历。输出自然、简洁的中文建议。"""


def _client() -> OpenAI:
    if not settings.moonshot_api_key:
        raise RuntimeError("未配置 MOONSHOT_API_KEY，不能运行 Direct LLM Baseline。")
    return OpenAI(
        api_key=settings.moonshot_api_key,
        base_url="https://api.moonshot.cn/v1",
        timeout=settings.moonshot_timeout_seconds,
        max_retries=0,
    )


def run_case(case: dict) -> EvaluationRecord:
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    context = (
        f"简历：\n{case['resume']}\n\n"
        f"目标 JD：\n{case['jd']}\n\n"
        "以下是用户任务。"
    )
    total_tokens = 0
    outputs: list[str] = []
    started = time.perf_counter()
    for index, turn in enumerate(case["turns"]):
        content = f"{context}\n\n{turn}" if index == 0 else turn
        messages.append({"role": "user", "content": content})
        response = _client().chat.completions.create(
            model=settings.moonshot_model,
            messages=messages,
            max_tokens=1800,
            # kimi-k2.6 currently accepts only the provider-defined value 0.6.
            temperature=0.6,
            extra_body={"thinking": {"type": "disabled"}},
        )
        answer = response.choices[0].message.content or ""
        outputs.append(answer)
        messages.append({"role": "assistant", "content": answer})
        usage = response.usage
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        total_tokens += int(
            getattr(usage, "total_tokens", 0) or prompt_tokens + completion_tokens
        )
    return EvaluationRecord(
        case_id=case["case_id"],
        variant="baseline",
        completed=True,
        annotation_status="pending",
        total_tokens=total_tokens,
        e2e_latency_ms=round((time.perf_counter() - started) * 1000),
        outputs=outputs,
        notes="请按 annotation-guide.md 标注四个质量指标后改为 complete。",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="运行 Direct LLM 对比基线")
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case-id", action="append", help="只运行指定 Case，可重复传入")
    args = parser.parse_args()

    payload = json.loads(args.cases.read_text(encoding="utf-8"))
    selected = set(args.case_id or [])
    cases = [
        case
        for case in payload["cases"]
        if not selected or case["case_id"] in selected
    ]
    if not cases:
        raise ValueError("没有匹配到要运行的 Case。")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("a", encoding="utf-8") as handle:
        for case in cases:
            record = run_case(case)
            handle.write(record.model_dump_json() + "\n")
            handle.flush()
            print(f"{case['case_id']}: baseline completed")


if __name__ == "__main__":
    main()
