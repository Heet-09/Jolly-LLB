from sqlalchemy import BigInteger, Column, DateTime, Enum, ForeignKey, Text
from sqlalchemy.sql import func

from app.db.session import Base, BigIntPK


class Message(Base):
    __tablename__ = "messages"

    id = Column(BigIntPK, primary_key=True, autoincrement=True)
    conversation_id = Column(BigInteger, ForeignKey("conversations.id"), index=True)
    role = Column(Enum("system", "user", "assistant", name="message_role"))
    content = Column(Text)
    sources = Column(Text, nullable=True)  # JSON list of {"document", "page"} for assistant answers
    created_at = Column(DateTime, server_default=func.now())
