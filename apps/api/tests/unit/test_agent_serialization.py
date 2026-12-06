import json

from app.agents.runners import _json
from app.schemas.agents import AlignmentReport, JDProfile, ResumeProfile, ReviewResult


def test_json_serializes_nested_agent_models() -> None:
    payload = {
        "resume_profile": ResumeProfile(summary="Python backend developer"),
        "jd_profile": JDProfile(role_summary="Backend role"),
        "previous_report": AlignmentReport(
            executive_summary="Initial report",
            requirement_alignments=[],
        ),
        "review": ReviewResult(verdict="pass"),
    }

    decoded = json.loads(_json(payload))

    assert decoded["resume_profile"]["summary"] == "Python backend developer"
    assert decoded["jd_profile"]["role_summary"] == "Backend role"
    assert decoded["previous_report"]["executive_summary"] == "Initial report"
    assert decoded["review"]["verdict"] == "pass"

