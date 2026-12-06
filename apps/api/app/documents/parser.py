import hashlib
import re
import zipfile
from io import BytesIO
from pathlib import Path
from uuid import UUID

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.config import Settings
from app.schemas.documents import DocumentBlock, ParsedDocument


class DocumentParseError(ValueError):
    pass


def _block_id(order: int, text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]
    return f"block-{order:05d}-{digest}"


def _normalize_text(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text.replace("\u00a0", " ")).strip()


def _make_block(
    *,
    order: int,
    text: str,
    block_type: str,
    page_number: int | None = None,
    bbox: list[float] | None = None,
    section_path: list[str] | None = None,
) -> DocumentBlock:
    normalized = _normalize_text(text)
    return DocumentBlock(
        block_id=_block_id(order, normalized),
        page_number=page_number,
        order=order,
        block_type=block_type,
        text=normalized,
        bbox=bbox,
        section_path=section_path or [],
    )


def _validate_docx_archive(content: bytes, settings: Settings) -> None:
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 2_000:
                raise DocumentParseError("DOCX contains too many archive entries")
            if sum(entry.file_size for entry in entries) > 50 * 1024 * 1024:
                raise DocumentParseError("DOCX uncompressed content is too large")
            if "word/document.xml" not in archive.namelist():
                raise DocumentParseError("Invalid DOCX: word/document.xml is missing")
    except zipfile.BadZipFile as exc:
        raise DocumentParseError("Invalid or damaged DOCX file") from exc


def _parse_docx(content: bytes, settings: Settings) -> tuple[list[DocumentBlock], list[str]]:
    _validate_docx_archive(content, settings)
    try:
        document = Document(BytesIO(content))
    except Exception as exc:
        raise DocumentParseError("Unable to open DOCX file") from exc

    blocks: list[DocumentBlock] = []
    section_path: list[str] = []

    for element in document.iter_inner_content():
        if isinstance(element, Paragraph):
            text = _normalize_text(element.text)
            if not text:
                continue
            style_name = (element.style.name if element.style else "").lower()
            if "heading" in style_name or "标题" in style_name:
                block_type = "heading"
                section_path = [text]
            elif "list" in style_name or re.match(r"^[•●▪◦\-]", text):
                block_type = "bullet"
            else:
                block_type = "paragraph"
            blocks.append(
                _make_block(
                    order=len(blocks),
                    text=text,
                    block_type=block_type,
                    section_path=section_path,
                )
            )
        elif isinstance(element, Table):
            for row in element.rows:
                for cell in row.cells:
                    text = _normalize_text(cell.text)
                    if text:
                        blocks.append(
                            _make_block(
                                order=len(blocks),
                                text=text,
                                block_type="table_cell",
                                section_path=section_path,
                            )
                        )

    if not blocks:
        raise DocumentParseError("No readable text was found in the DOCX file")
    return blocks, []


def _parse_pdf(content: bytes, settings: Settings) -> tuple[list[DocumentBlock], list[str]]:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise DocumentParseError("Invalid, damaged, or unsupported PDF file") from exc

    try:
        if document.needs_pass:
            raise DocumentParseError("Encrypted PDF files are not supported")
        if document.page_count > settings.pdf_max_pages:
            raise DocumentParseError(f"PDF exceeds the {settings.pdf_max_pages}-page limit")

        blocks: list[DocumentBlock] = []
        for page_index, page in enumerate(document):
            for raw in page.get_text("blocks", sort=True):
                x0, y0, x1, y1, text = raw[:5]
                normalized = _normalize_text(text)
                if not normalized:
                    continue
                block_type = "bullet" if re.match(r"^[•●▪◦\-]", normalized) else "paragraph"
                blocks.append(
                    _make_block(
                        order=len(blocks),
                        text=normalized,
                        block_type=block_type,
                        page_number=page_index + 1,
                        bbox=[float(x0), float(y0), float(x1), float(y1)],
                    )
                )
    finally:
        document.close()

    total_chars = sum(len(block.text) for block in blocks)
    if not blocks or total_chars < 40:
        raise DocumentParseError("The PDF has no usable text layer; scanned PDFs are not supported")
    return blocks, []


def parse_document(
    *,
    document_id: UUID,
    file_name: str,
    mime_type: str,
    content: bytes,
    settings: Settings,
) -> ParsedDocument:
    if not content:
        raise DocumentParseError("The uploaded file is empty")
    if len(content) > settings.upload_max_bytes:
        raise DocumentParseError(
            f"File exceeds the {settings.upload_max_bytes // (1024 * 1024)} MiB limit"
        )

    suffix = Path(file_name).suffix.lower()
    if suffix == ".docx":
        blocks, warnings = _parse_docx(content, settings)
        actual_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        parser_name = "python-docx"
    elif suffix == ".pdf":
        blocks, warnings = _parse_pdf(content, settings)
        actual_mime = "application/pdf"
        parser_name = "PyMuPDF"
    else:
        raise DocumentParseError("Only .docx and text-based .pdf files are supported")

    total_chars = sum(len(block.text) for block in blocks)
    if total_chars > settings.extracted_text_max_chars:
        raise DocumentParseError("Extracted text exceeds the configured limit")

    return ParsedDocument(
        document_id=document_id,
        file_name=Path(file_name).name,
        mime_type=actual_mime,
        content_hash=hashlib.sha256(content).hexdigest(),
        blocks=blocks,
        parser_name=parser_name,
        parser_version="1.0",
        warnings=warnings,
    )
