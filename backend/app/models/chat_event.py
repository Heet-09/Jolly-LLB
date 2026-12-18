from sqlalchemy import BigInteger, Boolean, Column, DateTime, Float, Integer, String, Text
from sqlalchemy.sql import func

from app.db.session import Base, BigIntPK


class ChatEvent(Base):
    """One row per question answered (or failed): the AI-observability record."""
    __tablename__ = "chat_events"

    id = Column(BigIntPK, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, server_default=func.now(), index=True)
    user_id = Column(BigInteger, nullable=True, index=True)
    conversation_id = Column(BigInteger, nullable=True, index=True)
    model = Column(String(128))
    status = Column(String(16), index=True)  # ok | empty | error
    error = Column(Text, nullable=True)
    question = Column(Text)                  # truncated
    question_chars = Column(Integer, default=0)
    answer_chars = Column(Integer, default=0)
    n_docs = Column(Integer, default=0)
    n_chunks = Column(Integer, default=0)    # chunks fed to the LLM after rerank
    context_chars = Column(Integer, default=0)
    n_sources = Column(Integer, default=0)
    retrieval_ms = Column(Float, default=0)
    ttft_ms = Column(Float, nullable=True)   # time to first token (from LLM call start)
    total_ms = Column(Float, default=0)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    tokens_estimated = Column(Boolean, default=True)
