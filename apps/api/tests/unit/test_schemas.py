import pytest
from pydantic import ValidationError

from app.schemas.agents import CapabilityAlignment, ReviewIssue, ReviewResult


def test_needs_verification_requires_question() -> None:
    with pytest.raises(ValidationError):
        CapabilityAlignment(
            requirement_id="req-1",
            requirement_statement="Experience with agents",
            status="needs_verification",
            reason="The project may be relevant but details are missing.",
            suggestion_type="verify_then_add",
            suggestion="Verify implementation details before adding them.",
        )


def test_pass_cannot_contain_major_issue() -> None:
    issue = ReviewIssue(
        issue_id="issue-1",
        issue_type="unsupported_resume_claim",
        severity="major",
        target="req-1",
        reason="Claim has no source.",
        revision_instruction="Remove the unsupported claim.",
    )
    with pytest.raises(ValidationError):
        ReviewResult(verdict="pass", issues=[issue])
