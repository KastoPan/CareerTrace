from uuid import uuid4

import pytest

from app.core.config import Settings
from app.graph.workflow import AnalysisWorkflow
from app.providers.base import GenerationTelemetry, StructuredGeneration
from app.schemas.agents import (
    AlignmentReport,
    CapabilityAlignment,
    JDProfile,
    Requirement,
    ResumeCapability,
    ResumeProfile,
    ReviewIssue,
    ReviewResult,
    SourceReference,
)
from app.schemas.documents import DocumentBlock, ParsedDocument

TELEMETRY = GenerationTelemetry("fake", 1, 1, 2, 1, 1)


class Recorder:
    def __init__(self):
        self.events = []

    async def start(self, node_name):
        self.events.append((node_name, "start"))
        return f"{node_name}-1"

    async def succeed(self, run_id, telemetry):
        self.events.append((run_id, "completed"))

    async def fail(self, run_id, error):
        self.events.append((run_id, "failed"))

    async def checkpoint(self, node_name, values):
        self.events.append((node_name, "checkpoint"))


class Runner:
    def __init__(self, reviews):
        self.reviews = iter(reviews)

    async def analyze_resume(self, document):
        source = SourceReference(source_block_ids=["b1"], evidence_text="FastAPI")
        value = ResumeProfile(
            summary="Backend developer",
            capabilities=[
                ResumeCapability(
                    capability_id="cap-1",
                    capability="FastAPI",
                    category="backend",
                    explicitness="explicit",
                    section="skills",
                    sources=[source],
                )
            ],
        )
        return StructuredGeneration(value, TELEMETRY)

    async def analyze_jd(self, jd_text):
        value = JDProfile(
            role_summary="Backend role",
            requirements=[
                Requirement(
                    requirement_id="req-1",
                    statement="Use FastAPI",
                    requirement_type="must_have",
                    priority="high",
                    capability_dimension="backend",
                    explicitness="explicit",
                    jd_evidence_text="Use FastAPI",
                )
            ],
        )
        return StructuredGeneration(value, TELEMETRY)

    async def align(self, **kwargs):
        source = SourceReference(source_block_ids=["b1"], evidence_text="FastAPI")
        value = AlignmentReport(
            executive_summary="Strong match",
            requirement_alignments=[
                CapabilityAlignment(
                    requirement_id="req-1",
                    requirement_statement="Use FastAPI",
                    status="explicitly_covered",
                    matched_capability_ids=["cap-1"],
                    sources=[source],
                    reason="Explicit evidence.",
                    suggestion_type="keep",
                    suggestion="Keep it visible.",
                )
            ],
        )
        return StructuredGeneration(value, TELEMETRY)

    async def review(self, **kwargs):
        return StructuredGeneration(next(self.reviews), TELEMETRY)


def initial_state():
    document = ParsedDocument(
        document_id=uuid4(),
        file_name="resume.docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content_hash="a" * 64,
        blocks=[DocumentBlock(block_id="b1", order=0, block_type="paragraph", text="FastAPI")],
        parser_name="test",
        parser_version="1",
    )
    return {
        "task_id": str(uuid4()),
        "parsed_resume": document,
        "jd_text": "We need a backend developer using FastAPI.",
        "review_retry_count": 0,
        "status": "running",
        "events": [],
        "errors": [],
    }


@pytest.mark.asyncio
async def test_workflow_passes_and_finishes() -> None:
    workflow = AnalysisWorkflow(
        runner=Runner([ReviewResult(verdict="pass")]),
        settings=Settings(_env_file=None),
        recorder=Recorder(),
    )
    result = await workflow.run(initial_state())
    assert result["status"] == "completed"
    assert result["alignment_report"].report_status == "passed"


@pytest.mark.asyncio
async def test_workflow_revises_then_passes() -> None:
    issue = ReviewIssue(
        issue_id="i1",
        issue_type="non_actionable_advice",
        severity="major",
        target="req-1",
        reason="Advice is vague.",
        revision_instruction="Make the advice actionable.",
    )
    workflow = AnalysisWorkflow(
        runner=Runner(
            [
                ReviewResult(
                    verdict="revise",
                    issues=[issue],
                    revision_instructions=["Make the advice actionable."],
                ),
                ReviewResult(verdict="pass"),
            ]
        ),
        settings=Settings(_env_file=None),
        recorder=Recorder(),
    )
    result = await workflow.run(initial_state())
    assert result["status"] == "completed"
    assert result["review_retry_count"] == 1
