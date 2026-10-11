from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field
from app.db.models import CapabilityDimension, Explicitness, RequirementImportance, RequirementType, RequirementUserStatus

class JobCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    raw_text: str = Field(min_length=1, max_length=100000)
    company: str | None = None
    location: str | None = None
    source_url: str | None = None

class JobResponse(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: UUID; display_name: str; company: str|None; location: str|None; active_version_id: UUID|None; created_at: datetime

class JDVersionResponse(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: UUID; job_description_id: UUID; version_no: int; raw_text: str; created_at: datetime

class RequirementResponse(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id: UUID; jd_version_id: UUID; statement: str; requirement_type: RequirementType; importance: RequirementImportance; capability_dimension: CapabilityDimension; keywords: list; explicitness: Explicitness; locator_json: dict; user_status: RequirementUserStatus; revision: int

class RequirementUpdate(BaseModel):
    revision: int = Field(ge=1)
    statement: str | None = Field(default=None,min_length=1,max_length=2000)
    requirement_type: RequirementType | None = None
    importance: RequirementImportance | None = None
    capability_dimension: CapabilityDimension | None = None
    keywords: list[str] | None = None
    user_status: RequirementUserStatus | None = None
