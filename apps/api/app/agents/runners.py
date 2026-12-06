import json

from pydantic import BaseModel

from app.agents.prompts import (
    ALIGNMENT_SYSTEM,
    JD_SYSTEM,
    RESUME_SYSTEM,
    REVIEW_SYSTEM,
    SINGLE_AGENT_SYSTEM,
)
from app.providers.base import ModelProvider, StructuredGeneration
from app.schemas.agents import AlignmentReport, JDProfile, ResumeProfile, ReviewResult
from app.schemas.documents import ParsedDocument


def _json_default(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        default=_json_default,
    )


class AgentRunner:
    def __init__(self, provider: ModelProvider) -> None:
        self.provider = provider

    async def analyze_resume(self, document: ParsedDocument) -> StructuredGeneration:
        blocks = [block.model_dump(mode="json") for block in document.blocks]
        return await self.provider.generate_structured(
            messages=[
                {"role": "system", "content": RESUME_SYSTEM},
                {
                    "role": "user",
                    "content": "Resume blocks:\n" + _json(blocks),
                },
            ],
            output_model=ResumeProfile,
        )

    async def analyze_jd(self, jd_text: str) -> StructuredGeneration:
        return await self.provider.generate_structured(
            messages=[
                {"role": "system", "content": JD_SYSTEM},
                {"role": "user", "content": "Job description:\n" + jd_text},
            ],
            output_model=JDProfile,
        )

    async def align(
        self,
        *,
        resume_profile: ResumeProfile,
        jd_profile: JDProfile,
        previous_report: AlignmentReport | None = None,
        review: ReviewResult | None = None,
    ) -> StructuredGeneration:
        payload: dict[str, object] = {
            "resume_profile": resume_profile,
            "jd_profile": jd_profile,
        }
        if previous_report is not None and review is not None:
            payload["previous_report"] = previous_report
            payload["review_critique"] = review
            payload["revision_rule"] = (
                "Fix only the cited issues. Do not add unsupported facts or omit requirements."
            )
        return await self.provider.generate_structured(
            messages=[
                {"role": "system", "content": ALIGNMENT_SYSTEM},
                {"role": "user", "content": _json(payload)},
            ],
            output_model=AlignmentReport,
        )

    async def review(
        self,
        *,
        document: ParsedDocument,
        jd_text: str,
        resume_profile: ResumeProfile,
        jd_profile: JDProfile,
        report: AlignmentReport,
    ) -> StructuredGeneration:
        payload = {
            "resume_blocks": [block.model_dump(mode="json") for block in document.blocks],
            "job_description": jd_text,
            "resume_profile": resume_profile,
            "jd_profile": jd_profile,
            "alignment_report": report,
        }
        return await self.provider.generate_structured(
            messages=[
                {"role": "system", "content": REVIEW_SYSTEM},
                {"role": "user", "content": _json(payload)},
            ],
            output_model=ReviewResult,
        )

    async def direct_baseline(
        self, *, document: ParsedDocument, jd_text: str
    ) -> StructuredGeneration:
        payload = {
            "resume_blocks": [block.model_dump(mode="json") for block in document.blocks],
            "job_description": jd_text,
        }
        return await self.provider.generate_structured(
            messages=[
                {"role": "system", "content": SINGLE_AGENT_SYSTEM},
                {"role": "user", "content": _json(payload)},
            ],
            output_model=AlignmentReport,
        )
