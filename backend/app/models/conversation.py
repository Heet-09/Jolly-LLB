from sqlalchemy import (
    BigInteger, Boolean, Column, DateTime, ForeignKey, String, Table, Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db.session import Base, BigIntPK

conversation_documents = Table(
    "conversation_documents",
    Base.metadata,
    Column("conversation_id", BigInteger, ForeignKey("conversations.id"), primary_key=True),
    Column("document_id", String(36), ForeignKey("documents.id"), primary_key=True),
)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(BigIntPK, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(255), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    is_archived = Column(Boolean, default=False)

    user = relationship("User", back_populates="conversations")
    documents = relationship("Document", secondary=conversation_documents)


class ConversationSummary(Base):
    __tablename__ = "conversation_summaries"

    conversation_id = Column(BigInteger, ForeignKey("conversations.id"), primary_key=True)
    summary = Column(Text, nullable=False)
    last_message_id = Column(BigInteger, nullable=False, default=0)  # summarized up to here
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
