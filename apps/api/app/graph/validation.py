from app.schemas.agents import AlignmentReport, JDProfile, ResumeProfile
from app.schemas.documents import ParsedDocument


def validate_resume_profile_references(*, profile: ResumeProfile, document: ParsedDocument) -> None:
    valid_blocks = {block.block_id for block in document.blocks}
    capability_ids = [capability.capability_id for capability in profile.capabilities]
    if len(capability_ids) != len(set(capability_ids)):
        raise ValueError("Resume profile contains duplicate capability IDs")
    sourced_items = [
        *profile.education_items,
        *profile.skill_items,
        *profile.experience_items,
        *profile.project_items,
        *profile.capabilities,
        *profile.ambiguities,
    ]
    for item in sourced_items:
        for source in item.sources:
            invalid = set(source.source_block_ids) - valid_blocks
            if invalid:
                raise ValueError(f"Resume profile uses invalid blocks: {invalid}")


def validate_jd_profile(profile: JDProfile) -> None:
    requirement_ids = [item.requirement_id for item in profile.requirements]
    if len(requirement_ids) != len(set(requirement_ids)):
        raise ValueError("JD profile contains duplicate requirement IDs")


def validate_report_references(
    *, report: AlignmentReport, jd_profile: JDProfile, document: ParsedDocument
) -> None:
    expected = {requirement.requirement_id for requirement in jd_profile.requirements}
    actual = [alignment.requirement_id for alignment in report.requirement_alignments]
    if len(actual) != len(set(actual)):
        raise ValueError("Alignment report contains duplicate requirement IDs")
    if set(actual) != expected:
        missing = expected - set(actual)
        extra = set(actual) - expected
        raise ValueError(f"Requirement coverage mismatch; missing={missing}, extra={extra}")

    valid_blocks = {block.block_id for block in document.blocks}
    for alignment in report.requirement_alignments:
        for source in alignment.sources:
            invalid = set(source.source_block_ids) - valid_blocks
            if invalid:
                raise ValueError(
                    f"Alignment {alignment.requirement_id} uses invalid blocks: {invalid}"
                )
