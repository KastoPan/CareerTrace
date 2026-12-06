from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models import AnalysisTask, ResumeDocument
from app.schemas.agents import AlignmentReport, ReviewResult
from app.schemas.api import AnalysisCreate, AnalysisRead, ReportRead
from app.services.analysis import create_analysis_task, run_analysis

router = APIRouter(prefix="/analyses", tags=["analyses"])


@router.post("", response_model=AnalysisRead, status_code=status.HTTP_202_ACCEPTED)
def create_analysis(
    payload: AnalysisCreate,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AnalysisTask:
    resume = session.get(ResumeDocument, payload.resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail="Resume not found")
    if resume.status != "ready":
        raise HTTPException(status_code=409, detail="Resume is not ready for analysis")
    if len(payload.jd_text) > settings.jd_max_chars:
        raise HTTPException(status_code=422, detail="JD exceeds configured length limit")
    task = create_analysis_task(
        session=session, resume_id=payload.resume_id, jd_text=payload.jd_text
    )
    background_tasks.add_task(run_analysis, task.id, settings)
    return task


@router.get("", response_model=list[AnalysisRead])
def list_analyses(session: Session = Depends(get_db)) -> list[AnalysisTask]:
    statement = (
        select(AnalysisTask)
        .options(selectinload(AnalysisTask.runs))
        .order_by(AnalysisTask.created_at.desc())
    )
    return list(session.scalars(statement))


@router.get("/{task_id}", response_model=AnalysisRead)
def get_analysis(task_id: UUID, session: Session = Depends(get_db)) -> AnalysisTask:
    task = session.scalar(
        select(AnalysisTask)
        .where(AnalysisTask.id == task_id)
        .options(selectinload(AnalysisTask.runs))
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return task


@router.get("/{task_id}/report", response_model=ReportRead)
def get_report(task_id: UUID, session: Session = Depends(get_db)) -> ReportRead:
    task = session.get(AnalysisTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return ReportRead(
        task_id=task.id,
        status=task.status,
        report=(AlignmentReport.model_validate(task.report_json) if task.report_json else None),
        review=ReviewResult.model_validate(task.review_json) if task.review_json else None,
        error_message=task.error_message,
    )
