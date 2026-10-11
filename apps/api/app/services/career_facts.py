from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    DEFAULT_PROFILE_ID,
    CareerFact,
    CareerFactEvidence,
    CareerFactReviewStatus,
    CareerFactSourceType,
    CareerFactSupportStatus,
    CareerFactType,
    ExtractionConfidence,
    Evidence,
    FactEvidenceSupportType,
    FactReview,
    FactReviewAction,
    Material,
    MaterialVersion,
)
from app.schemas.career_facts import BatchFactRevision, FactEvidenceInput


class CareerFactNotFoundError(Exception):
    pass


class CareerFactRevisionConflictError(Exception):
    pass


class InvalidFactOperationError(Exception):
    pass


def _snapshot(fact: CareerFact) -> dict:
    return {
        "fact_type": fact.fact_type.value,
        "statement": fact.statement,
        "attributes_json": fact.attributes_json,
        "review_status": fact.review_status.value,
        "support_status": fact.support_status.value,
        "source_type": fact.source_type.value,
        "enabled": fact.enabled,
        "revision": fact.revision,
    }


def _evidence_by_id(session: Session, links: list[FactEvidenceInput]) -> dict[UUID, Evidence]:
    ids = [item.evidence_id for item in links]
    found = {
        evidence.id: evidence
        for evidence in session.scalars(
            select(Evidence).where(Evidence.profile_id == DEFAULT_PROFILE_ID, Evidence.id.in_(ids))
        )
    }
    missing = set(ids) - set(found)
    if missing:
        raise ValueError("存在未找到或不属于当前职业档案的证据片段。")
    return found


def _support_status(links: list[FactEvidenceInput]) -> CareerFactSupportStatus:
    if any(item.support_type in {FactEvidenceSupportType.DIRECT, FactEvidenceSupportType.PARTIAL} for item in links):
        return CareerFactSupportStatus.VALID
    return CareerFactSupportStatus.NEEDS_REVIEW


def _create_fact(
    session: Session,
    *,
    fact_type: CareerFactType,
    statement: str,
    attributes_json: dict,
    links: list[FactEvidenceInput],
    source_type: CareerFactSourceType,
    review_status: CareerFactReviewStatus,
    extraction_run_id: UUID | None = None,
    extraction_confidence: ExtractionConfidence | None = None,
) -> CareerFact:
    _evidence_by_id(session, links)
    fact = CareerFact(
        id=uuid4(),
        profile_id=DEFAULT_PROFILE_ID,
        fact_type=fact_type,
        statement=statement.strip(),
        attributes_json=attributes_json,
        review_status=review_status,
        support_status=_support_status(links) if links else CareerFactSupportStatus.VALID,
        source_type=source_type,
        extraction_run_id=extraction_run_id,
        extraction_confidence=extraction_confidence,
        enabled=True,
        revision=1,
    )
    session.add(fact)
    session.flush()
    session.add_all(
        CareerFactEvidence(
            career_fact_id=fact.id,
            evidence_id=link.evidence_id,
            support_type=link.support_type,
        )
        for link in links
    )
    session.flush()
    return fact


def create_manual_fact(
    session: Session, *, fact_type: CareerFactType, statement: str, attributes_json: dict,
    links: list[FactEvidenceInput],
) -> CareerFact:
    return _create_fact(
        session,
        fact_type=fact_type,
        statement=statement,
        attributes_json=attributes_json,
        links=links,
        source_type=CareerFactSourceType.USER_MANUAL,
        review_status=CareerFactReviewStatus.CONFIRMED,
    )


def create_clarification_fact(
    session: Session, *, fact_type: CareerFactType, statement: str, attributes_json: dict,
    links: list[FactEvidenceInput],
) -> CareerFact:
    """Create a user-confirmed fact supplied during an Agent clarification."""
    return _create_fact(
        session,
        fact_type=fact_type,
        statement=statement,
        attributes_json=attributes_json,
        links=links,
        source_type=CareerFactSourceType.CLARIFICATION,
        review_status=CareerFactReviewStatus.CONFIRMED,
    )


def create_candidate_fact(
    session: Session, *, fact_type: CareerFactType, statement: str, attributes_json: dict,
    links: list[FactEvidenceInput],
    extraction_run_id: UUID | None = None,
    extraction_confidence: ExtractionConfidence | None = None,
) -> CareerFact:
    return _create_fact(
        session,
        fact_type=fact_type,
        statement=statement,
        attributes_json=attributes_json,
        links=links,
        source_type=CareerFactSourceType.MATERIAL_EXTRACTION,
        review_status=CareerFactReviewStatus.CANDIDATE,
        extraction_run_id=extraction_run_id,
        extraction_confidence=extraction_confidence,
    )


def list_career_facts(
    session: Session, *, review_status: CareerFactReviewStatus | None = None
) -> list[CareerFact]:
    query = select(CareerFact).where(CareerFact.profile_id == DEFAULT_PROFILE_ID)
    if review_status is not None:
        query = query.where(CareerFact.review_status == review_status)
    return list(session.scalars(query.order_by(CareerFact.updated_at.desc(), CareerFact.id.desc())))


