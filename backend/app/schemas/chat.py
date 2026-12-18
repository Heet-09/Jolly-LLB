from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=3)
    question: str = Field(min_length=1)
    conversation_id: int | None = None

    @field_validator("question")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("question must not be blank")
        return v

    @field_validator("document_ids")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class ConversationOut(BaseModel):
    id: int
    title: str | None = None
    pdf_names: list[str]
    document_ids: list[str]
    created_at: datetime | None


class SourceOut(BaseModel):
    document: str
    page: int | None = None


class MessageOut(BaseModel):
    role: str
    content: str
    sources: list[SourceOut] = []


class ConversationUpdate(BaseModel):
    title: str = Field(max_length=255)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str) -> str:
        return v.strip()  # blank means "clear the custom title"
