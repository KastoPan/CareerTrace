import operator
from typing import Annotated, TypedDict

from app.schemas.agents import AlignmentReport, JDProfile, ResumeProfile, ReviewResult
from app.schemas.documents import ParsedDocument


class AnalysisState(TypedDict, total=False):
    task_id: str
    parsed_resume: ParsedDocument
    jd_text: str
    resume_profile: ResumeProfile
    jd_profile: JDProfile
    alignment_report: AlignmentReport
    review_result: ReviewResult
    review_retry_count: int
    status: str
    current_node: str
    events: Annotated[list[dict], operator.add]
    errors: Annotated[list[str], operator.add]
