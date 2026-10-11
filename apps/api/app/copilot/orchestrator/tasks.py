from uuid import UUID, uuid4

from app.copilot.domain import AgentRunState, TERMINAL_RUN_STATES
from app.copilot.orchestrator.c1_runner import C1CopilotRunner
from app.copilot.orchestrator.mock_runner import MockCopilotRunner
from app.copilot.services.runs import acquire_run_lease, get_run, transition_run
from app.db.session import SessionLocal


def execute_mock_run(run_id: UUID) -> None:
    owner = f"mock-runner:{uuid4()}"
    with SessionLocal() as session:
        try:
            if acquire_run_lease(session, run_id, owner=owner) is None:
                session.rollback()
                return
            session.commit()
            MockCopilotRunner().run_once(session, run_id)
            session.commit()
        except Exception:
            session.rollback()
            run = get_run(session, run_id, for_update=True)
            if run.state not in TERMINAL_RUN_STATES:
                transition_run(
                    session,
                    run_id,
                    AgentRunState.FAILED,
                    event_type="run.failed",
                    changes={"error_code": "MOCK_RUNNER_FAILED"},
                )
                session.commit()
            raise


def execute_c1_run(run_id: UUID) -> None:
    owner = f"c1-runner:{uuid4()}"
    with SessionLocal() as session:
        try:
            if acquire_run_lease(session, run_id, owner=owner, ttl_seconds=180) is None:
                session.rollback()
                return
            session.commit()
            C1CopilotRunner().run_once(session, run_id)
            session.commit()
        except Exception as exc:
            session.rollback()
            run = get_run(session, run_id, for_update=True)
            if run.state not in TERMINAL_RUN_STATES:
                resumable_c3 = bool(
                    run.resume_target_step
                    and (
                        (run.goal_json or {}).get("pending_confirmation")
                        or run.resume_target_step in {"collect_fact", "proposal_confirmation"}
                    )
                )
                transition_run(
                    session,
                    run_id,
                    AgentRunState.AWAITING_USER if resumable_c3 else AgentRunState.FAILED,
                    event_type="run.resume_failed" if resumable_c3 else "run.failed",
                    changes={
                        "error_code": getattr(exc, "code", "C1_RUNNER_FAILED"),
                        "current_step_key": "resume_failed" if resumable_c3 else run.current_step_key,
                        "waiting_reason": "resume_failed_retryable" if resumable_c3 else run.waiting_reason,
                    },
                )
                session.commit()
            raise
