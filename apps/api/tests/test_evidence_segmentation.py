from app.db.models import EvidenceKind
from app.services.evidence_segmentation import normalize_text, segment_text


def test_segment_text_preserves_markdown_heading_bullet_and_offsets() -> None:
    source = "# CareerTrace\n\n项目说明第一段。\n\n- 使用 LangGraph 编排工作流\n\n第二段说明。"

    evidence = segment_text(normalize_text(source))

    assert [item.kind for item in evidence] == [
        EvidenceKind.PARAGRAPH,
        EvidenceKind.BULLET,
        EvidenceKind.PARAGRAPH,
    ]
    assert evidence[0].locator_json["heading_path"] == ["CareerTrace"]
    assert evidence[1].text == "- 使用 LangGraph 编排工作流"
    assert evidence[2].locator_json["start_char"] < evidence[2].locator_json["end_char"]
