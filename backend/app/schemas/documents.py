from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    status: str
    error: str | None = None
    created_at: datetime | None = None


class BulkDeleteRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class SkippedDocument(BaseModel):
    id: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: list[str]
    skipped: list[SkippedDocument]
