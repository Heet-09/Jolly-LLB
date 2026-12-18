"""Admin / observability API. Every route requires an admin user."""
import os
import platform
import sys
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.api.deps import is_admin, require_admin
from app.config import get_settings
from app.core import metrics
from app.db.session import get_db
from app.models import ChatEvent, Conversation, Document, Message, User
from app.models import document as doc_states

router = APIRouter(prefix="/admin/api", tags=["admin"], dependencies=[Depends(require_admin)])


def _since(hours: int) -> datetime:
    return datetime.utcnow() - timedelta(hours=hours)


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return round(s[min(len(s) - 1, int(len(s) * p))], 1)


@router.get("/me")
def me(user: User = Depends(require_admin)):
    return {"username": user.username, "is_admin": is_admin(user)}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    day = _since(24)
    doc_by_status = dict(db.query(Document.status, func.count()).group_by(Document.status).all())
    return {
        "users": db.query(func.count(User.id)).scalar(),
        "new_users_24h": db.query(func.count(User.id)).filter(User.created_at >= day).scalar(),
        "conversations": db.query(func.count(Conversation.id)).scalar(),
        "messages": db.query(func.count(Message.id)).scalar(),
        "documents": sum(doc_by_status.values()),
        "documents_by_status": doc_by_status,
        "storage_bytes": db.query(func.coalesce(func.sum(Document.size), 0)).scalar(),
        "questions_24h": db.query(func.count(ChatEvent.id)).filter(ChatEvent.created_at >= day).scalar(),
        "active_users_24h": db.query(func.count(func.distinct(ChatEvent.user_id)))
        .filter(ChatEvent.created_at >= day).scalar(),
        "errors_24h": db.query(func.count(ChatEvent.id))
        .filter(ChatEvent.created_at >= day, ChatEvent.status == "error").scalar(),
    }


@router.get("/ai")
def ai_metrics(hours: int = Query(24, ge=1, le=24 * 30), db: Session = Depends(get_db)):
    """LLM + RAG quality/cost/latency over the window."""
    rows = db.query(ChatEvent).filter(ChatEvent.created_at >= _since(hours)).all()
    n = len(rows)
    by_status = {"ok": 0, "empty": 0, "error": 0}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    ok = [r for r in rows if r.status == "ok"]
    totals = [r.total_ms for r in ok]
    ttfts = [r.ttft_ms for r in ok if r.ttft_ms is not None]
    retr = [r.retrieval_ms for r in rows if r.retrieval_ms]
    no_ctx = sum(1 for r in rows if r.status != "error" and not r.n_chunks)
    # Hourly (or daily for long windows) buckets for charts.
    bucket_fmt = "%Y-%m-%d %H:00" if hours <= 72 else "%Y-%m-%d"
    buckets: dict[str, dict] = {}
    for r in rows:
        if not r.created_at:
            continue
        b = buckets.setdefault(r.created_at.strftime(bucket_fmt), {
            "t": r.created_at.strftime(bucket_fmt), "questions": 0, "errors": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "lat": []})
        b["questions"] += 1
        b["errors"] += r.status == "error"
        b["prompt_tokens"] += r.prompt_tokens or 0
        b["completion_tokens"] += r.completion_tokens or 0
        if r.status == "ok":
            b["lat"].append(r.total_ms or 0)
    series = []
    for k in sorted(buckets):
        b = buckets[k]
        lat = b.pop("lat")
        b["p50_ms"], b["p95_ms"] = _pct(lat, 0.5), _pct(lat, 0.95)
        series.append(b)
    top_users = (
        db.query(User.username, func.count(ChatEvent.id), func.sum(ChatEvent.prompt_tokens + ChatEvent.completion_tokens))
        .join(ChatEvent, ChatEvent.user_id == User.id)
        .filter(ChatEvent.created_at >= _since(hours))
        .group_by(User.username).order_by(func.count(ChatEvent.id).desc()).limit(8).all()
    )
    prompt_t = sum(r.prompt_tokens or 0 for r in rows)
    comp_t = sum(r.completion_tokens or 0 for r in rows)
    s = get_settings()
    return {
        "window_hours": hours,
        "model": s.llm_model,
        "questions": n,
        "by_status": by_status,
        "error_rate": round(by_status["error"] / n, 4) if n else 0,
        "no_context_rate": round(no_ctx / n, 4) if n else 0,  # retrieval returned nothing
        "latency_ms": {"p50": _pct(totals, 0.5), "p95": _pct(totals, 0.95), "p99": _pct(totals, 0.99)},
        "ttft_ms": {"p50": _pct(ttfts, 0.5), "p95": _pct(ttfts, 0.95)},
        "retrieval_ms": {"p50": _pct(retr, 0.5), "p95": _pct(retr, 0.95)},
        "tokens": {
            "prompt": prompt_t, "completion": comp_t,
            "avg_per_question": round((prompt_t + comp_t) / n) if n else 0,
            "estimated_share": round(sum(1 for r in rows if r.tokens_estimated) / n, 2) if n else 0,
        },
        "retrieval": {
            "avg_chunks": round(sum(r.n_chunks or 0 for r in rows) / n, 2) if n else 0,
            "avg_context_chars": round(sum(r.context_chars or 0 for r in rows) / n) if n else 0,
            "context_limit_chars": s.max_context_chars,
            "avg_sources": round(sum(r.n_sources or 0 for r in rows) / n, 2) if n else 0,
        },
        "avg_answer_chars": round(sum(r.answer_chars or 0 for r in ok) / len(ok)) if ok else 0,
        "series": series,
        "top_users": [{"username": u, "questions": c, "tokens": int(t or 0)} for u, c, t in top_users],
        "config": {
            "llm_model": s.llm_model, "temperature": s.llm_temperature,
            "embedding_model": s.embedding_model, "reranker_model": s.reranker_model,
            "k_dense": s.k_dense, "k_sparse": s.k_sparse, "rerank_top_n": s.rerank_top_n,
            "chunk_size": s.chunk_size, "chunk_overlap": s.chunk_overlap,
            "history_limit": s.history_limit, "summary_threshold": s.summary_threshold,
        },
    }


