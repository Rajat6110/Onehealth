from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Paginated(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int


class Message(BaseModel):
    message: str


__all__ = ["ORM", "Paginated", "Message", "UUID", "datetime"]
