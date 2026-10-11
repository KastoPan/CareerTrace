from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.db.models import JobDescription, JobDescriptionVersion, Material, MaterialVersion, Requirement
from app.providers.moonshot import ProviderError
from app.schemas.analyses import AnalysisCreate, AnalysisResponse, MatchResponse, MatchSourceResponse
from app.services.analyses import AnalysisNotFoundError, analysis_matches, create_analysis, get_analysis, list_analyses

router = APIRouter()


def _response(session: Session, analysis_id: UUID) -> AnalysisResponse:
    analysis = get_analysis(session, analysis_id)
    jd_version = session.get(JobDescriptionVersion, analysis.jd_version_id)
    job = session.get(JobDescription, jd_version.job_description_id) if jd_version else None
    material_version = session.get(MaterialVersion, analysis.target_material_version_id)
    material = session.get(Material, material_version.material_id) if material_version else None
    matches = []
    for match, facts, evidence in analysis_matches(session, analysis.id):
        requirement = session.get(Requirement, match.requirement_id)
        target_evidence_id = next(
            (
                item.id
                for _, item in evidence
                if item.material_version_id == analysis.target_material_version_id
            ),
            None,
        )
        matches.append(MatchResponse(
            id=match.id, analysis_id=match.analysis_id, requirement_id=match.requirement_id,
            requirement_statement=requirement.statement if requirement else "岗位要求",
            target_evidence_id=target_evidence_id,
            conclusion=match.conclusion,
            sufficiency=match.sufficiency, reason=match.reason,
            expression_boundary_json=match.expression_boundary_json,
            clarification_question=match.clarification_question,
            facts=[MatchSourceResponse(id=fact.id, role=link.role, text=fact.statement) for link, fact in facts],
            evidence=[MatchSourceResponse(id=item.id, role=link.role, text=item.text) for link, item in evidence],
        ))
    return AnalysisResponse(
        id=analysis.id,
        jd_version_id=analysis.jd_version_id,
        target_material_version_id=analysis.target_material_version_id,
        job_display_name=job.display_name if job else None,
        company=job.company if job else None,
        target_material_name=material.display_name if material else None,
        corpus_revision=analysis.corpus_revision,
        policy_version=analysis.policy_version,
        status=analysis.status,
        created_at=analysis.created_at,
        completed_at=analysis.completed_at,
        matches=matches,
    )


@router.post("/analyses", response_model=AnalysisResponse, status_code=status.HTTP_201_CREATED)
def create(payload: AnalysisCreate, session: Annotated[Session, Depends(get_session)]):
    try:
        analysis = create_analysis(session, **payload.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    return _response(session, analysis.id)


@router.get("/analyses/{analysis_id}", response_model=AnalysisResponse)
def detail(analysis_id: UUID, session: Annotated[Session, Depends(get_session)]):
    try:
        return _response(session, analysis_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(404, "未找到该分析记录。") from exc


@router.get("/analyses", response_model=list[AnalysisResponse])
def list_all(
    session: Annotated[Session, Depends(get_session)],
    jd_version_id: UUID | None = None,
):
    return [_response(session, item.id) for item in list_analyses(session, jd_version_id=jd_version_id)]
