import hashlib
import re
from dataclasses import dataclass

from app.db.models import EvidenceKind

PARSER_VERSION = "text-markdown-v1"
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET_PATTERN = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")


@dataclass(frozen=True)
class EvidenceDraft:
    text: str
    kind: EvidenceKind
    locator_json: dict


def normalize_text(content: str) -> str:
    if "\x00" in content:
        raise ValueError("材料内容包含无效的 NUL 字符。")
    normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise ValueError("材料内容不能为空。")
    return normalized


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def segment_text(content: str) -> list[EvidenceDraft]:
    """Create stable paragraph/bullet Evidence while preserving source offsets."""
    drafts: list[EvidenceDraft] = []
    heading_path: list[str] = []
    pending_lines: list[str] = []
    pending_start: int | None = None
    block_index = 0
    cursor = 0

    def flush_paragraph(end_offset: int) -> None:
        nonlocal pending_lines, pending_start, block_index
        if pending_start is None:
            return
        text = "".join(pending_lines).strip()
        if text:
            block_index += 1
            drafts.append(
                EvidenceDraft(
                    text=text,
                    kind=EvidenceKind.PARAGRAPH,
                    locator_json={
                        "heading_path": heading_path.copy(),
                        "block_index": block_index,
                        "start_char": pending_start,
                        "end_char": end_offset,
                    },
                )
            )
        pending_lines = []
        pending_start = None

    for raw_line in content.splitlines(keepends=True):
        line_without_newline = raw_line.rstrip("\n")
        line_end = cursor + len(line_without_newline)
        stripped = line_without_newline.strip()
        heading_match = _HEADING_PATTERN.match(stripped)

        if not stripped:
            flush_paragraph(cursor)
        elif heading_match:
            flush_paragraph(cursor)
            level = len(heading_match.group(1))
            heading = heading_match.group(2)
            heading_path[:] = heading_path[: level - 1]
            heading_path.append(heading)
        elif _BULLET_PATTERN.match(line_without_newline):
            flush_paragraph(cursor)
            block_index += 1
            drafts.append(
                EvidenceDraft(
                    text=line_without_newline,
                    kind=EvidenceKind.BULLET,
                    locator_json={
                        "heading_path": heading_path.copy(),
                        "block_index": block_index,
                        "start_char": cursor,
                        "end_char": line_end,
                    },
                )
            )
        else:
            if pending_start is None:
                pending_start = cursor
            pending_lines.append(raw_line)

        cursor += len(raw_line)

    flush_paragraph(len(content))

    if not drafts:
        block_index = 1
        drafts.append(
            EvidenceDraft(
                text=content,
                kind=EvidenceKind.PARAGRAPH,
                locator_json={
                    "heading_path": [],
                    "block_index": block_index,
                    "start_char": 0,
                    "end_char": len(content),
                },
            )
        )
    return drafts
