from uuid import uuid4

from app.evaluation.models import EvaluationResult, EvaluationSample, EvaluationSummary
from app.evaluation.reporting import write_comparison_outputs
from app.schemas.documents import ParsedDocument


def test_comparison_outputs_are_created(tmp_path) -> None:
    sample = EvaluationSample(
        sample_id="sample-1",
        parsed_resume=ParsedDocument(
            document_id=uuid4(),
            file_name="resume.txt",
            mime_type="text/plain",
            content_hash="a" * 64,
            blocks=[],
            parser_name="test",
            parser_version="1",
        ),
        jd_text="A sufficiently long job description.",
        expected_statuses={"req-001": "not_observed"},
    )
    results = {
        "single": [
            EvaluationResult(
                sample_id=sample.sample_id,
                variant="single",
                status="failed",
                error="test failure",
            )
        ],
        "four_agent": [
            EvaluationResult(
                sample_id=sample.sample_id,
                variant="four_agent",
                status="failed",
                error="test failure",
            )
        ],
    }
    summaries = {
        variant: EvaluationSummary(
            variant=variant,
            sample_count=1,
            completed_count=0,
            valid_report_rate=0,
            total_input_tokens=0,
            total_output_tokens=0,
            total_latency_ms=0,
        )
        for variant in results
    }

    write_comparison_outputs(
        output_dir=tmp_path,
        samples=[sample],
        results=results,
        summaries=summaries,
    )

    assert (tmp_path / "comparison.md").exists()
    assert (tmp_path / "comparison.csv").exists()
    assert (tmp_path / "case-results.csv").exists()
    assert (tmp_path / "comparison.json").exists()
