import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ["WARM_MODELS"] = "false"
os.environ["JWT_SECRET"] = "test-secret-key-that-is-at-least-32-bytes-long"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import chat_service, generation, ingestion, retrieval  # noqa: E402


@pytest.fixture(autouse=True)
def fake_providers(monkeypatch):
    """No models, no vector store: fake everything behind the providers."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    monkeypatch.setattr(ingestion, "load_pdf", lambda path: ["page"])
    monkeypatch.setattr(ingestion, "chunk_pages", lambda pages: ["chunk"])
    monkeypatch.setattr(ingestion, "index_chunks", lambda name, chunks: 1)
    monkeypatch.setattr(retrieval, "retrieve", lambda cols, q: [])
    monkeypatch.setattr(generation, "stream_answer", lambda msgs, usage=None: iter(["Hello ", "world"]))
    monkeypatch.setattr(generation, "summarize", lambda prev, msgs: "summary")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def signup(client, username="alice", password="pw"):
    r = client.post("/auth/signup", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client):
    return signup(client)


PDF = b"%PDF-1.4 fake"


def upload(client, headers, name="a.pdf", data=PDF):
    return client.post("/upload", headers=headers, files={"file": (name, data, "application/pdf")})
