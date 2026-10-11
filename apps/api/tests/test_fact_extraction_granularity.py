from app.db.models import (
    CareerFactType,
    ExtractionConfidence,
    FactEvidenceSupportType,
)
from app.providers.moonshot import ExtractedEvidenceLink, ExtractedFact
from app.services.fact_extraction import _normalize_extracted_facts


def _fact(statement: str, evidence_id: str) -> ExtractedFact:
    return ExtractedFact(
        fact_type=CareerFactType.PROJECT,
        statement=statement,
        evidence=[
            ExtractedEvidenceLink(
                evidence_id=evidence_id,
                support_type=FactEvidenceSupportType.DIRECT,
            )
        ],
        extraction_confidence=ExtractionConfidence.HIGH,
    )


def test_multiple_atomic_outputs_from_one_bullet_become_one_complete_fact():
    batch = [
        {
            "evidence_id": "bullet-1",
            "material_kind": "resume",
            "kind": "bullet",
            "heading_path": ["CareerTrace"],
            "text": "- 设计 Agent 工作流，实现意图路由和结构化工具调用，并串联事实检索与建议生成。",
        }
    ]

    result = _normalize_extracted_facts(
        batch,
        [
            _fact("设计 Agent 工作流", "bullet-1"),
            _fact("实现意图路由", "bullet-1"),
            _fact("实现结构化工具调用", "bullet-1"),
        ],
    )

    assert len(result) == 1
    assert result[0].statement == (
        "设计 Agent 工作流，实现意图路由和结构化工具调用，并串联事实检索与建议生成。"
    )
    assert result[0].evidence[0].evidence_id == "bullet-1"


def test_independent_paragraph_facts_keep_model_selected_granularity():
    batch = [
        {
            "evidence_id": "paragraph-1",
            "material_kind": "resume",
            "kind": "paragraph",
            "heading_path": ["个人总结"],
            "text": "熟悉 Python。拥有后端开发经验。",
        }
    ]
    facts = [
        _fact("熟悉 Python", "paragraph-1"),
        _fact("拥有后端开发经验", "paragraph-1"),
    ]

    result = _normalize_extracted_facts(batch, facts)

    assert [item.statement for item in result] == [
        "熟悉 Python",
        "拥有后端开发经验",
    ]


def test_resume_bullet_is_recovered_when_provider_omits_it():
    batch = [
        {
            "evidence_id": "bullet-1",
            "material_kind": "resume",
            "kind": "bullet",
            "heading_path": ["项目经历"],
            "text": "- 构建 Evidence Guard，对生成主张执行来源核验。",
        }
    ]

    result = _normalize_extracted_facts(batch, [])

    assert len(result) == 1
    assert result[0].statement == "构建 Evidence Guard，对生成主张执行来源核验。"
    assert result[0].fact_type == CareerFactType.PROJECT
    assert result[0].extraction_confidence == ExtractionConfidence.MEDIUM


def test_non_resume_bullet_is_not_invented_when_provider_omits_it():
    batch = [
        {
            "evidence_id": "bullet-1",
            "material_kind": "report",
            "kind": "bullet",
            "heading_path": ["待办事项"],
            "text": "- 下周补充数据。",
        }
    ]

    assert _normalize_extracted_facts(batch, []) == []
