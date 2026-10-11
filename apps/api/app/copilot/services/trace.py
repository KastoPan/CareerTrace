from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.db_models import (
    AgentStep,
    ContextPackage,
    GuardClaim,
    GuardClaimSource,
    GuardReport,
    ToolCall,
)
from app.copilot.services.runs import get_run
from app.db.models import DEFAULT_PROFILE_ID


def list_run_steps(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> list[tuple[AgentStep, list[ToolCall]]]:
    get_run(session, run_id, profile_id=profile_id)
    steps = list(
        session.scalars(
            select(AgentStep)
            .where(AgentStep.agent_run_id == run_id, AgentStep.profile_id == profile_id)
            .order_by(AgentStep.started_at, AgentStep.id)
        )
    )
    calls = list(
        session.scalars(
            select(ToolCall)
            .where(ToolCall.agent_run_id == run_id, ToolCall.profile_id == profile_id)
            .order_by(ToolCall.created_at, ToolCall.id)
        )
    )
    calls_by_step: dict[UUID, list[ToolCall]] = {}
    for call in calls:
        calls_by_step.setdefault(call.agent_step_id, []).append(call)
    return [(step, calls_by_step.get(step.id, [])) for step in steps]


def list_context_packages(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> list[ContextPackage]:
    get_run(session, run_id, profile_id=profile_id)
    return list(
        session.scalars(
            select(ContextPackage)
            .where(
                ContextPackage.agent_run_id == run_id,
                ContextPackage.profile_id == profile_id,
            )
            .order_by(ContextPackage.created_at, ContextPackage.id)
        )
    )


def list_guard_reports(
    session: Session,
    run_id: UUID,
    *,
    profile_id: UUID = DEFAULT_PROFILE_ID,
) -> list[tuple[GuardReport, list[tuple[GuardClaim, list[GuardClaimSource]]]]]:
    get_run(session, run_id, profile_id=profile_id)
    reports = list(
        session.scalars(
            select(GuardReport)
            .where(GuardReport.agent_run_id == run_id, GuardReport.profile_id == profile_id)
            .order_by(GuardReport.created_at, GuardReport.id)
        )
    )
    result = []
    for report in reports:
        claims = list(
            session.scalars(
                select(GuardClaim)
                .where(
                    GuardClaim.guard_report_id == report.id,
                    GuardClaim.profile_id == profile_id,
                )
                .order_by(GuardClaim.start_offset, GuardClaim.id)
            )
        )
        claim_rows = []
        for claim in claims:
            sources = list(
                session.scalars(
                    select(GuardClaimSource).where(
                        GuardClaimSource.guard_claim_id == claim.id
                    )
                )
            )
            claim_rows.append((claim, sources))
        result.append((report, claim_rows))
    return result
