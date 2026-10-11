import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from app.core.config import settings
from app.db.models import EvidenceKind
from app.services.evidence_segmentation import EvidenceDraft, normalize_text, segment_text


SUPPORTED_EXTENSIONS = {".docx", ".pdf", ".txt", ".md", ".markdown"}
PARSER_VERSIONS = {
    ".docx": "docx-v1",
    ".pdf": "pdf-text-v1",
    ".txt": "plain-text-v1",
    ".md": "markdown-v1",
    ".markdown": "markdown-v1",
}
CANONICAL_MEDIA_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}
_HEADING_LEVEL = re.compile(r"^heading\s+([1-6])$", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedDocument:
    normalized_text: str
    parser_version: str
    source_format: str
    media_type: str
    evidence: list[EvidenceDraft]


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def safe_source_filename(filename: str | None) -> str:
    candidate = "".join(
        character
        for character in (filename or "").replace("\\", "/")
        if character >= " " and character != "\x7f"
    )
    return Path(candidate).name.strip()


def parse_uploaded_document(
    *, filename: str | None, media_type: str | None, data: bytes
) -> ParsedDocument:
    safe_filename = safe_source_filename(filename)
    if not safe_filename:
        raise ValueError("上传文件必须包含文件名。")
    if len(safe_filename) > 255:
        raise ValueError("文件名不能超过 255 个字符。")
    if not data:
        raise ValueError("上传文件不能为空。")
    if len(data) > settings.material_upload_max_bytes:
        raise ValueError(
            f"文件不能超过 {settings.material_upload_max_bytes // (1024 * 1024)} MB。"
        )

    extension = Path(safe_filename).suffix.lower()
    if extension == ".doc":
        raise ValueError("暂不支持旧版 .doc，请另存为 .docx 后再上传。")
    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError("仅支持 DOCX、文本型 PDF、TXT 和 Markdown 文件。")

    if extension == ".pdf":
        parsed = _parse_pdf(data)
    elif extension == ".docx":
        parsed = _parse_docx(data)
    else:
        parsed = _parse_text(data, extension)

    if len(parsed.normalized_text) > settings.material_extracted_text_max_chars:
        raise ValueError(
            "文件解析后的文本不能超过 "
            f"{settings.material_extracted_text_max_chars} 个字符。"
        )

    # Browsers do not always provide a reliable MIME type, so format validation is
    # based on extension plus file signature. The canonical value is persisted.
    return ParsedDocument(
        normalized_text=parsed.normalized_text,
        parser_version=parsed.parser_version,
        source_format=parsed.source_format,
        media_type=CANONICAL_MEDIA_TYPES[extension],
        evidence=_deduplicate_evidence(parsed.evidence),
    )


def _parse_text(data: bytes, extension: str) -> ParsedDocument:
    if b"\x00" in data:
        raise ValueError("文本文件包含二进制内容，无法作为纯文本导入。")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("TXT/Markdown 文件必须使用 UTF-8 编码。") from exc

    normalized = normalize_text(text)
    source_format = "markdown" if extension in {".md", ".markdown"} else "text"
    drafts = [
        EvidenceDraft(
            text=draft.text,
            kind=draft.kind,
            locator_json={**draft.locator_json, "source_format": source_format},
        )
        for draft in segment_text(normalized)
    ]
    return ParsedDocument(
        normalized_text=normalized,
        parser_version=PARSER_VERSIONS[extension],
        source_format=source_format,
        media_type=CANONICAL_MEDIA_TYPES[extension],
        evidence=drafts,
    )


def _parse_pdf(data: bytes) -> ParsedDocument:
    if not data.lstrip().startswith(b"%PDF-"):
        raise ValueError("文件扩展名是 PDF，但文件签名无效。")
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted and reader.decrypt("") == 0:
            raise ValueError("暂不支持需要密码的 PDF。")
        if len(reader.pages) > settings.material_pdf_max_pages:
            raise ValueError(f"PDF 不能超过 {settings.material_pdf_max_pages} 页。")

        pages: list[str] = []
        drafts: list[EvidenceDraft] = []
        global_block_index = 0
        extracted_chars = 0
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if not page_text:
                continue
            extracted_chars += len(page_text)
            if extracted_chars > settings.material_extracted_text_max_chars:
                raise ValueError(
                    f"文件解析后的文本不能超过 "
                    f"{settings.material_extracted_text_max_chars} 个字符。"
                )
            pages.append(page_text)
            for page_block_index, draft in enumerate(segment_text(page_text), start=1):
                global_block_index += 1
                drafts.append(
                    EvidenceDraft(
                        text=draft.text,
                        kind=draft.kind,
                        locator_json={
                            **draft.locator_json,
                            "source_format": "pdf",
                            "page_number": page_number,
                            "page_block_index": page_block_index,
                            "block_index": global_block_index,
                        },
                    )
                )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 文件损坏或无法解析。") from exc

    if not pages:
        raise ValueError(
            "PDF 未检测到可提取文本，可能是扫描件；当前版本暂不支持 OCR。"
        )
    return ParsedDocument(
        normalized_text=normalize_text("\n\n".join(pages)),
        parser_version=PARSER_VERSIONS[".pdf"],
        source_format="pdf",
        media_type=CANONICAL_MEDIA_TYPES[".pdf"],
        evidence=drafts,
    )


def _validate_docx_archive(data: bytes) -> None:
    if not data.startswith(b"PK"):
        raise ValueError("文件扩展名是 DOCX，但文件签名无效。")
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > settings.material_docx_max_entries:
                raise ValueError("DOCX 内部文件数量异常，已拒绝解析。")
            if any(entry.flag_bits & 0x1 for entry in entries):
                raise ValueError("暂不支持加密的 DOCX。")
            if any(entry.filename.lower().endswith("vbaproject.bin") for entry in entries):
                raise ValueError("不支持包含宏的 Word 文件，请另存为普通 DOCX。")
            total_size = sum(entry.file_size for entry in entries)
            if total_size > settings.material_docx_max_uncompressed_bytes:
                raise ValueError("DOCX 解压后体积过大，已拒绝解析。")
            if "word/document.xml" not in archive.namelist():
                raise ValueError("DOCX 缺少正文结构，无法解析。")
    except ValueError:
        raise
    except BadZipFile as exc:
        raise ValueError("DOCX 文件损坏或格式无效。") from exc


def _parse_docx(data: bytes) -> ParsedDocument:
    _validate_docx_archive(data)
    try:
        document = Document(BytesIO(data))
    except Exception as exc:
        raise ValueError("DOCX 文件损坏或无法解析。") from exc

    normalized_blocks: list[str] = []
    drafts: list[EvidenceDraft] = []
    heading_path: list[str] = []
    paragraph_index = 0
    table_index = 0
    block_index = 0

    for block in _iter_docx_blocks(document):
        if isinstance(block, Paragraph):
            paragraph_index += 1
            text = block.text.strip()
            if not text:
                continue
            style_name = block.style.name if block.style is not None else ""
            heading_match = _HEADING_LEVEL.match(style_name)
            if heading_match:
                level = int(heading_match.group(1))
                heading_path[:] = heading_path[: level - 1]
                heading_path.append(text)
                normalized_blocks.append(f"{'#' * level} {text}")
                continue

            is_bullet = "list" in style_name.lower() or (
                block._p.pPr is not None and block._p.pPr.numPr is not None
            )
            block_index += 1
            normalized_blocks.append(f"- {text}" if is_bullet else text)
            drafts.append(
                EvidenceDraft(
                    text=text,
                    kind=EvidenceKind.BULLET if is_bullet else EvidenceKind.PARAGRAPH,
                    locator_json={
                        "source_format": "docx",
                        "paragraph_index": paragraph_index,
                        "block_index": block_index,
                        "style": style_name,
                        "heading_path": heading_path.copy(),
                    },
                )
            )
        elif isinstance(block, Table):
            table_index += 1
            table_rows: list[str] = []
            for row_index, row in enumerate(block.rows, start=1):
                row_cells: list[str] = []
                for column_index, cell in enumerate(row.cells, start=1):
                    cell_text = "\n".join(
                        paragraph.text.strip()
                        for paragraph in cell.paragraphs
                        if paragraph.text.strip()
                    )
                    row_cells.append(cell_text)
                    if not cell_text:
                        continue
                    block_index += 1
                    drafts.append(
                        EvidenceDraft(
                            text=cell_text,
                            kind=EvidenceKind.PARAGRAPH,
                            locator_json={
                                "source_format": "docx",
                                "table_index": table_index,
                                "row_index": row_index,
                                "column_index": column_index,
                                "block_index": block_index,
                                "heading_path": heading_path.copy(),
                            },
                        )
                    )
                if any(row_cells):
                    table_rows.append(" | ".join(row_cells))
            if table_rows:
                normalized_blocks.append("\n".join(table_rows))

    normalized = normalize_text("\n\n".join(normalized_blocks))
    if not drafts:
        drafts = [
            EvidenceDraft(
                text=draft.text,
                kind=draft.kind,
                locator_json={**draft.locator_json, "source_format": "docx"},
            )
            for draft in segment_text(normalized)
        ]
    return ParsedDocument(
        normalized_text=normalized,
        parser_version=PARSER_VERSIONS[".docx"],
        source_format="docx",
        media_type=CANONICAL_MEDIA_TYPES[".docx"],
        evidence=drafts,
    )


def _iter_docx_blocks(document: DocxDocument) -> Iterator[Paragraph | Table]:
    """Yield body paragraphs and tables in source order across python-docx versions."""
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def _deduplicate_evidence(drafts: list[EvidenceDraft]) -> list[EvidenceDraft]:
    """Keep DB uniqueness while retaining every repeated source locator."""
    by_hash: dict[str, EvidenceDraft] = {}
    for draft in drafts:
        digest = hashlib.sha256(draft.text.encode("utf-8")).hexdigest()
        existing = by_hash.get(digest)
        if existing is None:
            by_hash[digest] = draft
            continue
        locators = list(existing.locator_json.get("duplicate_locators", []))
        locators.append(draft.locator_json)
        by_hash[digest] = EvidenceDraft(
            text=existing.text,
            kind=existing.kind,
            locator_json={**existing.locator_json, "duplicate_locators": locators},
        )
    return list(by_hash.values())
