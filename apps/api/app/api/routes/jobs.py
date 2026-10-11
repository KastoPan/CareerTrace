from typing import Annotated
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException,status
from sqlalchemy.orm import Session
from app.api.deps import get_session
from app.schemas.jobs import JobCreate,JobResponse,JDVersionResponse,RequirementResponse,RequirementUpdate
from app.services.jobs import create_job,get_version,list_jobs,list_requirements,source_blocks,update_requirement,extract_version_requirements
from app.providers.moonshot import ProviderError
from app.schemas.deletions import ResourceDeletionResponse
from app.services.resource_deletion import ResourceDeletionConflictError, ResourceNotFoundError, delete_job
router=APIRouter()
@router.post('/job-descriptions',response_model=dict,status_code=status.HTTP_201_CREATED)
def create(payload:JobCreate,session:Annotated[Session,Depends(get_session)]):
    job,version=create_job(session,payload);return {'job':JobResponse.model_validate(job),'version':JDVersionResponse.model_validate(version),'source_blocks':source_blocks(version.raw_text)}
@router.get('/job-descriptions',response_model=list[JobResponse])
def list_all(session:Annotated[Session,Depends(get_session)]):return [JobResponse.model_validate(x) for x in list_jobs(session)]
@router.delete('/job-descriptions/{job_id}',response_model=ResourceDeletionResponse)
def remove(job_id:UUID,session:Annotated[Session,Depends(get_session)]):
    try:result=delete_job(session,job_id)
    except ResourceNotFoundError as exc:raise HTTPException(404,str(exc)) from exc
    except ResourceDeletionConflictError as exc:raise HTTPException(409,str(exc)) from exc
    return ResourceDeletionResponse(resource_type=result.resource_type,resource_id=result.resource_id,deleted_counts=result.deleted_counts,invalidated_fact_ids=result.invalidated_fact_ids,invalidated_conversation_ids=result.invalidated_conversation_ids)
@router.get('/job-description-versions/{version_id}',response_model=JDVersionResponse)
def version(version_id:UUID,session:Annotated[Session,Depends(get_session)]):
    item=get_version(session,version_id)
    if not item:raise HTTPException(404,'未找到该 JD 版本。')
    return JDVersionResponse.model_validate(item)
@router.get('/job-description-versions/{version_id}/source-blocks')
def blocks(version_id:UUID,session:Annotated[Session,Depends(get_session)]):
    item=get_version(session,version_id)
    if not item:raise HTTPException(404,'未找到该 JD 版本。')
    return source_blocks(item.raw_text)
@router.get('/job-description-versions/{version_id}/requirements',response_model=list[RequirementResponse])
def requirements(version_id:UUID,session:Annotated[Session,Depends(get_session)]):return [RequirementResponse.model_validate(x) for x in list_requirements(session,version_id)]
@router.post('/job-description-versions/{version_id}/requirement-extractions',response_model=list[RequirementResponse])
def extract(version_id:UUID,session:Annotated[Session,Depends(get_session)]):
    try: items=extract_version_requirements(session,version_id)
    except ProviderError as exc: raise HTTPException(502,exc.args[0]) from exc
    if items is None:raise HTTPException(404,'未找到该 JD 版本。')
    return [RequirementResponse.model_validate(x) for x in items]
@router.patch('/requirements/{requirement_id}',response_model=RequirementResponse)
def patch(requirement_id:UUID,payload:RequirementUpdate,session:Annotated[Session,Depends(get_session)]):
    try:item=update_requirement(session,requirement_id,payload)
    except RuntimeError as exc:raise HTTPException(409,'岗位要求已被更新，请刷新后重试。') from exc
    if not item:raise HTTPException(404,'未找到该岗位要求。')
    return RequirementResponse.model_validate(item)
