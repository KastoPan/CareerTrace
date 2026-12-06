from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel

OutputT = TypeVar("OutputT", bound=BaseModel)


@dataclass(slots=True)
class GenerationTelemetry:
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_ms: int
    provider_attempts: int


@dataclass(slots=True)
class StructuredGeneration:
    value: BaseModel
    telemetry: GenerationTelemetry


class ModelProvider(Protocol):
    async def generate_structured(
        self,
        *,
        messages: list[dict[str, str]],
        output_model: type[OutputT],
        temperature: float | None = None,
    ) -> StructuredGeneration: ...
