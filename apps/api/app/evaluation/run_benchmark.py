from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from app.copilot.db_models import AgentRun
from app.core.config import settings
from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    AnalysisStatus,
    JobDescription,
    JobDescriptionVersion,
    Material,
    MaterialStatus,
    MaterialVersion,
    Profile,
)
from app.db.session import SessionLocal
from app.evaluation.baseline import run_case
from app.evaluation.benchmark_models import BenchmarkCase, BenchmarkRecord
from app.evaluation.benchmark_packet import build_annotation_packet, write_packet
from app.evaluation.run_lean import run_full_case

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_CASES = REPOSITORY_ROOT / "docs/LeanEvaluation/v2/cases.json"
DEFAULT_RUBRIC = REPOSITORY_ROOT / "docs/LeanEvaluation/v2/rubric.md"
DEFAULT_RESULTS_ROOT = REPOSITORY_ROOT / "docs/LeanEvaluation/v2/results"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_cases(path: Path, selected: set[str]) -> list[BenchmarkCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = [BenchmarkCase.model_validate(item) for item in payload["cases"]]
    unknown = selected - {item.case_id for item in cases}
    if unknown:
        raise ValueError("未知 Case：" + ", ".join(sorted(unknown)))
    result = [item for item in cases if not selected or item.case_id in selected]
    if not result:
        raise ValueError("没有匹配到评测 Case。")
    return result


def _analysis_snapshot(analysis_id: UUID | None) -> tuple[Analysis, dict]:
    with SessionLocal() as session:
        statement = select(Analysis).where(
            Analysis.profile_id == DEFAULT_PROFILE_ID,
            Analysis.status == AnalysisStatus.COMPLETED,
        )
        if analysis_id is None:
            statement = statement.order_by(Analysis.created_at.desc()).limit(1)
        else:
            statement = statement.where(Analysis.id == analysis_id)
        analysis = session.scalar(statement)
        if analysis is None:
            raise ValueError("没有找到指定的已完成 Analysis。")
        resume_version = session.get(
            MaterialVersion, analysis.target_material_version_id
        )
        jd_version = session.get(JobDescriptionVersion, analysis.jd_version_id)
        if resume_version is None or jd_version is None:
            raise ValueError("Analysis 绑定的简历或 JD 版本已不存在。")
        material = session.get(Material, resume_version.material_id)
        job = session.get(JobDescription, jd_version.job_description_id)
        profile = session.get(Profile, DEFAULT_PROFILE_ID)
        if material is None or job is None or profile is None:
            raise ValueError("Analysis 的 Profile、材料或岗位记录不完整。")
        if material.status != MaterialStatus.ACTIVE:
            raise ValueError("Analysis 绑定的简历材料已删除。")
        if material.active_version_id != resume_version.id:
            raise ValueError("Analysis 绑定的简历已不是活动版本。")
        if analysis.corpus_revision != profile.corpus_revision:
            raise ValueError("职业档案已在该 Analysis 后变化，请重新执行岗位匹配。")
        snapshot = {
            "analysis_id": str(analysis.id),
            "analysis_created_at": analysis.created_at.isoformat(),
            "corpus_revision": analysis.corpus_revision,
            "resume": {
                "material_id": str(material.id),
                "material_version_id": str(resume_version.id),
                "display_name": material.display_name,
                "version_no": resume_version.version_no,
                "content_hash": resume_version.content_hash,
                "snapshot_sha256": _sha256(resume_version.normalized_text),
                "text": resume_version.normalized_text,
            },
            "job": {
                "job_description_id": str(job.id),
                "jd_version_id": str(jd_version.id),
                "display_name": job.display_name,
                "version_no": jd_version.version_no,
                "content_hash": jd_version.content_hash,
                "snapshot_sha256": _sha256(jd_version.raw_text),
                "text": jd_version.raw_text,
            },
        }
        session.expunge(analysis)
        return analysis, snapshot


def _assert_snapshot_unchanged(expected: dict) -> None:
    _, current = _analysis_snapshot(UUID(expected["analysis_id"]))
    checks = (
        current["corpus_revision"] == expected["corpus_revision"],
        current["resume"]["material_version_id"]
        == expected["resume"]["material_version_id"],
        current["resume"]["snapshot_sha256"]
        == expected["resume"]["snapshot_sha256"],
        current["job"]["jd_version_id"] == expected["job"]["jd_version_id"],
        current["job"]["snapshot_sha256"] == expected["job"]["snapshot_sha256"],
    )
    if not all(checks):
        raise RuntimeError("评测运行期间 Analysis、简历、JD 或职业档案发生变化，已停止。")


def _print_preflight(snapshot: dict, cases: list[BenchmarkCase]) -> None:
    resume = snapshot["resume"]
    job = snapshot["job"]
    print("Career Copilot Benchmark v2 预检")
    print(f"Analysis ID：{snapshot['analysis_id']}")
    print(
        f"简历：{resume['display_name']} · v{resume['version_no']} · "
        f"sha256 {resume['snapshot_sha256'][:12]}"
    )
    print(
        f"岗位：{job['display_name']} · v{job['version_no']} · "
        f"sha256 {job['snapshot_sha256'][:12]}"
    )
    print(f"Corpus revision：{snapshot['corpus_revision']}")
    print("Cases：" + ", ".join(item.case_id for item in cases))
    print("简历摘要：" + " ".join(resume["text"].split())[:180])
    print("JD 摘要：" + " ".join(job["text"].split())[:180])


def _record_from_legacy(case: BenchmarkCase, legacy) -> BenchmarkRecord:
    usage_detail = []
    if legacy.variant == "full" and legacy.run_id:
        run_ids = [UUID(item) for item in legacy.run_id.split(",")]
        with SessionLocal() as session:
            for run_id in run_ids:
                run = session.get(AgentRun, run_id)
                usage_detail.append(
                    {
                        "run_id": str(run_id),
                        "usage": run.usage_json if run is not None else {},
                    }
                )
    return BenchmarkRecord(
        case_id=case.case_id,
        metric_group=case.metric_group,
        variant=legacy.variant,
        run_id=legacy.run_id,
        completed=legacy.completed,
        total_tokens=legacy.total_tokens,
        e2e_latency_ms=legacy.e2e_latency_ms,
        outputs=legacy.outputs,
        usage_detail=usage_detail,
    )


def _failed_record(case: BenchmarkCase, variant: str, exc: Exception) -> BenchmarkRecord:
    return BenchmarkRecord(
        case_id=case.case_id,
        metric_group=case.metric_group,
        variant=variant,
        completed=False,
        error=f"{type(exc).__name__}: {exc}",
    )


def _write_jsonl(path: Path, records: list[BenchmarkRecord]) -> None:
    path.write_text(
        "".join(item.model_dump_json() + "\n" for item in records),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="运行 12-case Career Copilot Benchmark v2")
    parser.add_argument("--analysis-id", type=UUID)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--case-id", action="append")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()

    cases = _load_cases(args.cases, set(args.case_id or []))
    analysis, snapshot = _analysis_snapshot(args.analysis_id)
    _print_preflight(snapshot, cases)
    if not args.execute:
        print("\n当前只做预检，不调用 Kimi。")
        print(
            "确认无误后，复制上面的 Analysis ID，并使用 "
            "--analysis-id <ID> --execute 正式运行。"
        )
        return
    if args.analysis_id is None:
        parser.error("正式执行必须显式提供 --analysis-id，不能自动使用最近一次 Analysis。")
    if not settings.moonshot_api_key:
        raise RuntimeError("未配置 MOONSHOT_API_KEY。")

    output_dir = args.output_dir or (
        DEFAULT_RESULTS_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    output_dir.mkdir(parents=True, exist_ok=False)
    config = {
        "benchmark_version": "career-copilot-benchmark-v2",
        "started_at": datetime.now(UTC).isoformat(),
        "model": settings.moonshot_model,
        "analysis_snapshot": snapshot,
        "cases": [item.model_dump(mode="json") for item in cases],
    }
    (output_dir / "run-config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    raw_path = output_dir / "records.raw.jsonl"
    records: list[BenchmarkRecord] = []
    for case in cases:
        _assert_snapshot_unchanged(snapshot)
        runtime_case = {
            **case.model_dump(mode="json"),
            "resume": snapshot["resume"]["text"],
            "jd": snapshot["job"]["text"],
        }
        print(f"\n[{case.case_id}] Direct LLM Baseline")
        try:
            records.append(_record_from_legacy(case, run_case(runtime_case)))
        except Exception as exc:
            records.append(_failed_record(case, "baseline", exc))
            print(f"  failed: {exc}")
        _write_jsonl(raw_path, records)

        _assert_snapshot_unchanged(snapshot)
        print(f"[{case.case_id}] Career Copilot Full")
        try:
            records.append(
                _record_from_legacy(case, run_full_case(runtime_case, analysis))
            )
        except Exception as exc:
            records.append(_failed_record(case, "full", exc))
            print(f"  failed: {exc}")
        _write_jsonl(raw_path, records)

    packet, mapping = build_annotation_packet(cases=cases, records=records)
    write_packet(
        output_dir,
        packet=packet,
        mapping=mapping,
        rubric_source=DEFAULT_RUBRIC,
    )
    failures = [item for item in records if not item.completed]
    print(f"\n原始记录：{raw_path}")
    print(f"匿名标注包：{output_dir / 'annotation-packet.md'}")
    print(f"完成 {len(records) - len(failures)}/{len(records)} 条记录。")
    if failures:
        print("存在失败记录；标注前请先检查 records.raw.jsonl。")
    else:
        print("运行阶段结束。没有终端标注步骤；现在可以交给统一离线标注。")


if __name__ == "__main__":
    main()
