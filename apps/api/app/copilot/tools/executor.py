from datetime import UTC, datetime
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.copilot.db_models import AgentStep, ConfirmationGrant, ToolCall
from app.copilot.domain import ExecutionStatus
from app.copilot.hashing import canonical_json, payload_hash
from app.copilot.services.events import append_event
from app.copilot.services.runs import add_tool_usage, get_run
from app.copilot.tools.registry import ToolRegistry, ToolUnavailableError, registry
from app.copilot.tools.types import ToolError, ToolExecutionContext, ToolResult, ToolUsage
from app.db.models import DEFAULT_PROFILE_ID
from app.providers.moonshot import ProviderError
from app.providers.telemetry import capture_provider_calls


class ToolExecutor:
    def __init__(self, tool_registry: ToolRegistry | None = None) -> None:
        self.registry = tool_registry or registry

    def execute(
        self,
        session: Session,
        *,
        run_id: UUID,
        step_id: UUID,
        tool_name: str,
        tool_version: str,
        arguments: dict[str, Any],
        idempotency_key: str | None = None,
        confirmation_grant_id: UUID | None = None,
        profile_id: UUID = DEFAULT_PROFILE_ID,
    ) -> ToolResult[Any]:
        run = get_run(session, run_id, profile_id=profile_id)
        step = session.scalar(
            select(AgentStep).where(
                AgentStep.id == step_id,
                AgentStep.agent_run_id == run.id,
                AgentStep.profile_id == profile_id,
            )
        )
        if step is None:
            return self._error(
                tool_version,
                "INVALID_STEP",
                "工具调用步骤不属于当前 AgentRun。",
            )
        if run.intent is None:
            return self._error(tool_version, "INTENT_REQUIRED", "AgentRun 尚未完成意图路由。")
        try:
            spec = self.registry.resolve(
                tool_name,
                tool_version,
                intent=run.intent,
                run_state=run.state,
            )
        except ToolUnavailableError as exc:
            return self._error(tool_version, "TOOL_NOT_ALLOWED", str(exc))
        if spec.handler is None:
            return self._error(tool_version, "TOOL_NOT_IMPLEMENTED", "工具尚未绑定执行函数。")
        if spec.idempotency_required and not idempotency_key:
            return self._error(tool_version, "IDEMPOTENCY_REQUIRED", "该工具必须提供幂等键。")

        input_hash = payload_hash(arguments)
        if spec.confirmation_required:
            grant_error = self._validate_grant(
                session,
                grant_id=confirmation_grant_id,
                profile_id=profile_id,
                tool_name=tool_name,
                tool_version=tool_version,
                input_hash=input_hash,
            )
            if grant_error is not None:
                return grant_error
        replay = self._find_replay(session, profile_id, idempotency_key)
        if replay is not None:
            if (
                replay.tool_name != tool_name
                or replay.tool_version != tool_version
                or replay.input_hash != input_hash
            ):
                return self._error(
                    tool_version,
                    "IDEMPOTENCY_CONFLICT",
                    "该幂等键已用于不同的工具参数。",
                )
            if replay.status not in (ExecutionStatus.SUCCEEDED, ExecutionStatus.FAILED):
                return self._error(
                    tool_version,
                    "TOOL_CALL_IN_PROGRESS",
                    "相同的工具调用仍在执行中。",
                    retryable=True,
                )
            replay_result = ToolResult[Any].model_validate(replay.output_json_redacted)
            if replay_result.status == "ok" and replay_result.data is not None:
                replay_result.data = spec.output_model.model_validate(replay_result.data)
            return replay_result
        try:
            validated_input = spec.input_model.model_validate(arguments)
        except ValidationError:
            return self._error(tool_version, "INVALID_INPUT", "工具参数不符合声明的 Schema。")

        call = ToolCall(
            id=uuid4(),
            profile_id=profile_id,
            agent_run_id=run.id,
            agent_step_id=step.id,
            tool_name=spec.name,
            tool_version=spec.version,
            permission_level=spec.permission_level,
            input_json_redacted=self._redact(validated_input.model_dump(mode="json")),
            input_hash=input_hash,
            output_json_redacted={},
            status=ExecutionStatus.RUNNING,
            side_effect_committed=False,
            idempotency_key=idempotency_key,
            confirmation_grant_id=confirmation_grant_id,
        )
        session.add(call)
        session.flush()
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=run.conversation_id,
            agent_run_id=run.id,
            event_type="tool.started",
            payload={"tool_call_id": str(call.id), "tool_name": spec.name},
        )
        started_at = monotonic()
        context = ToolExecutionContext(
            session=session,
            profile_id=profile_id,
            agent_run_id=run.id,
            tool_call_id=call.id,
            confirmation_grant_id=confirmation_grant_id,
        )
        try:
            with capture_provider_calls() as provider_calls:
                with session.begin_nested():
                    result = spec.handler(context, validated_input)
                    if not isinstance(result, ToolResult):
                        raise TypeError("Tool handler must return ToolResult")
        except ProviderError as exc:
            result = self._error(
                tool_version,
                exc.code,
                exc.message,
                retryable=exc.retryable,
            )
        except Exception:
            result = self._error(
                tool_version,
                "TOOL_EXECUTION_FAILED",
                "工具执行失败，内部错误已记录。",
                retryable=spec.max_retries > 0,
            )
        captured = [metric.as_dict() for metric in provider_calls]
        if captured:
            prior = result.usage
            result.usage = ToolUsage(
                items=prior.items,
                characters=prior.characters,
                model_calls=prior.model_calls + len(captured),
                input_tokens=prior.input_tokens
                + sum(item["input_tokens"] for item in captured),
                output_tokens=prior.output_tokens
                + sum(item["output_tokens"] for item in captured),
                total_tokens=prior.total_tokens
                + sum(item["total_tokens"] for item in captured),
                provider_latency_ms=prior.provider_latency_ms
                + sum(item["latency_ms"] for item in captured),
                provider_calls=[*prior.provider_calls, *captured],
            )
        serialized = self._redact(result.model_dump(mode="json"))
        if len(canonical_json(serialized)) > spec.result_size_limit:
            result = self._error(
                tool_version,
                "RESULT_SIZE_EXCEEDED",
                "工具结果超过上下文大小限制。",
            )
            serialized = result.model_dump(mode="json")
        call.output_json_redacted = serialized
        call.output_hash = payload_hash(serialized)
        call.status = (
            ExecutionStatus.SUCCEEDED if result.status == "ok" else ExecutionStatus.FAILED
        )
        call.side_effect_committed = spec.side_effect and result.status == "ok"
        call.latency_ms = int((monotonic() - started_at) * 1000)
        call.error_code = result.error.code if result.error else None
        call.completed_at = datetime.now(UTC)
        add_tool_usage(
            run,
            result.usage.model_dump(mode="json"),
            tool_latency_ms=call.latency_ms,
        )
        if confirmation_grant_id is not None and result.status == "ok":
            grant = session.get(ConfirmationGrant, confirmation_grant_id)
            if grant is not None:
                grant.consumed_at = call.completed_at
        session.flush()
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=run.conversation_id,
            agent_run_id=run.id,
            event_type="tool.completed" if result.status == "ok" else "tool.failed",
            payload={
                "tool_call_id": str(call.id),
                "tool_name": spec.name,
                "status": call.status.value,
                "latency_ms": call.latency_ms,
                "error_code": call.error_code,
            },
        )
        return result

    @staticmethod
    def _find_replay(
        session: Session,
        profile_id: UUID,
        idempotency_key: str | None,
    ) -> ToolCall | None:
        if idempotency_key is None:
            return None
        return session.scalar(
            select(ToolCall).where(
                ToolCall.profile_id == profile_id,
                ToolCall.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    def _validate_grant(
        session: Session,
        *,
        grant_id: UUID | None,
        profile_id: UUID,
        tool_name: str,
        tool_version: str,
        input_hash: str,
    ) -> ToolResult[Any] | None:
        if grant_id is None:
            return ToolExecutor._error(
                tool_version,
                "CONFIRMATION_REQUIRED",
                "该工具必须携带服务端签发的确认凭证。",
            )
        grant = session.scalar(
            select(ConfirmationGrant).where(
                ConfirmationGrant.id == grant_id,
                ConfirmationGrant.profile_id == profile_id,
            ).with_for_update()
        )
        now = datetime.now(UTC)
        if (
            grant is None
            or grant.allowed_action != tool_name
            or grant.payload_hash != input_hash
            or grant.expires_at <= now
            or grant.consumed_at is not None
            or grant.revoked_at is not None
        ):
            return ToolExecutor._error(
                tool_version,
                "CONFIRMATION_INVALID",
                "确认凭证无效、已过期或已被使用。",
            )
        return None

    @staticmethod
    def _redact(value: Any) -> Any:
        sensitive_fragments = (
            "password",
            "secret",
            "api_key",
            "authorization",
            "access_token",
            "refresh_token",
            "confirmation_token",
            "grant_token",
        )
        if isinstance(value, dict):
            return {
                key: (
                    "[REDACTED]"
                    if any(fragment in key.lower() for fragment in sensitive_fragments)
                    else ToolExecutor._redact(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [ToolExecutor._redact(item) for item in value]
        return value

    @staticmethod
    def _error(
        version: str,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> ToolResult[Any]:
        return ToolResult[Any].failure(
            version=version,
            error=ToolError(code=code, message=message, retryable=retryable),
        )
