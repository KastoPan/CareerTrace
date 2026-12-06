from io import BytesIO
from uuid import uuid4

from docx import Document

from app.core.config import Settings
from app.documents import parse_document


def test_parse_docx_preserves_blocks() -> None:
    document = Document()
    document.add_heading("项目经历", level=1)
    document.add_paragraph("使用 FastAPI 开发后端服务。")
    document.add_paragraph("将接口延迟降低 20%。", style="List Bullet")
    buffer = BytesIO()
    document.save(buffer)

    parsed = parse_document(
        document_id=uuid4(),
        file_name="resume.docx",
        mime_type="application/octet-stream",
        content=buffer.getvalue(),
        settings=Settings(_env_file=None),
    )

    assert [block.block_type for block in parsed.blocks] == [
        "heading",
        "paragraph",
        "bullet",
    ]
    assert len({block.block_id for block in parsed.blocks}) == 3
    assert parsed.parser_name == "python-docx"
