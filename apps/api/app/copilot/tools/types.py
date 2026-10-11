from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SerializeAsAny
from sqlalchemy.orm import Session

from app.copilot.domain import AgentIntent, AgentRunState, ToolPermissionLevel


InputModel = TypeVar("InputModel", bound=BaseModel)
OutputModel = TypeVar("OutputModel", bound=BaseModel)


class ToolUsage(BaseModel):
    items: int = Field(default=0, ge=0)
    characters: int = Field(default=0, ge=0)
    model_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    provider_latency_ms: int = Field(default=0, ge=0)
    provider_calls: list[dict[str, Any]] = Field(default_factory=list)


class ToolError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    retryable: bool = False
    suggested_action: str | None = None


class ToolResult(BaseModel, Generic[OutputModel]):
    status: str
    tool_version: str
    data: SerializeAsAny[OutputModel] | None = None
    source_refs: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: ToolUsage = Field(default_factory=ToolUsage)
    truncated: bool = False
    error: ToolError | None = None

    @classmethod
    def success(
        cls,
        *,
        version: str,
        data: OutputModel,
        source_refs: list[dict[str, Any]] | None = None,
        warnings: list[str] | None = None,
        usage: ToolUsage | None = None,
        truncated: bool = False,
    ) -> "ToolResult[OutputModel]":
        return cls(
            status="ok",
            tool_version=version,
            data=data,
            source_refs=source_refs or [],
            warnings=warnings or [],
            usage=usage or ToolUsage(),
            truncated=truncated,
        )

    @classmethod
    def failure(cls, *, version: str, error: ToolError) -> "ToolResult[OutputModel]":
        return cls(status="error", tool_version=version, error=error)


@dataclass(frozen=True, slots=True)
class ToolExecutionContext:
    session: Session
    profile_id: UUID
    agent_run_id: UUID
    tool_call_id: UUID
    confirmation_grant_id: UUID | None = None


ToolHandler = Callable[[ToolExecutionContext, BaseModel], ToolResult[Any]]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    version: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    permission_level: ToolPermissionLevel
    allowed_intents: frozenset[AgentIntent]
    allowed_run_states: frozenset[AgentRunState]
    side_effect: bool = False
    idempotency_required: bool = False
    confirmation_required: bool = False
    timeout_ms: int = 10_000
    max_retries: int = 0
    result_size_limit: int = 20_000
    redaction_policy: str = "default"
    handler: ToolHandler | None = None

    @property
    def qualified_name(self) -> str:
        return f"{self.name}@{self.version}"

    def input_json_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    def output_json_schema(self) -> dict[str, Any]:
        return self.output_model.model_json_schema()
