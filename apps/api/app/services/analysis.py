import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import AgentRunner
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.graph import AnalysisWorkflow
from app.models import AnalysisTask, ResumeDocument
from app.providers.factory import create_provider
from app.schemas.documents import ParsedDocument
from app.services.recorder import DatabaseRunRecorder
from app.services.serialization import to_jsonable

_running_tasks: set[asyncio.Task] = set()


def create_analysis_task(*, session: Session, resume_id: UUID, jd_text: str) -> AnalysisTask:
    normalized_jd = jd_text.strip()
    task = AnalysisTask(
        resume_id=resume_id,
        jd_text=normalized_jd,
        jd_hash=hashlib.sha256(normalized_jd.encode("utf-8")).hexdigest(),
        status="pending",
        state_json={},
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    task.runs = []
    return task


async def run_analysis(task_id: UUID, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    try:
        with SessionLocal() as session:
            task = session.get(AnalysisTask, task_id)
            if task is None or task.status in {"completed", "degraded"}:
                return
            resume = session.get(ResumeDocument, task.resume_id)
            if resume is None or resume.status != "ready" or not resume.parsed_document:
                raise RuntimeError("Selected resume is not ready for analysis")
            parsed = ParsedDocument.model_validate(resume.parsed_document)
            jd_text = task.jd_text
            task.status = "running"
            task.current_node = "starting"
            task.started_at = task.started_at or datetime.now(UTC)
            task.heartbeat_at = datetime.now(UTC)
            task.error_message = None
            session.commit()

        provider = create_provider(settings)
        recorder = DatabaseRunRecorder(task_id=task_id, settings=settings)
        workflow = AnalysisWorkflow(
            runner=AgentRunner(provider), settings=settings, recorder=recorder
        )
        result = await workflow.run(
            {
                "task_id": str(task_id),
                "parsed_resume": parsed,
                "jd_text": jd_text,
                "review_retry_count": 0,
                "status": "running",
                "events": [],
                "errors": [],
            }
        )

        with SessionLocal() as session:
            task = session.get(AnalysisTask, task_id)
            if task is None:
                return
            task.status = result["status"]
            task.current_node = result.get("current_node")
            task.review_retry_count = result.get("review_retry_count", 0)
            task.state_json = to_jsonable(result)
            report = result.get("alignment_report")
            review = result.get("review_result")
            task.report_json = to_jsonable(report) if report is not None else None
            task.review_json = to_jsonable(review) if review is not None else None
            if result.get("errors"):
                task.error_message = "; ".join(result["errors"])
            task.completed_at = datetime.now(UTC)
            task.heartbeat_at = datetime.now(UTC)
            session.commit()
    except Exception as exc:
        with SessionLocal() as session:
            task = session.get(AnalysisTask, task_id)
            if task is not None:
                task.status = "failed"
                task.error_message = str(exc)[:4000]
                task.completed_at = datetime.now(UTC)
                task.heartbeat_at = datetime.now(UTC)
                session.commit()


def schedule_analysis(task_id: UUID, settings: Settings | None = None) -> None:
    task = asyncio.create_task(run_analysis(task_id, settings))
    _running_tasks.add(task)
    task.add_done_callback(_running_tasks.discard)


def recover_incomplete_tasks(settings: Settings | None = None) -> list[UUID]:
    settings = settings or get_settings()
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.task_stale_after_seconds)
    with SessionLocal() as session:
        tasks = list(
            session.scalars(
                select(AnalysisTask).where(
                    (AnalysisTask.status == "pending")
                    | (
                        AnalysisTask.status.in_(["running", "review_pending", "revising"])
                        & (
                            (AnalysisTask.heartbeat_at.is_(None))
                            | (AnalysisTask.heartbeat_at < cutoff)
                        )
                    )
                )
            )
        )
        ids = [task.id for task in tasks]
        for task in tasks:
            task.status = "pending"
            task.current_node = "recovery_pending"
        session.commit()
    return ids
