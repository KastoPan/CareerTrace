import asyncio
import time
from typing import Literal

from app.agents import AgentRunner
from app.core.config import Settings
from app.evaluation.models import EvaluationResult, EvaluationSample
from app.graph import AnalysisWorkflow
from app.providers.base import GenerationTelemetry
from app.providers.factory import create_provider

Variant = Literal["single", "three_agent", "four_agent"]


class MemoryRecorder:
    def __init__(self) -> None:
        self.telemetry: list[GenerationTelemetry] = []

    async def start(self, node_name: str) -> str:
        return node_name

    async def succeed(self, run_id: str, telemetry: GenerationTelemetry) -> None:
        self.telemetry.append(telemetry)

    async def fail(self, run_id: str, error: Exception) -> None:
        return None

    async def checkpoint(self, node_name: str, values: dict) -> None:
        return None


async def run_sample(
    *, sample: EvaluationSample, variant: Variant, settings: Settings
) -> EvaluationResult:
    provider = create_provider(settings)
    runner = AgentRunner(provider)
    started = time.perf_counter()
    telemetry: list[GenerationTelemetry] = []

    try:
        if variant == "single":
            generated = await runner.direct_baseline(
                document=sample.parsed_resume, jd_text=sample.jd_text
            )
            telemetry.append(generated.telemetry)
            report = generated.value
            retries = 0
        elif variant == "three_agent":
            resume_generated, jd_generated = await asyncio.gather(
                runner.analyze_resume(sample.parsed_resume),
                runner.analyze_jd(sample.jd_text),
            )
            aligned = await runner.align(
                resume_profile=resume_generated.value,
                jd_profile=jd_generated.value,
            )
            telemetry.extend(
                [
                    resume_generated.telemetry,
                    jd_generated.telemetry,
                    aligned.telemetry,
                ]
            )
            report = aligned.value
            retries = 0
        else:
            recorder = MemoryRecorder()
            workflow = AnalysisWorkflow(runner=runner, settings=settings, recorder=recorder)
            state = await workflow.run(
                {
                    "task_id": sample.sample_id,
                    "parsed_resume": sample.parsed_resume,
                    "jd_text": sample.jd_text,
                    "review_retry_count": 0,
                    "status": "running",
                    "events": [],
                    "errors": [],
                }
            )
            telemetry.extend(recorder.telemetry)
            report = state.get("alignment_report")
            retries = state.get("review_retry_count", 0)

        return EvaluationResult(
            sample_id=sample.sample_id,
            variant=variant,
            status="completed",
            report=report,
            review_retry_count=retries,
            total_input_tokens=sum(item.input_tokens for item in telemetry),
            total_output_tokens=sum(item.output_tokens for item in telemetry),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as exc:
        return EvaluationResult(
            sample_id=sample.sample_id,
            variant=variant,
            status="failed",
            error=str(exc),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
