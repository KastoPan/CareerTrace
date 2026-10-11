from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    DEFAULT_PROFILE_ID,
    Evidence,
    Material,
    MaterialKind,
    MaterialStatus,
    MaterialVersion,
    MaterialVersionStatus,
    Profile,
)
from app.services.document_parsing import (
    parse_uploaded_document,
    safe_source_filename,
    sha256_bytes,
)
from app.services.evidence_segmentation import (
    PARSER_VERSION,
    EvidenceDraft,
    normalize_text,
    segment_text,
    sha256,
)


def import_text_material(
    session: Session, *, display_name: str, kind: MaterialKind, content: str
) -> tuple[Material, MaterialVersion, list[Evidence]]:
    """Persist a first, immutable material version and its source-addressable Evidence."""
    normalized_text = normalize_text(content)
    drafts = [
        EvidenceDraft(
            text=draft.text,
            kind=draft.kind,
            locator_json={**draft.locator_json, "source_format": "text"},
        )
        for draft in segment_text(normalized_text)
    ]
    return _persist_material(
        session,
        display_name=display_name,
        kind=kind,
        normalized_text=normalized_text,
        parser_version=PARSER_VERSION,
        source_format="text",
        source_filename=None,
        source_media_type="text/plain",
        source_file_hash=None,
        source_blob=None,
        evidence_drafts=drafts,
    )


def import_file_material(
    session: Session,
    *,
    display_name: str,
    kind: MaterialKind,
    filename: str | None,
    media_type: str | None,
    data: bytes,
) -> tuple[Material, MaterialVersion, list[Evidence]]:
    parsed = parse_uploaded_document(filename=filename, media_type=media_type, data=data)
    return _persist_material(
        session,
        display_name=display_name,
        kind=kind,
        normalized_text=parsed.normalized_text,
        parser_version=parsed.parser_version,
        source_format=parsed.source_format,
        source_filename=safe_source_filename(filename),
        source_media_type=parsed.media_type,
        source_file_hash=sha256_bytes(data),
        source_blob=data,
        evidence_drafts=parsed.evidence,
    )


def _persist_material(
    session: Session,
    *,
    display_name: str,
    kind: MaterialKind,
    normalized_text: str,
    parser_version: str,
    source_format: str,
    source_filename: str | None,
    source_media_type: str | None,
    source_file_hash: str | None,
    source_blob: bytes | None,
    evidence_drafts: list[EvidenceDraft],
) -> tuple[Material, MaterialVersion, list[Evidence]]:
    clean_display_name = display_name.strip()
    if not clean_display_name:
        raise ValueError("材料名称不能为空。")
    if any(ord(character) < 32 for character in clean_display_name):
        raise ValueError("材料名称不能包含控制字符。")

    profile = session.get(Profile, DEFAULT_PROFILE_ID)
    if profile is None:
        raise RuntimeError("默认职业档案不存在，请先执行数据库迁移并重启 API。")

    content_hash = sha256(normalized_text)
    material_id = uuid4()
    version_id = uuid4()
    material = Material(
        id=material_id,
        profile_id=profile.id,
        kind=kind,
        display_name=clean_display_name,
        active_version_id=None,
        status=MaterialStatus.ACTIVE,
    )
    version = MaterialVersion(
        id=version_id,
        profile_id=profile.id,
        material_id=material_id,
        version_no=1,
        content_hash=content_hash,
        normalized_text=normalized_text,
        parser_version=parser_version,
        source_format=source_format,
        source_filename=source_filename,
        source_media_type=source_media_type,
        source_file_hash=source_file_hash,
        source_size_bytes=len(source_blob) if source_blob is not None else None,
        source_blob=source_blob,
        status=MaterialVersionStatus.READY,
    )
    evidence: list[Evidence] = []
    evidence_by_hash: dict[str, Evidence] = {}
    for draft in evidence_drafts:
        text_hash = sha256(draft.text)
        existing = evidence_by_hash.get(text_hash)
        if existing is not None:
            duplicate_locators = list(existing.locator_json.get("duplicate_locators", []))
            duplicate_locators.append(draft.locator_json)
            existing.locator_json = {
                **existing.locator_json,
                "duplicate_locators": duplicate_locators,
            }
            continue
        item = Evidence(
            id=uuid4(),
            profile_id=profile.id,
            material_version_id=version_id,
            text=draft.text,
            text_hash=text_hash,
            kind=draft.kind,
            locator_json={**draft.locator_json, "parser_version": parser_version},
            enabled=True,
        )
        evidence_by_hash[text_hash] = item
        evidence.append(item)
    if not evidence:
        raise ValueError("材料中没有可用于建立证据的文本。")

    # The active-version foreign key forms a deliberate cycle with material_versions.
    # Persist the three stages explicitly so PostgreSQL can validate each reference.
    session.add(material)
    session.flush()
    session.add(version)
    session.flush()
    material.active_version_id = version_id
    session.add_all(evidence)
    profile.corpus_revision += 1
    session.flush()
    return material, version, evidence


def list_materials(session: Session) -> list[Material]:
    return list(
        session.scalars(
            select(Material)
            .where(Material.profile_id == DEFAULT_PROFILE_ID, Material.status == MaterialStatus.ACTIVE)
            .order_by(Material.created_at.desc(), Material.id.desc())
        )
    )


def list_evidence(session: Session, material_version_id: UUID | None = None) -> list[Evidence]:
    query = select(Evidence).where(Evidence.profile_id == DEFAULT_PROFILE_ID)
    if material_version_id is not None:
        query = query.where(Evidence.material_version_id == material_version_id)
    return list(session.scalars(query.order_by(Evidence.created_at, Evidence.id)))


def get_material_version(session: Session, version_id: UUID) -> MaterialVersion | None:
    return session.scalar(
        select(MaterialVersion).where(
            MaterialVersion.id == version_id,
            MaterialVersion.profile_id == DEFAULT_PROFILE_ID,
        )
    )


def set_evidence_enabled(session: Session, evidence_id: UUID, enabled: bool) -> Evidence | None:
    evidence = session.scalar(
        select(Evidence).where(Evidence.id == evidence_id, Evidence.profile_id == DEFAULT_PROFILE_ID)
    )
    if evidence is None:
        return None
    evidence.enabled = enabled
    session.flush()
    return evidence
