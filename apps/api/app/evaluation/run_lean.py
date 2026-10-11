from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.domain import ConversationFocusType
from app.copilot.orchestrator.c1_runner import C1CopilotRunner
from app.copilot.services.conversations import (
    create_conversation,
    create_user_turn_and_run,
)
from app.core.config import settings
from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    AnalysisStatus,
    JobDescription,
    JobDescriptionVersion,
    Material,
    MaterialVersion,
    Profile,
)
from app.db.session import SessionLocal
from app.evaluation.annotate import annotate_records, write_jsonl
from app.evaluation.baseline import run_case
from app.evaluation.collect_full import collect
from app.evaluation.scoring import EvaluationRecord, render_markdown, summarize


DEFAULT_CASES = Path("../../docs/LeanEvaluation/baseline-cases.json")
DEFAULT_RESULTS_ROOT = Path("../../docs/LeanEvaluation/results")


def _load_cases(path: Path, selected: set[str]) -> list[dict]:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    result = [case for case in cases if not selected or case["case_id"] in selected]
    if not result:
        raise ValueError("没有匹配到评测 Case。")
    unknown = selected - {case["case_id"] for case in cases}
    if unknown:
        raise ValueError("未知 Case：" + ", ".join(sorted(unknown)))
    return result


def _latest_analysis(session: Session, requested_id: UUID | None) -> Analysis:
    statement = select(Analysis).where(
        Analysis.profile_id == DEFAULT_PROFILE_ID,
        Analysis.status == AnalysisStatus.COMPLETED,
    )
    if requested_id is not None:
        statement = statement.where(Analysis.id == requested_id)
    else:
        statement = statement.order_by(Analysis.created_at.desc()).limit(1)
    analysis = session.scalar(statement)
    if analysis is None:
        qualifier = str(requested_id) if requested_id else "最近一次已完成的 Analysis"
        raise ValueError(f"找不到 {qualifier}，请先在页面完成一次岗位匹配。")
    return analysis


def _analysis_label(session: Session, analysis: Analysis) -> str:
    version = session.get(MaterialVersion, analysis.target_material_version_id)
    material = session.get(Material, version.material_id) if version else None
    jd_version = session.get(JobDescriptionVersion, analysis.jd_version_id)
    job = session.get(JobDescription, jd_version.job_description_id) if jd_version else None
    material_name = material.display_name if material else "未知简历"
    job_name = job.display_name if job else "未知岗位"
    return f"{material_name} × {job_name}"


def _run_turn(
    session: Session,
    runner: C1CopilotRunner,
    *,
    conversation_id: UUID,
    analysis: Analysis,
    text: str,
    case_id: str,
    turn_index: int,
):
    _, run = create_user_turn_and_run(
        session,
        conversation_id,
        content=[{"type": "text", "text": text}],
        reply_to_turn_id=None,
        client_context={
            "analysis_id": str(analysis.id),
            "target_material_version_id": str(analysis.target_material_version_id),
        },
        idempotency_key=f"lean-eval:{case_id}:{turn_index}:{uuid4()}",
    )
    session.commit()
    runner.run_once(session, run.id)
    session.commit()
    return run.id


def run_full_case(case: dict, analysis: Analysis) -> EvaluationRecord:
    with SessionLocal() as session:
        conversation = create_conversation(
            session,
            title=f"精简评测 {case['case_id']}",
            entrypoint=ConversationFocusType.ANALYSIS,
            context={
                "analysis_id": str(analysis.id),
                "target_material_version_id": str(analysis.target_material_version_id),
            },
        )
        session.commit()
        runner = C1CopilotRunner()
        run_ids = [
            _run_turn(
                session,
                runner,
                conversation_id=conversation.id,
                analysis=analysis,
                text=turn,
                case_id=case["case_id"],
                turn_index=index,
            )
            for index, turn in enumerate(case["turns"], start=1)
        ]
    return collect(case["case_id"], run_ids)


def _write_summary(output_dir: Path, records: list[EvaluationRecord]) -> None:
    summary = summarize(records)
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (output_dir / "report.md").write_text(
        render_markdown(summary),
        encoding="utf-8",
    )


