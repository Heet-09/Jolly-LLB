import os
import time
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.errors import BadRequest, NotFound
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models import ChatEvent, User
from app.models import document as doc_states
from app.repositories import conversation_repo, document_repo, message_repo
from app.services import generation, retrieval

logger = get_logger(__name__)

MAX_SOURCES = 8


def get_history(db: Session, conversation_id: int) -> list[dict]:
    rows = message_repo.last_n(db, conversation_id, get_settings().history_limit)
    return [{"role": m.role, "content": m.content} for m in rows]


@dataclass
class Turn:
    conversation_id: int
    question: str
    context_docs: list
    sources: list[dict]
    history: list[dict]
    summary: str | None
    user_id: int | None = None
    n_docs: int = 0
    retrieval_ms: float = 0.0


TITLE_MAX = 60


def make_title(question: str) -> str:
    q = " ".join(question.split())
    return q if len(q) <= TITLE_MAX else q[: TITLE_MAX - 1].rstrip() + "…"


def build_sources(context_docs, documents) -> list[dict]:
    """Which document/page each retrieved chunk came from, de-duplicated. The loader
    records the stored file path as `source` (named after the document id) and a
    0-based `page`."""
    names = {d.id: d.filename for d in documents}
    seen, out = set(), []
    for chunk in context_docs:
        meta = getattr(chunk, "metadata", None) or {}
        stem = os.path.splitext(os.path.basename(str(meta.get("source", "")).replace("\\", "/")))[0]
        name = names.get(stem)
        if not name:
            continue
        page = meta.get("page")
        page = page + 1 if isinstance(page, int) else None
        if (name, page) in seen:
            continue
        seen.add((name, page))
        out.append({"document": name, "page": page})
    out.sort(key=lambda s: (s["document"], s["page"] or 0))
    return out[:MAX_SOURCES]


def prepare_turn(db: Session, user: User, document_ids: list[str],
                 question: str, conversation_id: int | None) -> Turn:
    """Validate ownership, resolve the conversation, retrieve context, snapshot history
    and store the user message. Retrieval happens here (before streaming starts) so a
    failure is a normal error response and the sources can go out in a response header."""
    convo = None
    if conversation_id:
        convo = conversation_repo.get_for_user(db, conversation_id, user.id)
        if not convo:
            raise NotFound("Conversation not found")
        docs = list(convo.documents)
    else:
        docs = document_repo.get_many_for_user(db, user.id, document_ids)
        if len(docs) != len(set(document_ids)):
            raise NotFound("Document not found")

    not_ready = [d.filename for d in docs if d.status != doc_states.READY]
    if not_ready:
        raise BadRequest(f"Document not ready yet: {', '.join(not_ready)}")

    t0 = time.perf_counter()
    try:
        context_docs = retrieval.retrieve([d.collection_name for d in docs], question)
    except Exception as e:
        record_event(user_id=user.id, conversation_id=conversation_id, question=question,
                     status="error", error=f"retrieval: {type(e).__name__}: {e}",
                     n_docs=len(docs), retrieval_ms=(time.perf_counter() - t0) * 1000)
        raise
    retrieval_ms = (time.perf_counter() - t0) * 1000

    # Only create a conversation once retrieval worked, so a failure leaves no empty chat behind.
    if convo is None:
        convo = conversation_repo.get_or_create(db, user.id, docs)

    # History is read BEFORE saving the new question, so it isn't sent twice.
    history = get_history(db, convo.id)
    summary_row = conversation_repo.get_summary(db, convo.id)
    message_repo.add(db, convo.id, "user", question)
    if not convo.title:
        conversation_repo.set_title(db, convo, make_title(question))

    return Turn(
        conversation_id=convo.id,
        question=question,
        context_docs=context_docs,
        sources=build_sources(context_docs, docs),
        history=history,
        summary=summary_row.summary if summary_row else None,
        user_id=user.id,
        n_docs=len(docs),
        retrieval_ms=retrieval_ms,
    )


def stream_chat_turn(turn: Turn):
    """Generator behind the streaming response. Owns its own DB session because the
    request-scoped one may be closed by the time streaming finishes."""
    full_answer = ""
    usage: dict = {}
    error = None
    start = time.perf_counter()
    ttft = None
    try:
        messages = generation.build_messages(turn.context_docs, turn.summary, turn.history, turn.question)
        for chunk in generation.stream_answer(messages, usage):
            if ttft is None:
                ttft = (time.perf_counter() - start) * 1000
            full_answer += chunk
            yield chunk
    except BaseException as e:  # includes GeneratorExit (client disconnect) - recorded as error
        error = f"{type(e).__name__}: {e}"
        if not isinstance(e, GeneratorExit):
            logger.exception("Streaming failed for conversation %s", turn.conversation_id)
        raise
    finally:
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        estimated = not (prompt_tokens or completion_tokens)
        if estimated:  # ~4 chars/token fallback when the provider reports no usage
            prompt_tokens = sum(len(m.content) for m in messages) // 4 if "messages" in locals() else 0
            completion_tokens = len(full_answer) // 4
        record_event(
            user_id=turn.user_id, conversation_id=turn.conversation_id, question=turn.question,
            status="error" if error and not full_answer.strip() else ("ok" if full_answer.strip() else "empty"),
            error=error, answer_chars=len(full_answer), n_docs=turn.n_docs,
            n_chunks=len(turn.context_docs), n_sources=len(turn.sources),
            context_chars=min(sum(len(d.page_content) for d in turn.context_docs),
                              get_settings().max_context_chars),
            retrieval_ms=turn.retrieval_ms, ttft_ms=ttft,
            total_ms=turn.retrieval_ms + (time.perf_counter() - start) * 1000,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            tokens_estimated=estimated,
        )
        if full_answer.strip():
            db = SessionLocal()
            try:
                message_repo.add(db, turn.conversation_id, "assistant", full_answer, turn.sources)
                maybe_update_summary(db, turn.conversation_id)
            except Exception:
                logger.exception("Post-answer bookkeeping failed")
            finally:
                db.close()


def record_event(*, question: str, **fields) -> None:
    """Best-effort observability write; must never break a chat turn."""
    db = SessionLocal()
    try:
        db.add(ChatEvent(model=get_settings().llm_model, question=question[:500],
                         question_chars=len(question), **fields))
        db.commit()
    except Exception:
        logger.exception("Failed to record chat event")
    finally:
        db.close()


def maybe_update_summary(db: Session, conversation_id: int) -> None:
    """Fold messages not yet summarized into the running summary once enough pile up."""
    existing = conversation_repo.get_summary(db, conversation_id)
    since = existing.last_message_id if existing else 0
    new = message_repo.after(db, conversation_id, since)
    if len(new) < get_settings().summary_threshold:
        return
    text = generation.summarize(
        existing.summary if existing else None,
        [{"role": m.role, "content": m.content} for m in new],
    )
    conversation_repo.save_summary(db, conversation_id, text, new[-1].id)
