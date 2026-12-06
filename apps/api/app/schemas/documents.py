from typing import Literal
from uuid import UUID

from app.schemas.base import StrictModel


class DocumentBlock(StrictModel):
    block_id: str
    page_number: int | None = None
    order: int
    block_type: Literal["heading", "paragraph", "bullet", "table_cell"]
    text: str
    bbox: list[float] | None = None
    section_path: list[str] = []


class ParsedDocument(StrictModel):
    schema_version: str = "1.0"
    document_id: UUID
    file_name: str
    mime_type: str
    content_hash: str
    blocks: list[DocumentBlock]
    parser_name: str
    parser_version: str
    warnings: list[str] = []
