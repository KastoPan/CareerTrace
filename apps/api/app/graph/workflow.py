from collections.abc import Awaitable, Callable
from typing import Protocol

from langgraph.graph import END, START, StateGraph

from app.agents.runners import AgentRunner
from app.core.config import Settings
from app.graph.state import AnalysisState
from app.graph.validation import (
    validate_jd_profile,
    validate_report_references,
    validate_resume_profile_references,
)
from app.providers.base import GenerationTelemetry, StructuredGeneration


class RunRecorder(Protocol):
    async def start(self, node_name: str) -> str: ...

    async def succeed(self, run_id: str, telemetry: GenerationTelemetry) -> None: ...

    async def fail(self, run_id: str, error: Exception) -> None: ...

    async def checkpoint(self, node_name: str, values: dict) -> None: ...


class AnalysisWorkflow:
    def __init__(
        self,
        *,
        runner: AgentRunner,
        settings: Settings,
        recorder: RunRecorder,
    ) -> None:
        self.runner = runner
        self.settings = settings
        self.recorder = recorder
        self.graph = self._build()

    async def _recorded(
        self,
        node_name: str,
        call: Callable[[], Awaitable[StructuredGeneration]],
    ) -> StructuredGeneration:
        run_id = await self.recorder.start(node_name)
        try:
            result = await call()
        except Exception as exc:
            await self.recorder.fail(run_id, exc)
            raise
        await self.recorder.succeed(run_id, result.telemetry)
        return result

    async def resume_node(self, state: AnalysisState) -> dict:
        result = await self._recorded(
            "resume_analyst", lambda: self.runner.analyze_resume(state["parsed_resume"])
        )
        validate_resume_profile_references(profile=result.value, document=state["parsed_resume"])
        values = {
            "resume_profile": result.value,
            "events": [{"node": "resume_analyst", "status": "completed"}],
        }
        await self.recorder.checkpoint("resume_analyst", values)
        return values

    async def jd_node(self, state: AnalysisState) -> dict:
        result = await self._recorded(
            "jd_analyst", lambda: self.runner.analyze_jd(state["jd_text"])
        )
        validate_jd_profile(result.value)
        values = {
            "jd_profile": result.value,
            "events": [{"node": "jd_analyst", "status": "completed"}],
        }
        await self.recorder.checkpoint("jd_analyst", values)
        return values

    async def alignment_node(self, state: AnalysisState) -> dict:
        result = await self._recorded(
            "alignment_advisor",
            lambda: self.runner.align(
                resume_profile=state["resume_profile"],
                jd_profile=state["jd_profile"],
                previous_report=state.get("alignment_report"),
                review=state.get("review_result"),
            ),
        )
        report = result.value
        validate_report_references(
            report=report,
            jd_profile=state["jd_profile"],
            document=state["parsed_resume"],
        )
        values = {
            "alignment_report": report,
            "status": "review_pending",
            "current_node": "alignment_advisor",
            "events": [{"node": "alignment_advisor", "status": "completed"}],
        }
        await self.recorder.checkpoint("alignment_advisor", values)
        return values

    async def reviewer_node(self, state: AnalysisState) -> dict:
        result = await self._recorded(
            "reviewer",
            lambda: self.runner.review(
                document=state["parsed_resume"],
                jd_text=state["jd_text"],
                resume_profile=state["resume_profile"],
                jd_profile=state["jd_profile"],
                report=state["alignment_report"],
            ),
        )
        review = result.value
        retry_count = state.get("review_retry_count", 0)
        status = "review_pending"
        if review.verdict == "revise":
            retry_count += 1
            status = "revising"
        values = {
            "review_result": review,
            "review_retry_count": retry_count,
            "status": status,
            "current_node": "reviewer",
            "events": [{"node": "reviewer", "status": review.verdict}],
        }
        await self.recorder.checkpoint("reviewer", values)
        return values

    def route_review(self, state: AnalysisState) -> str:
        if state["review_result"].verdict == "pass":
            return "finalize"
        if state.get("review_retry_count", 0) <= self.settings.max_review_retries:
            return "revise"
        return "degrade"

    async def finalize_node(self, state: AnalysisState) -> dict:
        report = state["alignment_report"].model_copy(
            update={
                "report_status": "passed",
                "review_summary": "Reviewer completed the rubric with PASS.",
            }
        )
        values = {
            "alignment_report": report,
            "status": "completed",
            "current_node": "finalize",
            "events": [{"node": "finalize", "status": "completed"}],
        }
        await self.recorder.checkpoint("finalize", values)
        return values

    async def degrade_node(self, state: AnalysisState) -> dict:
        review = state["review_result"]
        has_blocker = any(issue.severity == "blocker" for issue in review.issues)
        if has_blocker:
            values = {
                "status": "failed",
                "current_node": "safe_degradation",
                "errors": ["Reviewer still found blocking issues after the retry limit"],
                "events": [{"node": "safe_degradation", "status": "failed"}],
            }
        else:
            summary = "Review retry limit reached. Remaining issues: " + "; ".join(
                issue.reason for issue in review.issues
            )
            report = state["alignment_report"].model_copy(
                update={"report_status": "degraded", "review_summary": summary}
            )
            values = {
                "alignment_report": report,
                "status": "degraded",
                "current_node": "safe_degradation",
                "events": [{"node": "safe_degradation", "status": "degraded"}],
            }
        await self.recorder.checkpoint("safe_degradation", values)
        return values

    def _build(self):
        builder = StateGraph(AnalysisState)
        builder.add_node("resume", self.resume_node)
        builder.add_node("jd", self.jd_node)
        builder.add_node("alignment", self.alignment_node)
        builder.add_node("reviewer", self.reviewer_node)
        builder.add_node("finalize", self.finalize_node)
        builder.add_node("degrade", self.degrade_node)

        builder.add_edge(START, "resume")
        builder.add_edge(START, "jd")
        builder.add_edge(["resume", "jd"], "alignment")
        builder.add_edge("alignment", "reviewer")
        builder.add_conditional_edges(
            "reviewer",
            self.route_review,
            {"finalize": "finalize", "revise": "alignment", "degrade": "degrade"},
        )
        builder.add_edge("finalize", END)
        builder.add_edge("degrade", END)
        return builder.compile()

    async def run(self, initial_state: AnalysisState) -> AnalysisState:
        return await self.graph.ainvoke(initial_state)
