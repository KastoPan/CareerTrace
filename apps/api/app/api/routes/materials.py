from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.deps import get_session
from app.core.config import settings
from app.db.models import Evidence, MaterialKind
from app.schemas.materials import (
    EvidenceResponse,
    EvidenceUpdate,
    MaterialImportResponse,
    MaterialSummary,
    MaterialVersionSummary,
)
from app.schemas.deletions import ResourceDeletionResponse
from app.services.resource_deletion import (
    ResourceDeletionConflictError,
    ResourceNotFoundError,
    delete_material,
)
from app.services.materials import (
    get_material_version,
    import_file_material,
    import_text_material,
    list_evidence,
    list_materials,
    set_evidence_enabled,
)

router = APIRouter()


@router.post(
    "/materials",
    response_model=MaterialImportResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_material(
    display_name: Annotated[str, Form(min_length=1, max_length=200)],
    kind: Annotated[MaterialKind, Form()],
    session: Annotated[Session, Depends(get_session)],
    content: Annotated[
        str | None, Form(max_length=settings.material_extracted_text_max_chars)
    ] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> MaterialImportResponse:
    """Import exactly one pasted text value or one supported source file."""
    if (content is None) == (file is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="请在上传文件和粘贴文本中选择一种导入方式。",
        )
    try:
        if file is not None:
            data = file.file.read(settings.material_upload_max_bytes + 1)
            if len(data) > settings.material_upload_max_bytes:
                raise ValueError(
                    "文件不能超过 "
                    f"{settings.material_upload_max_bytes // (1024 * 1024)} MB。"
                )
            material, version, evidence = import_file_material(
                session,
                display_name=display_name,
                kind=kind,
                filename=file.filename,
                media_type=file.content_type,
                data=data,
            )
        else:
            material, version, evidence = import_text_material(
                session, display_name=display_name, kind=kind, content=content or ""
            )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    finally:
        if file is not None:
            file.file.close()

    return MaterialImportResponse(
        material=MaterialSummary.model_validate(material),
        version=MaterialVersionSummary.model_validate(version),
        evidence=[EvidenceResponse.model_validate(item) for item in evidence],
    )


@router.get("/material-versions/{version_id}/source")
def download_material_source(
    version_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    version = get_material_version(session, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该材料版本。")
    if version.source_blob is None or version.source_filename is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该材料版本由粘贴文本创建，没有原始文件。",
        )
    encoded_filename = quote(version.source_filename, safe="")
    return Response(
        content=version.source_blob,
        media_type=version.source_media_type or "application/octet-stream",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/materials", response_model=list[MaterialSummary])
def get_materials(session: Annotated[Session, Depends(get_session)]) -> list[MaterialSummary]:
    return [MaterialSummary.model_validate(item) for item in list_materials(session)]


@router.delete("/materials/{material_id}", response_model=ResourceDeletionResponse)
def remove_material(
    material_id: UUID,
    session: Annotated[Session, Depends(get_session)],
) -> ResourceDeletionResponse:
    try:
        result = delete_material(session, material_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResourceDeletionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ResourceDeletionResponse(
        resource_type=result.resource_type,
        resource_id=result.resource_id,
        deleted_counts=result.deleted_counts,
        invalidated_fact_ids=result.invalidated_fact_ids,
        invalidated_conversation_ids=result.invalidated_conversation_ids,
    )


@router.get("/evidence", response_model=list[EvidenceResponse])
def get_evidence(
    session: Annotated[Session, Depends(get_session)],
    material_version_id: UUID | None = None,
) -> list[EvidenceResponse]:
    return [
        EvidenceResponse.model_validate(item)
        for item in list_evidence(session, material_version_id=material_version_id)
    ]


@router.patch("/evidence/{evidence_id}", response_model=EvidenceResponse)
def update_evidence(
    evidence_id: UUID,
    update: EvidenceUpdate,
    session: Annotated[Session, Depends(get_session)],
) -> EvidenceResponse:
    evidence: Evidence | None = set_evidence_enabled(session, evidence_id, update.enabled)
    if evidence is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该证据片段。")
    return EvidenceResponse.model_validate(evidence)
