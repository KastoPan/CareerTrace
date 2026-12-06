from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.documents import DocumentParseError
from app.models import ResumeDocument
from app.schemas.api import ResumeDetail, ResumeSummary
from app.services.resumes import delete_resume_file, ingest_resume

router = APIRouter(prefix="/resumes", tags=["resumes"])


@router.post("", response_model=ResumeDetail, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile = File(...),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ResumeDocument:
    try:
        record, _duplicate = await ingest_resume(upload=file, session=session, settings=settings)
        return record
    except DocumentParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[ResumeSummary])
def list_resumes(session: Session = Depends(get_db)) -> list[ResumeDocument]:
    return list(session.scalars(select(ResumeDocument).order_by(ResumeDocument.created_at.desc())))


@router.get("/{resume_id}", response_model=ResumeDetail)
def get_resume(resume_id: UUID, session: Session = Depends(get_db)) -> ResumeDocument:
    record = session.get(ResumeDocument, resume_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Resume not found")
    return record


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: UUID,
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    record = session.get(ResumeDocument, resume_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Resume not found")
    delete_resume_file(record, settings)
    session.delete(record)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
