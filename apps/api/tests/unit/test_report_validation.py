from uuid import uuid4

import pytest

from app.graph.validation import validate_report_references
from app.schemas.agents import AlignmentReport, CapabilityAlignment, JDProfile, Requirement
from app.schemas.documents import DocumentBlock, ParsedDocument


def fixtures():
    document = ParsedDocument(
        document_id=uuid4(),
        file_name="resume.pdf",
        mime_type="application/pdf",
        content_hash="a" * 64,
        parser_name="test",
        parser_version="1",
        blocks=[DocumentBlock(block_id="block-1", order=0, block_type="paragraph", text="FastAPI")],
    )
    jd = JDProfile(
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
    return document, jd


def test_report_must_cover_every_requirement() -> None:
    document, jd = fixtures()
    report = AlignmentReport(executive_summary="Summary", requirement_alignments=[])
    with pytest.raises(ValueError, match="coverage mismatch"):
        validate_report_references(report=report, jd_profile=jd, document=document)


def test_report_rejects_unknown_block() -> None:
    document, jd = fixtures()
    alignment = CapabilityAlignment(
        requirement_id="req-1",
        requirement_statement="Use FastAPI",
        status="explicitly_covered",
        matched_capability_ids=["cap-1"],
        sources=[
            {
                "source_block_ids": ["unknown"],
                "evidence_text": "FastAPI",
            }
        ],
        reason="The resume explicitly mentions FastAPI.",
        suggestion_type="keep",
        suggestion="Keep this evidence visible.",
    )
    report = AlignmentReport(executive_summary="Summary", requirement_alignments=[alignment])
    with pytest.raises(ValueError, match="invalid blocks"):
        validate_report_references(report=report, jd_profile=jd, document=document)
