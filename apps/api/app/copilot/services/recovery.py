from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentRun
from app.copilot.domain import AgentRunState, TERMINAL_RUN_STATES
from app.db.models import DEFAULT_PROFILE_ID


RECOVERABLE_RUN_STATES = tuple(
    state
    for state in AgentRunState
    if state not in TERMINAL_RUN_STATES and state != AgentRunState.AWAITING_USER
)


def find_recoverable_runs(
    session: Session,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    limit: int = 100,
) -> list[AgentRun]:
    now = datetime.now(UTC)
    return list(
        session.scalars(
            select(AgentRun)
            .where(
                AgentRun.profile_id == profile_id,
                AgentRun.state.in_(RECOVERABLE_RUN_STATES),
                or_(
                    AgentRun.lease_owner.is_(None),
                    AgentRun.lease_expires_at < now,
                ),
            )
            .order_by(AgentRun.created_at)
            .limit(limit)
        )
    )


def find_expired_waiting_runs(
    session: Session,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
    limit: int = 100,
) -> list[AgentRun]:
    """Return waiting runs for policy inspection; C3 will apply per-wait expiration rules."""
    return list(
        session.scalars(
            select(AgentRun)
            .where(
                AgentRun.profile_id == profile_id,
                AgentRun.state == AgentRunState.AWAITING_USER,
            )
            .order_by(AgentRun.updated_at)
            .limit(limit)
        )
    )
