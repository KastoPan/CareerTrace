from collections.abc import Iterable

from app.copilot.domain import AgentIntent, AgentRunState
from app.copilot.tools.types import ToolSpec


class ToolRegistrationError(ValueError):
    pass


class ToolUnavailableError(LookupError):
    pass


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[tuple[str, str], ToolSpec] = {}

    def register(self, spec: ToolSpec) -> ToolSpec:
        key = (spec.name, spec.version)
        if key in self._tools:
            raise ToolRegistrationError(f"Tool already registered: {spec.qualified_name}")
        if spec.confirmation_required and not spec.side_effect:
            raise ToolRegistrationError("A confirmation-gated tool must declare a side effect")
        if spec.confirmation_required and not spec.idempotency_required:
            raise ToolRegistrationError("A confirmation-gated tool must require idempotency")
        self._tools[key] = spec
        return spec

    def resolve(
        self,
        name: str,
        version: str,
        *,
        intent: AgentIntent,
        run_state: AgentRunState,
    ) -> ToolSpec:
        spec = self._tools.get((name, version))
        if spec is None:
            raise ToolUnavailableError(f"Unknown tool: {name}@{version}")
        if intent not in spec.allowed_intents:
            raise ToolUnavailableError(f"Tool {spec.qualified_name} is not allowed for {intent.value}")
        if run_state not in spec.allowed_run_states:
            raise ToolUnavailableError(
                f"Tool {spec.qualified_name} is not allowed while run is {run_state.value}"
            )
        return spec

    def available_for(
        self, *, intent: AgentIntent, run_state: AgentRunState
    ) -> tuple[ToolSpec, ...]:
        return tuple(
            spec
            for spec in self._tools.values()
            if intent in spec.allowed_intents and run_state in spec.allowed_run_states
        )

    def all(self) -> Iterable[ToolSpec]:
        return tuple(self._tools.values())


registry = ToolRegistry()
