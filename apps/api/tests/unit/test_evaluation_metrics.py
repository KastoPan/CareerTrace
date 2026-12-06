from uuid import uuid4

from app.evaluation.metrics import summarize
from app.evaluation.models import EvaluationResult, EvaluationSample
from app.schemas.agents import AlignmentReport, CapabilityAlignment, SourceReference
from app.schemas.documents import DocumentBlock, ParsedDocument


def test_evaluation_summary_counts_status_accuracy() -> None:
    document = ParsedDocument(
        document_id=uuid4(),
        file_name="resume.docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content_hash="a" * 64,
        blocks=[
            DocumentBlock(
                block_id="b1",
                order=0,
                block_type="paragraph",
                text="Used FastAPI to build an internal API.",
            )
        ],
        parser_name="test",
        parser_version="1",
    )
    sample = EvaluationSample(
        sample_id="s1",
        parsed_resume=document,
        jd_text="A sufficiently long job description.",
        expected_statuses={"req-1": "not_observed"},
        high_priority_requirement_ids=["req-1"],
    )
    report = AlignmentReport(
        executive_summary="Summary",
        requirement_alignments=[
            CapabilityAlignment(
                requirement_id="req-1",
                requirement_statement="Use Kubernetes",
                status="not_observed",
                reason="Not present in the resume.",
                suggestion_type="learn_then_add",
                suggestion="Learn and practice before adding it.",
                learning_direction="Build a small Kubernetes deployment.",
            )
        ],
    )
    result = EvaluationResult(sample_id="s1", variant="single", status="completed", report=report)
    summary = summarize(variant="single", samples=[sample], results=[result])
    assert summary.requirement_status_accuracy == 1
    assert summary.requirement_coverage == 1
    assert summary.requirement_status_macro_f1 == 1
    assert summary.high_priority_coverage == 1


def test_evaluation_summary_checks_sources_and_suggestions() -> None:
    document = ParsedDocument(
        document_id=uuid4(),
        file_name="resume.docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        content_hash="b" * 64,
        blocks=[
            DocumentBlock(
                block_id="b1",
                order=0,
                block_type="paragraph",
                text="Used FastAPI to build an internal API.",
            )
        ],
        parser_name="test",
        parser_version="1",
    )
    sample = EvaluationSample(
        sample_id="s2",
        parsed_resume=document,
        jd_text="Build APIs with FastAPI.",
        expected_statuses={"req-001": "explicitly_covered"},
    )
    report = AlignmentReport(
        executive_summary="Summary",
        requirement_alignments=[
            CapabilityAlignment(
                requirement_id="req-001",
                requirement_statement="Build APIs with FastAPI",
                status="explicitly_covered",
                sources=[
                    SourceReference(
                        source_block_ids=["b1"],
                        evidence_text="Used FastAPI to build an internal API.",
                    )
                ],
                reason="Explicitly stated.",
                suggestion_type="keep",
                suggestion="Keep this evidence.",
            )
        ],
    )
    result = EvaluationResult(sample_id="s2", variant="single", status="completed", report=report)

    summary = summarize(variant="single", samples=[sample], results=[result])

    assert summary.citation_validity_rate == 1
    assert summary.evidence_match_rate == 1
    assert summary.suggestion_compliance_rate == 1
