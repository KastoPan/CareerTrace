from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel


def to_jsonable(value):
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, (UUID, datetime, date)):
        return str(value)
    return value
