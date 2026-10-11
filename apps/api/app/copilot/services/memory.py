from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.db_models import ConfirmationGrant, MemoryProposal
from app.copilot.domain import MemoryProposalStatus, MemoryProposalType
from app.copilot.hashing import payload_hash
from app.copilot.services.events import append_event
from app.db.models import DEFAULT_PROFILE_ID


class MemoryProposalError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _nonce_hash(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _expire_if_needed(session: Session, proposal: MemoryProposal, *, now: datetime) -> bool:
    if (
        proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION
        or proposal.expires_at is None
        or proposal.expires_at > now
    ):
        return False
    proposal.status = MemoryProposalStatus.EXPIRED
    proposal.decided_at = now
    for grant in session.scalars(
        select(ConfirmationGrant).where(
            ConfirmationGrant.proposal_id == proposal.id,
            ConfirmationGrant.consumed_at.is_(None),
            ConfirmationGrant.revoked_at.is_(None),
        )
    ):
        grant.revoked_at = now
    append_event(
        session,
        profile_id=proposal.profile_id,
        conversation_id=proposal.conversation_id,
        agent_run_id=proposal.agent_run_id,
        event_type="memory.proposal_expired",
        payload={"proposal_id": str(proposal.id), "revision": proposal.revision},
    )
    return True


def proposal_payload_hash(proposal: MemoryProposal) -> str:
    return payload_hash({
        "proposal_id": str(proposal.id),
        "proposal_type": proposal.proposal_type.value,
        "revision": proposal.revision,
        "payload": proposal.payload_json,
    })


def confirmation_arguments(proposal: MemoryProposal) -> dict:
    return {
        "proposal_id": str(proposal.id),
        "expected_revision": proposal.revision,
        "expected_payload_hash": proposal_payload_hash(proposal),
    }


def _validate_payload(proposal_type: MemoryProposalType, payload: dict) -> dict:
    normalized = dict(payload or {})
    if proposal_type == MemoryProposalType.CAREER_FACT:
        statement = str(normalized.get("statement", "")).strip()
        if not statement or len(statement) > 10_000:
            raise MemoryProposalError("职业事实 statement 必须为 1～10000 个字符。")
        normalized["statement"] = statement
        attributes = normalized.get("attributes", {})
        if not isinstance(attributes, dict):
            raise MemoryProposalError("职业事实 attributes 必须是对象。")
        normalized["attributes"] = attributes
    elif proposal_type == MemoryProposalType.PREFERENCE_RULE:
        rule_text = str(normalized.get("rule_text", "")).strip()
        if not rule_text or len(rule_text) > 4_000:
            raise MemoryProposalError("偏好规则 rule_text 必须为 1～4000 个字符。")
        normalized["rule_text"] = rule_text
        scope = normalized.get("scope", {})
        if not isinstance(scope, dict):
            raise MemoryProposalError("偏好规则 scope 必须是对象。")
        normalized["scope"] = scope
    return normalized


def get_memory_proposal(session: Session, proposal_id: UUID, *, profile_id: UUID = DEFAULT_PROFILE_ID, for_update: bool = False) -> MemoryProposal:
    statement = select(MemoryProposal).where(MemoryProposal.id == proposal_id, MemoryProposal.profile_id == profile_id)
    if for_update:
        statement = statement.with_for_update()
    proposal = session.scalar(statement)
    if proposal is None:
        raise MemoryProposalError("未找到该记忆提案。")
    if _expire_if_needed(session, proposal, now=_now()):
        session.flush()
    return proposal


def list_memory_proposals(session: Session, conversation_id: UUID, *, profile_id: UUID = DEFAULT_PROFILE_ID) -> list[MemoryProposal]:
    proposals = list(session.scalars(select(MemoryProposal).where(
        MemoryProposal.profile_id == profile_id,
        MemoryProposal.conversation_id == conversation_id,
    ).order_by(MemoryProposal.created_at.desc())))
    now = _now()
    for proposal in proposals:
        _expire_if_needed(session, proposal, now=now)
    return proposals


def create_memory_proposal(session: Session, *, conversation_id: UUID, agent_run_id: UUID, proposal_type: MemoryProposalType, payload: dict, rationale: str, source_turn_ids: list[UUID], evidence_ids: list[UUID], profile_id: UUID = DEFAULT_PROFILE_ID) -> MemoryProposal:
    payload = _validate_payload(proposal_type, payload)
    proposal = MemoryProposal(
        id=uuid4(), profile_id=profile_id, conversation_id=conversation_id,
        agent_run_id=agent_run_id, proposal_type=proposal_type, payload_json=payload,
        rationale=rationale, source_turn_ids_json=[str(item) for item in source_turn_ids],
        evidence_ids_json=[str(item) for item in evidence_ids],
        status=MemoryProposalStatus.PENDING_CONFIRMATION, revision=1,
        expires_at=_now() + timedelta(hours=24),
    )
    session.add(proposal)
    session.flush()
    append_event(session, profile_id=profile_id, conversation_id=conversation_id, agent_run_id=agent_run_id, event_type="memory.proposal_created", payload={"proposal_id": str(proposal.id), "proposal_type": proposal_type.value, "revision": 1})
    return proposal


def edit_memory_proposal(session: Session, proposal_id: UUID, *, expected_revision: int, payload: dict, rationale: str | None = None, profile_id: UUID = DEFAULT_PROFILE_ID) -> MemoryProposal:
    proposal = get_memory_proposal(session, proposal_id, profile_id=profile_id, for_update=True)
    if proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION:
        raise MemoryProposalError("只有待确认提案可以编辑。")
    if proposal.revision != expected_revision:
        raise MemoryProposalError("提案已更新，请刷新后重试。")
    payload = _validate_payload(proposal.proposal_type, payload)
    now = _now()
    grants = session.scalars(select(ConfirmationGrant).where(ConfirmationGrant.proposal_id == proposal.id, ConfirmationGrant.consumed_at.is_(None), ConfirmationGrant.revoked_at.is_(None)))
    for grant in grants:
        grant.revoked_at = now
    proposal.payload_json = payload
    if rationale is not None:
        proposal.rationale = rationale
    proposal.revision += 1
    proposal.expires_at = now + timedelta(hours=24)
    proposal.confirmation_grant_id = None
    append_event(session, profile_id=profile_id, conversation_id=proposal.conversation_id, agent_run_id=proposal.agent_run_id, event_type="memory.proposal_edited", payload={"proposal_id": str(proposal.id), "revision": proposal.revision})
    return proposal


def issue_confirmation_grant(session: Session, proposal_id: UUID, *, expected_revision: int, issued_for_turn_id: UUID, profile_id: UUID = DEFAULT_PROFILE_ID) -> tuple[ConfirmationGrant, str]:
    proposal = get_memory_proposal(session, proposal_id, profile_id=profile_id, for_update=True)
    if proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION:
        raise MemoryProposalError("该提案已不能确认。")
    if proposal.revision != expected_revision:
        raise MemoryProposalError("提案版本已变化，需要重新确认。")
    now = _now()
    for old in session.scalars(select(ConfirmationGrant).where(ConfirmationGrant.proposal_id == proposal.id, ConfirmationGrant.consumed_at.is_(None), ConfirmationGrant.revoked_at.is_(None))):
        old.revoked_at = now
    token = token_urlsafe(32)
    grant = ConfirmationGrant(
        id=uuid4(), profile_id=profile_id, proposal_id=proposal.id,
        allowed_action="confirm_fact_proposal" if proposal.proposal_type == MemoryProposalType.CAREER_FACT else "confirm_preference_proposal",
        payload_hash=payload_hash(confirmation_arguments(proposal)), issued_for_turn_id=issued_for_turn_id,
        expires_at=min(proposal.expires_at or now + timedelta(minutes=10), now + timedelta(minutes=10)),
        nonce_hash=_nonce_hash(token),
    )
    session.add(grant)
    session.flush()
    proposal.confirmation_grant_id = grant.id
    append_event(session, profile_id=profile_id, conversation_id=proposal.conversation_id, agent_run_id=proposal.agent_run_id, event_type="confirmation.grant_issued", payload={"proposal_id": str(proposal.id), "grant_id": str(grant.id), "expires_at": grant.expires_at.isoformat()})
    return grant, token


def validate_confirmation_token(session: Session, proposal_id: UUID, *, expected_revision: int, token: str, profile_id: UUID = DEFAULT_PROFILE_ID) -> tuple[MemoryProposal, ConfirmationGrant]:
    proposal = get_memory_proposal(session, proposal_id, profile_id=profile_id, for_update=True)
    grant = session.scalar(select(ConfirmationGrant).where(
        ConfirmationGrant.proposal_id == proposal.id,
        ConfirmationGrant.nonce_hash == _nonce_hash(token),
    ).with_for_update())
    if grant is None or grant.profile_id != profile_id:
        raise MemoryProposalError("确认令牌无效。")
    if proposal.revision != expected_revision or grant.payload_hash != payload_hash(confirmation_arguments(proposal)):
        raise MemoryProposalError("提案内容已变化，请重新获取确认令牌。")
    if proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION or grant.consumed_at or grant.revoked_at or grant.expires_at <= _now():
        raise MemoryProposalError("确认令牌已失效或已使用。")
    return proposal, grant


def ignore_memory_proposal(session: Session, proposal_id: UUID, *, expected_revision: int, profile_id: UUID = DEFAULT_PROFILE_ID) -> MemoryProposal:
    proposal = get_memory_proposal(session, proposal_id, profile_id=profile_id, for_update=True)
    if proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION or proposal.revision != expected_revision:
        raise MemoryProposalError("提案已变化或不能忽略。")
    now = _now()
    proposal.status = MemoryProposalStatus.IGNORED
    proposal.decided_at = now
    for grant in session.scalars(select(ConfirmationGrant).where(ConfirmationGrant.proposal_id == proposal.id, ConfirmationGrant.consumed_at.is_(None), ConfirmationGrant.revoked_at.is_(None))):
        grant.revoked_at = now
    append_event(session, profile_id=profile_id, conversation_id=proposal.conversation_id, agent_run_id=proposal.agent_run_id, event_type="memory.proposal_ignored", payload={"proposal_id": str(proposal.id)})
    return proposal


def cancel_memory_proposal(session: Session, proposal_id: UUID, *, expected_revision: int, profile_id: UUID = DEFAULT_PROFILE_ID) -> MemoryProposal:
    proposal = get_memory_proposal(session, proposal_id, profile_id=profile_id, for_update=True)
    if proposal.status != MemoryProposalStatus.PENDING_CONFIRMATION or proposal.revision != expected_revision:
        raise MemoryProposalError("提案已变化或不能取消。")
    now = _now()
    proposal.status = MemoryProposalStatus.CANCELLED
    proposal.decided_at = now
    for grant in session.scalars(select(ConfirmationGrant).where(ConfirmationGrant.proposal_id == proposal.id, ConfirmationGrant.consumed_at.is_(None), ConfirmationGrant.revoked_at.is_(None))):
        grant.revoked_at = now
    append_event(session, profile_id=profile_id, conversation_id=proposal.conversation_id, agent_run_id=proposal.agent_run_id, event_type="memory.proposal_cancelled", payload={"proposal_id": str(proposal.id)})
    return proposal