@router.get("/events")
def events(status: str | None = None, limit: int = Query(50, ge=1, le=200),
           db: Session = Depends(get_db)):
    q = db.query(ChatEvent, User.username).outerjoin(User, User.id == ChatEvent.user_id)
    if status:
        q = q.filter(ChatEvent.status == status)
    return [
        {
            "id": e.id, "at": e.created_at.isoformat() if e.created_at else None,
            "user": u, "conversation_id": e.conversation_id, "status": e.status,
            "error": e.error, "question": e.question, "answer_chars": e.answer_chars,
            "n_chunks": e.n_chunks, "n_sources": e.n_sources,
            "retrieval_ms": round(e.retrieval_ms or 0), "ttft_ms": round(e.ttft_ms) if e.ttft_ms else None,
            "total_ms": round(e.total_ms or 0),
            "tokens": (e.prompt_tokens or 0) + (e.completion_tokens or 0),
        }
        for e, u in q.order_by(ChatEvent.id.desc()).limit(limit).all()
    ]


@router.get("/ingestion")
def ingestion_status(db: Session = Depends(get_db)):
    failed = (db.query(Document, User.username).outerjoin(User, User.id == Document.user_id)
              .filter(Document.status == doc_states.FAILED)
              .order_by(Document.created_at.desc()).limit(20).all())
    stuck_cutoff = datetime.utcnow() - timedelta(minutes=15)
    stuck = (db.query(func.count(Document.id))
             .filter(Document.status.in_([doc_states.PENDING, doc_states.PROCESSING]),
                     Document.created_at < stuck_cutoff).scalar())
    recent = db.query(Document, User.username).outerjoin(User, User.id == Document.user_id) \
        .order_by(Document.created_at.desc()).limit(15).all()

    def row(d, u):
        return {"id": d.id, "filename": d.filename, "user": u, "status": d.status, "size": d.size,
                "error": d.error, "created_at": d.created_at.isoformat() if d.created_at else None}

    return {"stuck": stuck, "failed": [row(*r) for r in failed], "recent": [row(*r) for r in recent]}


@router.get("/users")
def users(db: Session = Depends(get_db)):
    convs = dict(db.query(Conversation.user_id, func.count()).group_by(Conversation.user_id).all())
    docs = {uid: (c, s) for uid, c, s in db.query(
        Document.user_id, func.count(), func.coalesce(func.sum(Document.size), 0)).group_by(Document.user_id)}
    qs = {uid: (c, t, last) for uid, c, t, last in db.query(
        ChatEvent.user_id, func.count(),
        func.coalesce(func.sum(ChatEvent.prompt_tokens + ChatEvent.completion_tokens), 0),
        func.max(ChatEvent.created_at)).group_by(ChatEvent.user_id)}
    admins = set(get_settings().admin_usernames)
    out = []
    for u in db.query(User).order_by(User.id.desc()).limit(200):
        q = qs.get(u.id, (0, 0, None))
        out.append({
            "id": u.id, "username": u.username, "is_admin": bool(u.is_admin) or u.username in admins,
            "created_at": u.created_at.isoformat() if u.created_at else None,
            "conversations": convs.get(u.id, 0), "documents": docs.get(u.id, (0, 0))[0],
            "storage_bytes": int(docs.get(u.id, (0, 0))[1]), "questions": q[0], "tokens": int(q[1] or 0),
            "last_active": q[2].isoformat() if q[2] else None,
        })
    return out


@router.get("/system")
def system(db: Session = Depends(get_db)):
    s = get_settings()
    checks: dict[str, dict] = {}
    import time

    def timed(name, fn):
        t = time.perf_counter()
        try:
            detail = fn()
            checks[name] = {"ok": True, "ms": round((time.perf_counter() - t) * 1000, 1), "detail": detail}
        except Exception as e:
            checks[name] = {"ok": False, "ms": round((time.perf_counter() - t) * 1000, 1),
                            "detail": f"{type(e).__name__}: {e}"[:200]}

    timed("database", lambda: db.execute(text("SELECT 1")) and db.bind.dialect.name)

    def chroma():
        from app.providers.vector_store import get_chroma_client
        c = get_chroma_client()
        c.heartbeat()
        return f"{len(c.list_collections())} collections"
    timed("chroma", chroma)

    def llm():
        return "API key configured" if s.groq_api_key else _raise("GROQ_API_KEY not set")
    timed("llm_config", llm)

    proc: dict = {"python": sys.version.split()[0], "platform": platform.platform(), "pid": os.getpid()}
    try:
        import psutil
        p = psutil.Process()
        proc.update(rss_mb=round(p.memory_info().rss / 1e6), cpu_percent=p.cpu_percent(interval=None),
                    threads=p.num_threads())
    except ImportError:
        pass
    return {
        "env": s.app_env, "storage_backend": s.storage_backend, "checks": checks, "process": proc,
        "http": metrics.snapshot(),
    }


def _raise(msg: str):
    raise RuntimeError(msg)


@router.post("/users/{user_id}/admin")
def set_admin(user_id: int, value: bool = True, admin: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    from app.core.errors import BadRequest, NotFound
    u = db.get(User, user_id)
    if not u:
        raise NotFound("User not found")
    if u.id == admin.id and not value:
        raise BadRequest("You cannot remove your own admin access")
    u.is_admin = value
    db.commit()
    return {"id": u.id, "is_admin": u.is_admin}