def _preflight(analysis_id: UUID | None) -> tuple[UUID, str, str, str]:
    with SessionLocal() as session:
        analysis = _latest_analysis(session, analysis_id)
        resume = session.get(MaterialVersion, analysis.target_material_version_id)
        jd = session.get(JobDescriptionVersion, analysis.jd_version_id)
        if resume is None or jd is None:
            raise ValueError("Analysis 绑定的简历或 JD 版本已经不存在。")
        material = session.get(Material, resume.material_id)
        profile = session.get(Profile, DEFAULT_PROFILE_ID)
        if material is None or material.active_version_id != resume.id:
            raise ValueError(
                "Analysis 绑定的简历已不是活动版本，请先重新执行岗位匹配。"
            )
        if profile is None or analysis.corpus_revision != profile.corpus_revision:
            raise ValueError(
                "职业档案已在该 Analysis 后变化，请先重新执行岗位匹配。"
            )
        return analysis.id, _analysis_label(session, analysis), resume.normalized_text, jd.raw_text


def main() -> None:
    parser = argparse.ArgumentParser(description="一键运行 Career Copilot 精简对比评测")
    parser.add_argument("--execute", action="store_true", help="真实调用 Kimi 并执行评测")
    parser.add_argument(
        "--analysis-id",
        type=UUID,
        help="指定固定岗位匹配；默认使用最近一次",
    )
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--case-id", action="append", help="只运行指定 Case，可重复")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="只生成原始记录，稍后再运行 annotate",
    )
    args = parser.parse_args()

    cases = _load_cases(args.cases, set(args.case_id or []))
    analysis_id, label, resume_text, jd_text = _preflight(args.analysis_id)
    # Baseline 与完整版必须看到同一份简历和 JD；JSON 文本仅供分步运行。
    for case in cases:
        case["resume"] = resume_text
        case["jd"] = jd_text
    output_dir = args.output_dir or (
        DEFAULT_RESULTS_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    )

    print("Career Copilot 精简评测")
    print(f"固定岗位匹配：{label}")
    print(f"Analysis ID：{analysis_id}")
    print("Cases：" + ", ".join(case["case_id"] for case in cases))
    print(f"结果目录：{output_dir}")
    print("每个 Case 会运行 Direct LLM 与完整版；S3 各包含两轮对话。")
    if not args.execute:
        print("\n当前仅为预检，没有调用 Kimi。确认后添加 --execute。")
        return
    if not settings.moonshot_api_key:
        raise RuntimeError("未配置 MOONSHOT_API_KEY，不能执行真实评测。")

    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "run-config.json").write_text(
        json.dumps(
            {
                "analysis_id": str(analysis_id),
                "analysis_label": label,
                "model": settings.moonshot_model,
                "cases": cases,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    raw_path = output_dir / "records.raw.jsonl"
    records: list[EvaluationRecord] = []
    with SessionLocal() as session:
        analysis = _latest_analysis(session, analysis_id)
        session.expunge(analysis)

    for case in cases:
        print(f"\n[{case['case_id']}] 运行 Direct LLM Baseline…")
        records.append(run_case(case))
        write_jsonl(raw_path, records)
        print(f"[{case['case_id']}] 运行 Career Copilot 完整版…")
        records.append(run_full_case(case, analysis))
        write_jsonl(raw_path, records)

    print(f"\n原始记录已保存：{raw_path}")
    if args.non_interactive:
        print("稍后运行 app.evaluation.annotate 完成语义确认，再运行评分器。")
        return

    try:
        annotated = annotate_records(records)
    except (EOFError, KeyboardInterrupt):
        print("\n已停止人工确认；原始记录不受影响。")
        return
    annotated_path = output_dir / "records.annotated.jsonl"
    write_jsonl(annotated_path, annotated)
    _write_summary(output_dir, annotated)
    print(f"\n评测完成。正式报告：{output_dir / 'report.md'}")


if __name__ == "__main__":
    main()
