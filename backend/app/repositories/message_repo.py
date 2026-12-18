import json

from sqlalchemy.orm import Session

from app.models import Message


def add(db: Session, conversation_id: int, role: str, content: str,
        sources: list[dict] | None = None) -> Message:
    msg = Message(
        conversation_id=conversation_id, role=role, content=content,
        sources=json.dumps(sources) if sources else None,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def last_n(db: Session, conversation_id: int, n: int) -> list[Message]:
    rows = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(n)
        .all()
    )
    rows.reverse()
    return rows


def list_for_conversation(db: Session, conversation_id: int) -> list[Message]:
    return (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.id)
        .all()
    )


def after(db: Session, conversation_id: int, message_id: int) -> list[Message]:
    return (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id, Message.id > message_id)
        .order_by(Message.id)
        .all()
    )


def parse_sources(msg: Message) -> list[dict]:
    if not msg.sources:
        return []
    try:
        data = json.loads(msg.sources)
    except ValueError:
        return []
    return data if isinstance(data, list) else []
