import pytest
from pydantic import ValidationError

from app.evaluation.scoring import EvaluationRecord, summarize


def test_summarize_uses_pooled_counts_and_mean_costs():
    records = [
        EvaluationRecord(
            case_id="S1",
            variant="full",
            total_claims=3,
            traceable_claims=3,
            unsupported_claims_delivered=0,
            total_tokens=100,
            e2e_latency_ms=1000,
        ),
        EvaluationRecord(
            case_id="S2",
            variant="full",
            total_claims=1,
            traceable_claims=0,
            unsupported_claims_delivered=1,
            total_tokens=300,
            e2e_latency_ms=3000,
        ),
    ]

    metrics = summarize(records)["variants"]["full"]

    assert metrics["traceable_claim_rate"] == 0.75
    assert metrics["unsupported_claim_delivery_rate"] == 0.25
    assert metrics["average_total_tokens"] == 200
    assert metrics["average_e2e_latency_ms"] == 2000


def test_record_rejects_numerator_larger_than_denominator():
    with pytest.raises(ValidationError):
        EvaluationRecord(
            case_id="S1",
            variant="baseline",
            total_claims=1,
            traceable_claims=2,
        )

