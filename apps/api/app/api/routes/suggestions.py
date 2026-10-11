from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.schemas.suggestions import SuggestionDetailResponse, SuggestionFeedbackCreate, SuggestionFeedbackResponse, SuggestionGenerateCreate, SuggestionResponse, SuggestionSourceResponse
from app.providers.moonshot import ProviderError
from app.services.suggestions import InvalidSuggestionOperationError, SuggestionNotFoundError, create_suggestion, get_suggestion, list_suggestions, record_feedback, suggestion_evidence, suggestion_facts, suggestion_feedback, suggestion_history, suggestion_stale_reasons

router = APIRouter()


def _response(session: Session, suggestion) -> SuggestionResponse:
    return SuggestionResponse.model_validate(suggestion).model_copy(
        update={"stale_reasons": suggestion_stale_reasons(session, suggestion)}
    )


def _detail(session: Session, suggestion_id: UUID) -> SuggestionDetailResponse:
    suggestion = get_suggestion(session, suggestion_id)
    return SuggestionDetailResponse(
        **_response(session, suggestion).model_dump(),
        facts=[SuggestionSourceResponse(id=fact.id, role=link.role, text=fact.statement) for link, fact in suggestion_facts(session, suggestion.id)],
        evidence=[SuggestionSourceResponse(id=item.id, role=link.role, text=item.text) for link, item in suggestion_evidence(session, suggestion.id)],
        feedback=[SuggestionFeedbackResponse.model_validate(item) for item in suggestion_feedback(session, suggestion.id)],
    )


@router.get("/analyses/{analysis_id}/suggestions", response_model=list[SuggestionResponse])
def list_for_analysis(analysis_id: UUID, session: Annotated[Session, Depends(get_session)]):
    return [_response(session, item) for item in list_suggestions(session, analysis_id)]


@router.post("/matches/{match_id}/suggestions", response_model=SuggestionDetailResponse, status_code=201)
def generate(match_id: UUID, payload: SuggestionGenerateCreate, session: Annotated[Session, Depends(get_session)]):
    try:
        suggestion = create_suggestion(session, match_id=match_id, suggestion_type=payload.suggestion_type)
        return _detail(session, suggestion.id)
    except SuggestionNotFoundError as exc:
        raise HTTPException(404, "未找到该 Match。") from exc
    except InvalidSuggestionOperationError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/suggestions/{suggestion_id}", response_model=SuggestionDetailResponse)
def detail(suggestion_id: UUID, session: Annotated[Session, Depends(get_session)]):
    try:
        return _detail(session, suggestion_id)
    except SuggestionNotFoundError as exc:
        raise HTTPException(404, "未找到该建议。") from exc


@router.get("/suggestions/{suggestion_id}/history", response_model=list[SuggestionResponse])
def history(suggestion_id: UUID, session: Annotated[Session, Depends(get_session)]):
    try:
        return [_response(session, item) for item in suggestion_history(session, suggestion_id)]
    except SuggestionNotFoundError as exc:
        raise HTTPException(404, "未找到该建议。") from exc
    except InvalidSuggestionOperationError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/suggestions/{suggestion_id}/feedback", response_model=SuggestionFeedbackResponse)
def feedback(suggestion_id: UUID, payload: SuggestionFeedbackCreate, session: Annotated[Session, Depends(get_session)], idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=160)] = None):
    try:
        item = record_feedback(session, suggestion_id=suggestion_id, idempotency_key=idempotency_key, **payload.model_dump())
    except SuggestionNotFoundError as exc:
        raise HTTPException(404, "未找到该建议。") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return SuggestionFeedbackResponse.model_validate(item)
