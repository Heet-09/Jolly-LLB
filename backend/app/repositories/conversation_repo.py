from sqlalchemy.orm import Session, selectinload

from app.models import Conversation, ConversationSummary, Document, Message


def get_for_user(db: Session, conversation_id: int, user_id: int) -> Conversation | None:
    return (
        db.query(Conversation)
        .filter(Conversation.id == conversation_id, Conversation.user_id == user_id)
        .first()
    )


def list_for_user(db: Session, user_id: int) -> list[Conversation]:
    return (
        db.query(Conversation)
        .options(selectinload(Conversation.documents))
        .filter(Conversation.user_id == user_id, Conversation.is_archived == False)  # noqa: E712
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .all()
    )


def get_or_create(db: Session, user_id: int, documents: list[Document]) -> Conversation:
    wanted = {d.id for d in documents}
    for convo in list_for_user(db, user_id):
        if {d.id for d in convo.documents} == wanted:
            return convo
    convo = Conversation(user_id=user_id, documents=list(documents))
    db.add(convo)
    db.commit()
    db.refresh(convo)
    return convo


def set_title(db: Session, convo: Conversation, title: str | None) -> None:
    convo.title = title or None
    db.commit()


def delete(db: Session, convo: Conversation) -> None:
    """Remove the conversation and everything that hangs off it (the document
    association rows are cleared by the ORM; the documents themselves are kept)."""
    db.query(Message).filter(Message.conversation_id == convo.id).delete(synchronize_session=False)
    db.query(ConversationSummary).filter(
        ConversationSummary.conversation_id == convo.id
    ).delete(synchronize_session=False)
    db.delete(convo)
    db.commit()


def get_summary(db: Session, conversation_id: int) -> ConversationSummary | None:
    return db.get(ConversationSummary, conversation_id)


def save_summary(db: Session, conversation_id: int, summary: str, last_message_id: int) -> None:
    row = db.get(ConversationSummary, conversation_id)
    if row:
        row.summary = summary
        row.last_message_id = last_message_id
    else:
        db.add(ConversationSummary(
            conversation_id=conversation_id, summary=summary, last_message_id=last_message_id
        ))
    db.commit()