def get_career_fact(session: Session, fact_id: UUID) -> CareerFact | None:
    return session.scalar(
        select(CareerFact).where(CareerFact.id == fact_id, CareerFact.profile_id == DEFAULT_PROFILE_ID)
    )


def list_fact_evidence(session: Session, fact_id: UUID) -> list[tuple[CareerFactEvidence, Evidence]]:
    return list(
        session.execute(
            select(CareerFactEvidence, Evidence)
            .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
            .where(CareerFactEvidence.career_fact_id == fact_id, Evidence.profile_id == DEFAULT_PROFILE_ID)
            .order_by(CareerFactEvidence.created_at, Evidence.id)
        ).tuples()
    )


def fact_source_materials(session: Session, fact_ids: list[UUID]) -> dict[UUID, list[dict]]:
    if not fact_ids:
        return {}
    rows = session.execute(
        select(
            CareerFactEvidence.career_fact_id,
            Material.id,
            MaterialVersion.id,
            Material.display_name,
            MaterialVersion.version_no,
        )
        .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
        .join(MaterialVersion, MaterialVersion.id == Evidence.material_version_id)
        .join(Material, Material.id == MaterialVersion.material_id)
        .where(
            CareerFactEvidence.career_fact_id.in_(fact_ids),
            Material.profile_id == DEFAULT_PROFILE_ID,
        )
        .order_by(Material.display_name, MaterialVersion.version_no)
    ).all()
    result: dict[UUID, list[dict]] = {fact_id: [] for fact_id in fact_ids}
    seen: set[tuple[UUID, UUID]] = set()
    for fact_id, material_id, version_id, display_name, version_no in rows:
        key = (fact_id, material_id)
        if key in seen:
            continue
        seen.add(key)
        result[fact_id].append(
            {
                "material_id": material_id,
                "material_version_id": version_id,
                "display_name": display_name,
                "version_no": version_no,
            }
        )
    return result


def review_fact(
    session: Session, *, fact_id: UUID, action: FactReviewAction, expected_revision: int,
    statement: str | None, attributes_json: dict | None,
) -> tuple[CareerFact, FactReview]:
    fact = get_career_fact(session, fact_id)
    if fact is None:
        raise CareerFactNotFoundError
    if fact.revision != expected_revision:
        raise CareerFactRevisionConflictError

    before = _snapshot(fact)
    if action == FactReviewAction.CONFIRM:
        fact.review_status = CareerFactReviewStatus.CONFIRMED
    elif action == FactReviewAction.EDIT_CONFIRM:
        fact.statement = statement.strip() if statement is not None else fact.statement
        if attributes_json is not None:
            fact.attributes_json = attributes_json
        fact.review_status = CareerFactReviewStatus.EDITED_CONFIRMED
    elif action == FactReviewAction.REJECT:
        fact.review_status = CareerFactReviewStatus.REJECTED
        fact.enabled = False
    else:  # Defensive branch for future enum expansion.
        raise InvalidFactOperationError

    fact.revision += 1
    session.flush()
    review = FactReview(
        id=uuid4(), profile_id=DEFAULT_PROFILE_ID, career_fact_id=fact.id,
        action=action, before_json=before, after_json=_snapshot(fact),
    )
    session.add(review)
    session.flush()
    return fact, review


def confirm_candidate_facts_batch(
    session: Session, *, items: list[BatchFactRevision]
) -> list[CareerFact]:
    """Confirm a reviewed batch atomically; any stale or ineligible fact aborts the batch."""
    expected = {item.fact_id: item.revision for item in items}
    facts = list(session.scalars(select(CareerFact).where(
        CareerFact.profile_id == DEFAULT_PROFILE_ID,
        CareerFact.id.in_(expected),
    )))
    found = {fact.id: fact for fact in facts}
    if set(expected) != set(found):
        raise CareerFactNotFoundError
    for fact_id, revision in expected.items():
        fact = found[fact_id]
        if fact.revision != revision:
            raise CareerFactRevisionConflictError
        if fact.review_status != CareerFactReviewStatus.CANDIDATE or not fact.enabled:
            raise InvalidFactOperationError("批量确认只适用于仍启用的候选职业事实。")
    confirmed = []
    for item in items:
        fact, _ = review_fact(
            session, fact_id=item.fact_id, action=FactReviewAction.CONFIRM,
            expected_revision=item.revision, statement=None, attributes_json=None,
        )
        confirmed.append(fact)
    return confirmed


def set_fact_enabled(
    session: Session, *, fact_id: UUID, enabled: bool, expected_revision: int
) -> CareerFact:
    fact = get_career_fact(session, fact_id)
    if fact is None:
        raise CareerFactNotFoundError
    if fact.revision != expected_revision:
        raise CareerFactRevisionConflictError
    if enabled and fact.review_status == CareerFactReviewStatus.REJECTED:
        raise InvalidFactOperationError("已否决事实不能重新启用；请重新创建或重新确认该事实。")
    fact.enabled = enabled
    fact.revision += 1
    session.flush()
    return fact
