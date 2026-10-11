from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.db.models import CareerFactReviewStatus
from app.schemas.career_facts import (
    BatchConfirmCreate,
    CandidateFactCreate,
    CareerFactDetailResponse,
    CareerFactEvidenceResponse,
    CareerFactResponse,
    FactEnabledUpdate,
    FactExtractionResponse,
    FactExtractionRunResponse,
    FactReviewCreate,
    FactReviewResponse,
    ManualFactCreate,
)
from app.schemas.materials import EvidenceResponse
from app.services.career_facts import (
    CareerFactNotFoundError,
    CareerFactRevisionConflictError,
    InvalidFactOperationError,
    confirm_candidate_facts_batch,
    create_candidate_fact,
    create_manual_fact,
    fact_source_materials,
    get_career_fact,
    list_career_facts,
    list_fact_evidence,
    review_fact,
    set_fact_enabled,
)
from app.services.fact_extraction import MaterialVersionNotFoundError, extract_for_material_version

router = APIRouter()


def _responses(session: Session, facts: list) -> list[CareerFactResponse]:
    materials_by_fact = fact_source_materials(session, [fact.id for fact in facts])
    return [
        CareerFactResponse.model_validate(fact).model_copy(
            update={"source_materials": materials_by_fact.get(fact.id, [])}
        )
        for fact in facts
    ]


def _response(session: Session, fact) -> CareerFactResponse:
    return _responses(session, [fact])[0]


def _detail(session: Session, fact_id: UUID) -> CareerFactDetailResponse:
    fact = get_career_fact(session, fact_id)
    if fact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该职业事实。")
    return CareerFactDetailResponse(
        **_response(session, fact).model_dump(),
        evidence=[
            CareerFactEvidenceResponse(
                support_type=link.support_type,
                evidence=EvidenceResponse.model_validate(evidence),
            )
            for link, evidence in list_fact_evidence(session, fact.id)
        ],
    )


@router.post("/career-facts/manual", response_model=CareerFactDetailResponse, status_code=status.HTTP_201_CREATED)
def create_manual_career_fact(
    payload: ManualFactCreate, session: Annotated[Session, Depends(get_session)]
) -> CareerFactDetailResponse:
    try:
        fact = create_manual_fact(
            session, fact_type=payload.fact_type, statement=payload.statement,
            attributes_json=payload.attributes_json, links=payload.evidence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _detail(session, fact.id)


@router.post("/career-facts/candidates", response_model=CareerFactDetailResponse, status_code=status.HTTP_201_CREATED)
def create_candidate_career_fact(
    payload: CandidateFactCreate, session: Annotated[Session, Depends(get_session)]
) -> CareerFactDetailResponse:
    """Testing ingress for M2; the LLM extractor will later call the same service internally."""
    try:
        fact = create_candidate_fact(
            session, fact_type=payload.fact_type, statement=payload.statement,
            attributes_json=payload.attributes_json, links=payload.evidence,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _detail(session, fact.id)


@router.get("/career-facts", response_model=list[CareerFactResponse])
def get_career_facts(
    session: Annotated[Session, Depends(get_session)],
    review_status: CareerFactReviewStatus | None = None,
) -> list[CareerFactResponse]:
    return _responses(session, list_career_facts(session, review_status=review_status))


@router.get("/career-facts/{fact_id}", response_model=CareerFactDetailResponse)
def get_career_fact_detail(
    fact_id: UUID, session: Annotated[Session, Depends(get_session)]
) -> CareerFactDetailResponse:
    return _detail(session, fact_id)


@router.post("/career-facts/{fact_id}/reviews", response_model=FactReviewResponse)
def create_fact_review(
    fact_id: UUID, payload: FactReviewCreate, session: Annotated[Session, Depends(get_session)]
) -> FactReviewResponse:
    try:
        _, review = review_fact(
            session, fact_id=fact_id, action=payload.action, expected_revision=payload.revision,
            statement=payload.statement, attributes_json=payload.attributes_json,
        )
    except CareerFactNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该职业事实。") from exc
    except CareerFactRevisionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="事实已被更新，请刷新后重试。") from exc
    except InvalidFactOperationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return FactReviewResponse.model_validate(review)


@router.post("/career-facts/batch-confirmations", response_model=list[CareerFactResponse])
def confirm_career_facts_batch(
    payload: BatchConfirmCreate, session: Annotated[Session, Depends(get_session)]
) -> list[CareerFactResponse]:
    try:
        facts = confirm_candidate_facts_batch(session, items=payload.items)
    except CareerFactNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="存在未找到的职业事实，请刷新后重试。") from exc
    except CareerFactRevisionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="部分事实已被更新，本次批量确认未执行，请刷新后重试。") from exc
    except InvalidFactOperationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _responses(session, facts)


@router.patch("/career-facts/{fact_id}", response_model=CareerFactResponse)
def update_fact_enabled(
    fact_id: UUID, payload: FactEnabledUpdate, session: Annotated[Session, Depends(get_session)]
) -> CareerFactResponse:
    try:
        fact = set_fact_enabled(
            session, fact_id=fact_id, enabled=payload.enabled, expected_revision=payload.revision
        )
    except CareerFactNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该职业事实。") from exc
    except CareerFactRevisionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="事实已被更新，请刷新后重试。") from exc
    except InvalidFactOperationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _response(session, fact)


@router.post("/material-versions/{material_version_id}/fact-extractions", response_model=FactExtractionResponse)
def extract_candidate_facts_from_material(
    material_version_id: UUID, session: Annotated[Session, Depends(get_session)]
) -> FactExtractionResponse:
    try:
        run, candidates = extract_for_material_version(session, material_version_id)
    except MaterialVersionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该材料版本。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return FactExtractionResponse(
        run=FactExtractionRunResponse.model_validate(run),
        candidates=_responses(session, candidates),
    )
