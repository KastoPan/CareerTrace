from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.db.models import FactReviewAction
from app.schemas.career_facts import CandidateFactCreate, FactEvidenceInput, FactReviewCreate


def test_candidate_fact_rejects_duplicate_evidence_links() -> None:
    evidence_id = uuid4()

    with pytest.raises(ValidationError, match="同一条证据只能关联一次"):
        CandidateFactCreate(
            fact_type="skill",
            statement="使用 PostgreSQL。",
            evidence=[
                FactEvidenceInput(evidence_id=evidence_id, support_type="direct"),
                FactEvidenceInput(evidence_id=evidence_id, support_type="context"),
            ],
        )


def test_edit_confirmation_requires_replacement_statement() -> None:
    with pytest.raises(ValidationError, match="编辑确认时必须提供修改后的事实表述"):
        FactReviewCreate(action=FactReviewAction.EDIT_CONFIRM, revision=1)
