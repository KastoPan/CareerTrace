from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.db.models import EvidenceKind, MaterialKind, MaterialStatus, MaterialVersionStatus


class MaterialSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: MaterialKind
    display_name: str
    active_version_id: UUID | None
    status: MaterialStatus
    created_at: datetime


class MaterialVersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    material_id: UUID
    version_no: int
    content_hash: str
    parser_version: str
    source_format: str
    source_filename: str | None
    source_media_type: str | None
    source_file_hash: str | None
    source_size_bytes: int | None
    status: MaterialVersionStatus
    created_at: datetime


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    material_version_id: UUID
    text: str
    kind: EvidenceKind
    locator_json: dict
    enabled: bool
    created_at: datetime


class MaterialImportResponse(BaseModel):
    material: MaterialSummary
    version: MaterialVersionSummary
    evidence: list[EvidenceResponse]


class EvidenceUpdate(BaseModel):
    enabled: bool
