from __future__ import annotations

import argparse
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.copilot.db_models import AgentRun, ConversationTurn
from app.copilot.domain import AgentRunState, TurnRole
from app.db.session import SessionLocal
from app.evaluation.scoring import EvaluationRecord


def _turn_text(turn: ConversationTurn) -> str:
    return "\n".join(
        str(block.get("text", ""))
        for block in (turn.content_json or [])
        if block.get("type") == "text"
    )


def collect(case_id: str, run_ids: list[UUID]) -> EvaluationRecord:
    with SessionLocal() as session:
        runs = [session.get(AgentRun, run_id) for run_id in run_ids]
        if any(run is None for run in runs):
            missing = [str(run_id) for run_id, run in zip(run_ids, runs) if run is None]
            raise ValueError("未找到 AgentRun：" + ", ".join(missing))
        concrete_runs = [run for run in runs if run is not None]
        turns = list(
            session.scalars(
                select(ConversationTurn)
                .where(
                    ConversationTurn.agent_run_id.in_(run_ids),
                    ConversationTurn.role == TurnRole.ASSISTANT,
                )
                .order_by(ConversationTurn.created_at, ConversationTurn.sequence_no)
            )
        )
        total_tokens = sum(
            int((run.usage_json or {}).get("total_tokens", 0) or 0)
            for run in concrete_runs
        )
        e2e_latency_ms = sum(
            int((run.usage_json or {}).get("e2e_latency_ms", 0) or 0)
            for run in concrete_runs
        )
        return EvaluationRecord(
            case_id=case_id,
            variant="full",
            run_id=",".join(str(run.id) for run in concrete_runs),
            completed=all(run.state == AgentRunState.COMPLETED for run in concrete_runs),
            annotation_status="pending",
            total_tokens=total_tokens,
            e2e_latency_ms=e2e_latency_ms,
            outputs=[_turn_text(turn) for turn in turns],
            notes=(
                "成本来自 AgentRun.usage_json；请按 annotation-guide.md 标注质量指标后改为 complete。"
            ),
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 Career Copilot 完整版评测记录")
    parser.add_argument("--case-id", required=True)
    parser.add_argument(
        "--run-id",
        action="append",
        required=True,
        type=UUID,
        help="该 Case 对应的 AgentRun ID；多轮 Case 可重复传入",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    record = collect(args.case_id, args.run_id)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")
    print(f"{args.case_id}: full run exported")


if __name__ == "__main__":
    main()

