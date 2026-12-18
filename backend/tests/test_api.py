from tests.conftest import PDF, signup, upload


def test_signup_login_flow(client):
    signup(client)
    assert client.post("/auth/signup", json={"username": "alice", "password": "x"}).status_code == 409
    ok = client.post("/auth/login", json={"username": "alice", "password": "pw"})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad_pw = client.post("/auth/login", json={"username": "alice", "password": "nope"})
    no_user = client.post("/auth/login", json={"username": "ghost", "password": "nope"})
    assert bad_pw.status_code == no_user.status_code == 401
    assert bad_pw.json() == no_user.json()  # no username enumeration


def test_passwords_not_stored_in_plaintext(client):
    from app.db.session import SessionLocal
    from app.models import User

    signup(client)
    with SessionLocal() as db:
        assert db.query(User).one().password != "pw"


def test_protected_routes_require_bearer_token(client):
    for method, path in [("get", "/documents"), ("get", "/conversations"), ("post", "/upload")]:
        assert getattr(client, method)(path).status_code == 401
    assert client.get("/documents", headers={"X-User-Id": "1"}).status_code == 401
    assert client.get("/documents", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_upload_is_async_and_becomes_ready(client, auth):
    r = upload(client, auth, "../../evil name.pdf")
    assert r.status_code == 202
    body = r.json()
    assert body["filename"] == "evil name.pdf"  # path stripped
    docs = client.get("/documents", headers=auth).json()
    assert [d["status"] for d in docs] == ["ready"]  # TestClient runs the background task


def test_upload_rejects_non_pdf(client, auth):
    assert upload(client, auth, "a.txt").status_code == 400
    assert upload(client, auth, "a.pdf", b"not a pdf").status_code == 400


def test_documents_are_per_user(client, auth):
    upload(client, auth)
    other = signup(client, "bob")
    assert client.get("/documents", headers=other).json() == []


def test_ask_streams_and_persists(client, auth):
    doc_id = upload(client, auth).json()["id"]
    r = client.post("/ask", headers=auth, json={"document_ids": [doc_id], "question": "hi?"})
    assert r.status_code == 200 and r.text == "Hello world"
    cid = r.headers["X-Conversation-Id"]
    msgs = client.get(f"/conversations/{cid}/messages", headers=auth).json()
    assert msgs == [
        {"role": "user", "content": "hi?", "sources": []},
        {"role": "assistant", "content": "Hello world", "sources": []},
    ]
    convos = client.get("/conversations", headers=auth).json()
    assert convos[0]["pdf_names"] == ["a.pdf"] and convos[0]["document_ids"] == [doc_id]

    # Same documents -> same conversation
    r2 = client.post("/ask", headers=auth, json={"document_ids": [doc_id], "question": "again"})
    assert r2.headers["X-Conversation-Id"] == cid


def test_ask_validation(client, auth):
    doc_id = upload(client, auth).json()["id"]
    assert client.post("/ask", headers=auth, json={"document_ids": [], "question": "q"}).status_code == 422
    four = [doc_id, "b", "c", "d"]
    assert client.post("/ask", headers=auth, json={"document_ids": four, "question": "q"}).status_code == 422
    assert client.post("/ask", headers=auth, json={"document_ids": [doc_id], "question": "  "}).status_code == 422


def test_cannot_ask_about_or_read_other_users_data(client, auth):
    doc_id = upload(client, auth).json()["id"]
    cid = client.post("/ask", headers=auth, json={"document_ids": [doc_id], "question": "q"}).headers["X-Conversation-Id"]

    bob = signup(client, "bob")
    steal_doc = client.post("/ask", headers=bob, json={"document_ids": [doc_id], "question": "q"})
    assert steal_doc.status_code == 404
    steal_convo = client.post("/ask", headers=bob, json={"document_ids": [doc_id], "question": "q", "conversation_id": int(cid)})
    assert steal_convo.status_code == 404
    assert client.get(f"/conversations/{cid}/messages", headers=bob).status_code == 404


def test_ask_rejects_unready_document(client, auth, monkeypatch):
    from app.services import ingestion
    monkeypatch.setattr(ingestion, "load_pdf", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    doc = upload(client, auth).json()
    assert client.get("/documents", headers=auth).json()[0]["status"] == "failed"
    r = client.post("/ask", headers=auth, json={"document_ids": [doc["id"]], "question": "q"})
    assert r.status_code == 400


def test_summary_updates_after_threshold(client, auth, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "summary_threshold", 4)
    from app.db.session import SessionLocal
    from app.repositories import conversation_repo

    doc_id = upload(client, auth).json()["id"]
    cid = None
    for _ in range(2):
        r = client.post("/ask", headers=auth, json={"document_ids": [doc_id], "question": "q"})
        cid = int(r.headers["X-Conversation-Id"])
    with SessionLocal() as db:
        s = conversation_repo.get_summary(db, cid)
        assert s and s.summary == "summary" and s.last_message_id == 4


def _ask(client, auth, doc_id, question="q", cid=None):
    body = {"document_ids": [doc_id], "question": question}
    if cid:
        body["conversation_id"] = cid
    return client.post("/ask", headers=auth, json=body)


def test_conversation_title_defaults_to_first_question(client, auth):
    doc_id = upload(client, auth).json()["id"]
    _ask(client, auth, doc_id, "What is the notice period?")
    _ask(client, auth, doc_id, "And the penalty?")
    convos = client.get("/conversations", headers=auth).json()
    assert len(convos) == 1 and convos[0]["title"] == "What is the notice period?"


def test_long_title_is_truncated(client, auth):
    doc_id = upload(client, auth).json()["id"]
    _ask(client, auth, doc_id, "word " * 40)
    title = client.get("/conversations", headers=auth).json()[0]["title"]
    assert len(title) <= 60 and title.endswith("…")


def test_rename_conversation(client, auth):
    doc_id = upload(client, auth).json()["id"]
    cid = int(_ask(client, auth, doc_id, "first").headers["X-Conversation-Id"])

    r = client.patch(f"/conversations/{cid}", headers=auth, json={"title": "  Lease review  "})
    assert r.status_code == 200 and r.json()["title"] == "Lease review"
    assert client.get("/conversations", headers=auth).json()[0]["title"] == "Lease review"

    # blank clears the custom title
    r = client.patch(f"/conversations/{cid}", headers=auth, json={"title": "   "})
    assert r.status_code == 200 and r.json()["title"] is None

    assert client.patch(f"/conversations/{cid}", headers=auth, json={"title": "x" * 300}).status_code == 422


def test_delete_conversation_removes_it_and_its_messages(client, auth):
    from app.db.session import SessionLocal
    from app.models import Message

    doc_id = upload(client, auth).json()["id"]
    cid = int(_ask(client, auth, doc_id).headers["X-Conversation-Id"])

    assert client.delete(f"/conversations/{cid}", headers=auth).status_code == 204
    assert client.get("/conversations", headers=auth).json() == []
    assert client.get(f"/conversations/{cid}/messages", headers=auth).status_code == 404
    with SessionLocal() as db:
        assert db.query(Message).filter(Message.conversation_id == cid).count() == 0
    # the document survives, and asking again starts a fresh conversation
    assert len(client.get("/documents", headers=auth).json()) == 1
    _ask(client, auth, doc_id)
    fresh = client.get("/conversations", headers=auth).json()
    assert len(fresh) == 1
    assert len(client.get(f"/conversations/{fresh[0]['id']}/messages", headers=auth).json()) == 2


def test_cannot_rename_or_delete_other_users_conversation(client, auth):
    doc_id = upload(client, auth).json()["id"]
    cid = int(_ask(client, auth, doc_id).headers["X-Conversation-Id"])
    bob = signup(client, "bob")
    assert client.patch(f"/conversations/{cid}", headers=bob, json={"title": "x"}).status_code == 404
    assert client.delete(f"/conversations/{cid}", headers=bob).status_code == 404
    assert len(client.get("/conversations", headers=auth).json()) == 1


def test_sources_are_sent_and_persisted(client, auth, monkeypatch):
    import json

    from langchain_core.documents import Document

    from app.services import retrieval

    doc_id = upload(client, auth, name="Lease é.pdf").json()["id"]
    chunks = [
        Document(page_content="a", metadata={"source": f"uploads/{doc_id}.pdf", "page": 2}),
        Document(page_content="b", metadata={"source": f"C:\\up\\{doc_id}.pdf", "page": 2}),  # dup page
        Document(page_content="c", metadata={"source": f"uploads/{doc_id}.pdf", "page": 0}),
        Document(page_content="d", metadata={"source": "uploads/unknown.pdf", "page": 1}),     # not ours
    ]
    monkeypatch.setattr(retrieval, "retrieve", lambda cols, q: chunks)

    r = _ask(client, auth, doc_id)
    expected = [{"document": "Lease é.pdf", "page": 1}, {"document": "Lease é.pdf", "page": 3}]
    assert json.loads(r.headers["X-Sources"]) == expected

    msgs = client.get(f"/conversations/{r.headers['X-Conversation-Id']}/messages", headers=auth).json()
    assert msgs[0]["sources"] == [] and msgs[1]["sources"] == expected


def test_retrieval_failure_is_a_clean_error_and_stores_nothing(auth, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import retrieval

    def boom(cols, q):
        raise RuntimeError("vector store down")

    monkeypatch.setattr(retrieval, "retrieve", boom)
    with TestClient(app, raise_server_exceptions=False) as client:
        doc_id = upload(client, auth).json()["id"]
        r = _ask(client, auth, doc_id)
        assert r.status_code == 500 and r.json() == {"detail": "Internal server error"}
        assert client.get("/conversations", headers=auth).json() == []  # no empty chat left behind


def test_ensure_columns_upgrades_old_schema():
    from sqlalchemy import create_engine, inspect, text

    from app.db import session

    old = create_engine("sqlite://")
    with old.begin() as c:
        c.execute(text("CREATE TABLE conversations (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE messages (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE documents (id VARCHAR(36) PRIMARY KEY)"))
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
    original = session.engine
    session.engine = old
    try:
        session.ensure_columns()
        session.ensure_columns()  # idempotent
    finally:
        session.engine = original
    insp = inspect(old)
    assert "title" in {c["name"] for c in insp.get_columns("conversations")}
    assert "sources" in {c["name"] for c in insp.get_columns("messages")}
    assert "content_hash" in {c["name"] for c in insp.get_columns("documents")}
    assert "is_admin" in {c["name"] for c in insp.get_columns("users")}


def test_delete_document_removes_row_file_and_vectors(client, auth, monkeypatch):
    from app.providers.file_store import get_file_store
    from app.services import ingestion

    dropped = []
    monkeypatch.setattr(ingestion, "delete_collection", dropped.append)
    doc = upload(client, auth).json()
    key = f"{doc['id']}.pdf"
    with get_file_store().local_copy(key) as path:
        assert path.exists()

    assert client.delete(f"/documents/{doc['id']}", headers=auth).status_code == 204
    assert client.get("/documents", headers=auth).json() == []
    with get_file_store().local_copy(key) as path:
        assert not path.exists()
    assert len(dropped) == 1


def test_cannot_delete_other_users_or_missing_document(client, auth):
    doc = upload(client, auth).json()
    other = signup(client, "bob")
    assert client.delete(f"/documents/{doc['id']}", headers=other).status_code == 404
    assert client.delete("/documents/nope", headers=auth).status_code == 404
    assert len(client.get("/documents", headers=auth).json()) == 1


def test_delete_document_unlinks_it_from_conversations(client, auth):
    doc = upload(client, auth).json()
    r = client.post("/ask", headers=auth, json={"question": "hi", "document_ids": [doc["id"]]})
    assert r.status_code == 200
    assert client.delete(f"/documents/{doc['id']}", headers=auth).status_code == 204
    convo = client.get("/conversations", headers=auth).json()[0]
    assert convo["document_ids"] == []


def test_duplicate_upload_is_rejected_per_user(client, auth):
    assert upload(client, auth, "a.pdf").status_code == 202
    r = upload(client, auth, "renamed.pdf")  # same bytes, different name
    assert r.status_code == 409
    assert "a.pdf" in r.json()["detail"]
    assert upload(client, auth, "b.pdf", PDF + b" different").status_code == 202
    assert upload(client, signup(client, "bob"), "a.pdf").status_code == 202  # other user is fine
    assert len(client.get("/documents", headers=auth).json()) == 2


def test_reupload_allowed_after_delete(client, auth):
    doc = upload(client, auth).json()
    client.delete(f"/documents/{doc['id']}", headers=auth)
    assert upload(client, auth).status_code == 202


def test_cloud_cors_defaults_closed_and_rejects_wildcard(monkeypatch):
    import pytest
    from app.config import Settings

    cloud = dict(APP_ENV="prod", DATABASE_URL="postgresql://u:p@h/d", JWT_SECRET="x" * 40,
                 S3_BUCKET="b", CHROMA_HOST="c", CHROMA_PORT="8000")
    for k, v in cloud.items():
        monkeypatch.setenv(k, v)
    assert Settings().cors_origins == []
    monkeypatch.setenv("CORS_ORIGINS", '["*"]')
    with pytest.raises(ValueError):
        Settings()
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')
    assert Settings().cors_origins == ["https://app.example.com"]


def test_backfill_makes_old_uploads_detectable_as_duplicates(client, auth):
    from app.db.session import SessionLocal
    from app.models import Document
    from app.services.ingestion import backfill_content_hashes

    upload(client, auth)
    db = SessionLocal()
    db.query(Document).update({Document.content_hash: None})  # simulate a pre-feature row
    db.commit()
    db.close()
    assert upload(client, auth, "again.pdf").status_code == 202  # undetectable before backfill
    assert backfill_content_hashes() == 1
    assert upload(client, auth, "third.pdf").status_code == 409


def test_bulk_delete_removes_owned_documents_and_reports_the_rest(client, auth):
    a = upload(client, auth, "a.pdf", PDF + b"1").json()["id"]
    b = upload(client, auth, "b.pdf", PDF + b"2").json()["id"]
    keep = upload(client, auth, "c.pdf", PDF + b"3").json()["id"]
    bob = signup(client, "bob")
    theirs = upload(client, bob, "x.pdf", PDF + b"4").json()["id"]

    r = client.post("/documents/bulk-delete", headers=auth,
                    json={"ids": [a, b, a, theirs, "nope"]})
    assert r.status_code == 200
    body = r.json()
    assert body["deleted"] == [a, b]  # duplicate id handled once
    assert {s["id"] for s in body["skipped"]} == {theirs, "nope"}
    assert [d["id"] for d in client.get("/documents", headers=auth).json()] == [keep]
    assert len(client.get("/documents", headers=bob).json()) == 1  # bob's untouched


def test_bulk_delete_skips_processing_documents_and_validates_input(client, auth):
    from app.db.session import SessionLocal
    from app.models import Document

    busy = upload(client, auth, "busy.pdf", PDF + b"1").json()["id"]
    done = upload(client, auth, "done.pdf", PDF + b"2").json()["id"]
    db = SessionLocal()
    db.get(Document, busy).status = "processing"
    db.commit()
    db.close()

    body = client.post("/documents/bulk-delete", headers=auth, json={"ids": [busy, done]}).json()
    assert body["deleted"] == [done]
    assert body["skipped"][0]["id"] == busy and "still being processed" in body["skipped"][0]["reason"]

    assert client.post("/documents/bulk-delete", headers=auth, json={"ids": []}).status_code == 422
    assert client.post("/documents/bulk-delete", json={"ids": [busy]}).status_code == 401


def test_admin_requires_admin_and_reports_ai_metrics(client):
    from app.db.session import SessionLocal
    from app.models import User

    h = signup(client, "alice")
    assert client.get("/admin/api/overview").status_code == 401
    assert client.get("/admin/api/overview", headers=h).status_code == 403

    db = SessionLocal()
    db.query(User).filter(User.username == "alice").update({"is_admin": True})
    db.commit()
    db.close()

    assert client.get("/admin/api/me", headers=h).json()["is_admin"] is True
    for path in ("overview", "ai", "events", "ingestion", "users", "system"):
        r = client.get(f"/admin/api/{path}", headers=h)
        assert r.status_code == 200, (path, r.text)
