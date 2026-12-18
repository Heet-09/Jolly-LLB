import json

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import NotFound
from app.db.session import get_db
from app.models import Conversation, User
from app.repositories import conversation_repo, message_repo
from app.schemas.chat import ChatRequest, ConversationOut, ConversationUpdate, MessageOut
from app.services import chat_service

router = APIRouter(tags=["chat"])


def _conversation_out(c: Conversation) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        title=c.title,
        pdf_names=[d.filename for d in c.documents],
        document_ids=[d.id for d in c.documents],
        created_at=c.created_at,
    )


def _owned_conversation(db: Session, conversation_id: int, user: User) -> Conversation:
    convo = conversation_repo.get_for_user(db, conversation_id, user.id)
    if not convo:
        raise NotFound("Conversation not found")
    return convo


@router.post("/ask")
def ask(body: ChatRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    turn = chat_service.prepare_turn(db, user, body.document_ids, body.question, body.conversation_id)
    return StreamingResponse(
        chat_service.stream_chat_turn(turn),
        media_type="text/plain",
        headers={
            "X-Conversation-Id": str(turn.conversation_id),
            # ASCII-escaped JSON: HTTP headers can't carry raw non-latin-1 filenames.
            "X-Sources": json.dumps(turn.sources, ensure_ascii=True, separators=(",", ":")),
        },
    )


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [_conversation_out(c) for c in conversation_repo.list_for_user(db, user.id)]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def rename_conversation(conversation_id: int, body: ConversationUpdate,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    convo = _owned_conversation(db, conversation_id, user)
    conversation_repo.set_title(db, convo, body.title)
    return _conversation_out(convo)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    conversation_repo.delete(db, _owned_conversation(db, conversation_id, user))
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def get_messages(conversation_id: int, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    _owned_conversation(db, conversation_id, user)
    return [
        MessageOut(role=m.role, content=m.content, sources=message_repo.parse_sources(m))
        for m in message_repo.list_for_conversation(db, conversation_id)
    ]
