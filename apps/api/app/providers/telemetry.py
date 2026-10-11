from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class ProviderCallMetric:
    provider: str
    model: str
    operation: str
    status: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    attempt: int = 1
    error_code: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


_collector: ContextVar[list[ProviderCallMetric] | None] = ContextVar(
    "provider_call_metric_collector",
    default=None,
)


@contextmanager
def capture_provider_calls() -> Iterator[list[ProviderCallMetric]]:
    """Capture provider metrics for the current synchronous execution context."""

    calls: list[ProviderCallMetric] = []
    token = _collector.set(calls)
    try:
        yield calls
    finally:
        _collector.reset(token)


def record_provider_call(metric: ProviderCallMetric) -> None:
    collector = _collector.get()
    if collector is not None:
        collector.append(metric)

