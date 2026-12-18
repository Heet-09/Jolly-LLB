from sqlalchemy.orm import Session

from app.models import Document
from app.models.conversation import conversation_documents


def create(db: Session, **fields) -> Document:
    doc = Document(**fields)
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def get(db: Session, document_id: str) -> Document | None:
    return db.get(Document, document_id)


def list_by_user(db: Session, user_id: int) -> list[Document]:
    return (
        db.query(Document)
        .filter(Document.user_id == user_id)
        .order_by(Document.created_at.desc(), Document.id)
        .all()
    )


def find_by_hash(db: Session, user_id: int, content_hash: str) -> Document | None:
    """An existing, non-failed upload of identical bytes by this user (failed ones may be retried)."""
    return (
        db.query(Document)
        .filter(
            Document.user_id == user_id,
            Document.content_hash == content_hash,
            Document.status != "failed",
        )
        .first()
    )


def get_many_for_user(db: Session, user_id: int, ids: list[str]) -> list[Document]:
    return (
        db.query(Document)
        .filter(Document.user_id == user_id, Document.id.in_(ids))
        .all()
    )


def set_status(db: Session, doc: Document, status: str, error: str | None = None) -> None:
    doc.status = status
    doc.error = error
    db.commit()


def delete(db: Session, doc: Document) -> None:
    """Remove the document and its links to conversations (chats and messages stay)."""
    db.execute(
        conversation_documents.delete().where(conversation_documents.c.document_id == doc.id)
    )
    db.delete(doc)
    db.commit()
