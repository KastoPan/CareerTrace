from uuid import UUID

from pydantic import BaseModel, Field


class ResourceDeletionResponse(BaseModel):
    resource_type: str
    resource_id: UUID
    deleted_counts: dict[str, int] = Field(default_factory=dict)
    invalidated_fact_ids: list[UUID] = Field(default_factory=list)
    invalidated_conversation_ids: list[UUID] = Field(default_factory=list)

