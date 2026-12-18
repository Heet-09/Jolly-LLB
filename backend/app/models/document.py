from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.sql import func

from app.db.session import Base

PENDING, PROCESSING, READY, FAILED = "pending", "processing", "ready", "failed"


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True)  # uuid4
    user_id = Column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(Text, nullable=False)
    stored_path = Column(Text, nullable=False)
    collection_name = Column(String(128), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    content_hash = Column(String(64), nullable=True, index=True)  # sha256 of the file bytes
    status = Column(String(16), nullable=False, default=PENDING)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
