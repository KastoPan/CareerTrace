from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select

from app.core.config import Settings
from app.core.database import SessionLocal
from app.models import AgentRun, AnalysisTask
from app.providers.base import GenerationTelemetry
from app.services.serialization import to_jsonable


class DatabaseRunRecorder:
    def __init__(self, *, task_id: UUID, settings: Settings) -> None:
        self.task_id = task_id
        self.settings = settings

    async def start(self, node_name: str) -> str:
        with SessionLocal() as session:
            attempt = session.scalar(
                select(func.count(AgentRun.id)).where(
                    AgentRun.task_id == self.task_id,
                    AgentRun.node_name == node_name,
                )
            )
            run = AgentRun(
                task_id=self.task_id,
                node_name=node_name,
                attempt=(attempt or 0) + 1,
                status="running",
                model_name=self.settings.llm_model,
            )
            task = session.get(AnalysisTask, self.task_id)
            if task is not None:
                task.current_node = node_name
                task.heartbeat_at = datetime.now(UTC)
            session.add(run)
            session.commit()
            return str(run.id)

    async def succeed(self, run_id: str, telemetry: GenerationTelemetry) -> None:
        with SessionLocal() as session:
            run = session.get(AgentRun, UUID(run_id))
            if run is None:
                return
            run.status = "completed"
            run.model_name = telemetry.model
            run.input_tokens = telemetry.input_tokens
            run.output_tokens = telemetry.output_tokens
            run.latency_ms = telemetry.latency_ms
            run.completed_at = datetime.now(UTC)
            session.commit()

    async def fail(self, run_id: str, error: Exception) -> None:
        with SessionLocal() as session:
            run = session.get(AgentRun, UUID(run_id))
            if run is None:
                return
            run.status = "failed"
            run.error_message = str(error)[:4000]
            run.completed_at = datetime.now(UTC)
            session.commit()

    async def checkpoint(self, node_name: str, values: dict) -> None:
        with SessionLocal() as session:
            task = session.get(AnalysisTask, self.task_id)
            if task is None:
                return
            state = dict(task.state_json or {})
            state.update(to_jsonable(values))
            task.state_json = state
            task.current_node = node_name
            task.heartbeat_at = datetime.now(UTC)
            if "status" in values:
                task.status = values["status"]
            if "review_retry_count" in values:
                task.review_retry_count = values["review_retry_count"]
            session.commit()
