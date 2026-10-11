from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentStep, Conversation, ConversationTurn
from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    AgentStepType,
    ExecutionStatus,
    TurnDeliveryStatus,
    TurnRole,
)
from app.copilot.hashing import payload_hash
from app.copilot.providers.base import CopilotModelProvider, ModelRequest
from app.copilot.providers.mock import MockCopilotProvider
from app.copilot.services.events import append_event
from app.copilot.services.runs import get_run, transition_run
from app.db.models import DEFAULT_PROFILE_ID


class MockCopilotRunner:
    """Deterministic C0 runner used before the real planner/executor is connected."""

    def __init__(self, provider: CopilotModelProvider | None = None) -> None:
        self.provider = provider or MockCopilotProvider()

    def run_once(
        self,
        session: Session,
        run_id: UUID,
        *,
        profile_id: UUID = DEFAULT_PROFILE_ID,
    ):
        run = transition_run(
            session,
            run_id,
            AgentRunState.ROUTING,
            event_type="run.started",
            changes={"current_step_key": "route"},
            profile_id=profile_id,
        )
        trigger_turn = session.scalar(
            select(ConversationTurn).where(
                ConversationTurn.id == run.trigger_turn_id,
                ConversationTurn.profile_id == profile_id,
            )
        )
        text = " ".join(
            block.get("text", "")
            for block in (trigger_turn.content_json if trigger_turn else [])
            if block.get("type") == "text"
        )
        route_step = self._start_step(
            session,
            run_id=run.id,
            profile_id=profile_id,
            step_key="route",
            step_type=AgentStepType.ROUTE,
            input_hash=payload_hash(trigger_turn.content_json if trigger_turn else []),
            summary={"purpose": "识别用户意图与任务边界"},
        )
        intent = self._route_intent(text)
        run.intent = intent
        self._complete_step(
            session,
            route_step,
            output={"intent": intent.value},
            conversation_id=run.conversation_id,
        )
        run = transition_run(
            session,
            run.id,
            AgentRunState.RESPONDING,
            changes={
                "current_step_key": "respond",
                "plan_json": {
                    "version": "mock-plan-v1",
                    "steps": ["route", "respond"],
                },
            },
            profile_id=profile_id,
        )
        response = self.provider.complete(
            ModelRequest(
                task={"intent": intent.value},
                conversation=trigger_turn.content_json if trigger_turn else [],
            )
        )
        respond_step = self._start_step(
            session,
            run_id=run.id,
            profile_id=profile_id,
            step_key="respond",
            step_type=AgentStepType.RESPOND,
            input_hash=payload_hash({"intent": intent.value}),
            summary={"purpose": "生成结构化助手消息"},
        )
        self._append_assistant_turn(
            session,
            run_id=run.id,
            conversation_id=run.conversation_id,
            content=response.content,
            profile_id=profile_id,
        )
        self._complete_step(
            session,
            respond_step,
            output={"content_blocks": len(response.content)},
            conversation_id=run.conversation_id,
        )
        run.usage_json = response.usage
        return transition_run(
            session,
            run.id,
            AgentRunState.COMPLETED,
            event_type="run.completed",
            changes={"current_step_key": None},
            profile_id=profile_id,
        )

    @staticmethod
    def _route_intent(text: str) -> AgentIntent:
        lowered = text.lower()
        if any(word in lowered for word in ("jd", "岗位", "职位")):
            return AgentIntent.JD_COLLABORATION
        if any(word in lowered for word in ("简历", "项目", "bullet", "修改")):
            return AgentIntent.TARGETED_RESUME_ADVICE
        if any(word in lowered for word in ("证据", "经历", "做过")):
            return AgentIntent.EVIDENCE_QA
        return AgentIntent.CLARIFICATION

    @staticmethod
    def _start_step(
        session: Session,
        *,
        run_id: UUID,
        profile_id: UUID,
        step_key: str,
        step_type: AgentStepType,
        input_hash: str,
        summary: dict,
    ) -> AgentStep:
        step = AgentStep(
            id=uuid4(),
            profile_id=profile_id,
            agent_run_id=run_id,
            step_key=step_key,
            step_type=step_type,
            attempt_no=1,
            status=ExecutionStatus.RUNNING,
            input_hash=input_hash,
            input_revision_snapshot_json={},
            plan_summary_json=summary,
            output_summary_json={},
            started_at=datetime.now(UTC),
        )
        session.add(step)
        session.flush()
        run = get_run(session, run_id, profile_id=profile_id)
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=run.conversation_id,
            agent_run_id=run_id,
            event_type="step.started",
            payload={"step_id": str(step.id), "step_key": step_key, "step_type": step_type.value},
        )
        return step

    @staticmethod
    def _complete_step(
        session: Session,
        step: AgentStep,
        *,
        output: dict,
        conversation_id: UUID,
    ) -> None:
        step.status = ExecutionStatus.SUCCEEDED
        step.output_summary_json = output
        step.completed_at = datetime.now(UTC)
        append_event(
            session,
            profile_id=step.profile_id,
            conversation_id=conversation_id,
            agent_run_id=step.agent_run_id,
            event_type="step.completed",
            payload={"step_id": str(step.id), "step_key": step.step_key},
        )

    @staticmethod
    def _append_assistant_turn(
        session: Session,
        *,
        run_id: UUID,
        conversation_id: UUID,
        content: list[dict],
        profile_id: UUID,
    ) -> ConversationTurn:
        session.execute(
            select(Conversation.id)
            .where(
                Conversation.id == conversation_id,
                Conversation.profile_id == profile_id,
            )
            .with_for_update()
        ).scalar_one()
        sequence_no = session.execute(
            select(func.coalesce(func.max(ConversationTurn.sequence_no), 0)).where(
                ConversationTurn.conversation_id == conversation_id
            )
        ).scalar_one() + 1
        turn = ConversationTurn(
            id=uuid4(),
            profile_id=profile_id,
            conversation_id=conversation_id,
            sequence_no=sequence_no,
            role=TurnRole.ASSISTANT,
            content_json=content,
            delivery_status=TurnDeliveryStatus.COMPLETED,
            agent_run_id=run_id,
            source_summary_json={"provider": "mock", "source_count": 0},
            created_at=datetime.now(UTC),
        )
        session.add(turn)
        session.flush()
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=conversation_id,
            agent_run_id=run_id,
            event_type="turn.completed",
            payload={"turn_id": str(turn.id), "sequence_no": sequence_no},
        )
        return turn
