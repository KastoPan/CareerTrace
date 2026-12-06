import hashlib
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.documents import DocumentParseError, parse_document
from app.models import ResumeDocument


async def ingest_resume(
    *, upload: UploadFile, session: Session, settings: Settings
) -> tuple[ResumeDocument, bool]:
    file_name = Path(upload.filename or "resume").name
    suffix = Path(file_name).suffix.lower()
    if suffix not in {".docx", ".pdf"}:
        raise DocumentParseError("Only .docx and text-based .pdf files are supported")

    content = await upload.read(settings.upload_max_bytes + 1)
    if len(content) > settings.upload_max_bytes:
        raise DocumentParseError(
            f"File exceeds the {settings.upload_max_bytes // (1024 * 1024)} MiB limit"
        )

    content_hash = hashlib.sha256(content).hexdigest()
    existing = session.scalar(
        select(ResumeDocument).where(ResumeDocument.content_hash == content_hash)
    )
    if existing is not None:
        return existing, True

    document_id = uuid4()
    storage_root = settings.upload_storage_path.resolve()
    storage_root.mkdir(parents=True, exist_ok=True)
    storage_path = storage_root / f"{document_id}{suffix}"
    storage_path.write_bytes(content)

    record = ResumeDocument(
        id=document_id,
        file_name=file_name,
        mime_type=upload.content_type or "application/octet-stream",
        content_hash=content_hash,
        storage_path=str(storage_path),
        status="parsing",
    )
    session.add(record)
    session.flush()

    try:
        parsed = parse_document(
            document_id=document_id,
            file_name=file_name,
            mime_type=record.mime_type,
            content=content,
            settings=settings,
        )
        record.mime_type = parsed.mime_type
        record.parsed_document = parsed.model_dump(mode="json")
        record.warnings = parsed.warnings
        record.status = "ready"
    except DocumentParseError as exc:
        record.status = "parse_failed"
        record.error_message = str(exc)

    session.commit()
    session.refresh(record)
    return record, False


def delete_resume_file(record: ResumeDocument, settings: Settings) -> None:
    path = Path(record.storage_path).resolve()
    root = settings.upload_storage_path.resolve()
    if path.is_relative_to(root):
        path.unlink(missing_ok=True)
