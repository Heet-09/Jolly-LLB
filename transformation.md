# Transformation Plan: flat backend -> layered backend

The current backend is flat: `main.py` holds every route and talks to the DB directly, and `rag.py` mixes config, models, ingestion, retrieval and generation. The restructure mostly means splitting by responsibility and fixing the problems that surface along the way.

## Target layout

```
backend/
├─ app/
│  ├─ main.py
│  ├─ config.py
│  ├─ api/{auth,documents,chat,health}.py  + deps.py
│  ├─ services/{ingestion,retrieval,generation,chat_service}.py
│  ├─ repositories/{user,conversation,message,document}_repo.py
│  ├─ models/ (tables)   schemas/ (pydantic)
│  ├─ core/{security,logging,errors}.py
│  └─ providers/{embeddings,vector_store,llm}.py
├─ workers/ingest_worker.py
├─ evaluation/   tests/
```

## Function by function

### From `rag.py`

| Current | Goes to | What changes |
|---|---|---|
| Top-level env, `UPLOAD_DIR`, `CHROMA_DIR`, `CHROMA_HOST/PORT`, model names, `chunk_size=1200`, `overlap=200`, `k_dense=6`, `k_sparse=6`, `top_n=5`, `MAX_CONTEXT_CHARS=3000`, `limit=6`, summary threshold `12`, the "max 3 PDFs" rule | `config.py` | One pydantic `Settings` class (pydantic-settings). Nothing else calls `os.getenv`. `db.py` and `rag.py` each call `load_dotenv` today, and this replaces both. |
| `chroma_client = HttpClient(...)` or `None` | `providers/vector_store.py` | `get_chroma_client()`, cached. It always returns a client, local `PersistentClient` as the fallback. That makes the bug from the last commit, where a missing `client=` silently wrote to a different store, impossible. |
| `get_embeddings()` | `providers/embeddings.py` | Cached with `lru_cache`. Today it reloads the HuggingFace model on every upload and every question, which is a real latency cost. |
| `model = ChatGroq(...)`, duplicated in `rag.py` and `chat_history.py` | `providers/llm.py` | `get_llm()`, one instance. Temperature goes to config. 0.7 is high for a "strict, no hallucination" legal bot, so default it to about 0.1. |
| `reranker = CrossEncoder(...)` loaded at import | `providers/reranker.py` (or inside `llm.py`) | Lazy-loaded and cached. Importing the app no longer takes seconds. |
| `load_mapping()`, `save_mapping()`, `MAPPING_FILE` | **Deleted** | Dead code. The `user_pdfs` table replaced `collections.json`. |
| `collection_name_from_filename()` | `services/ingestion.py` as `make_collection_name(user_id, filename)` | Make it deterministic from `user_id` and a document UUID, not the filename. Today two files named `a b.pdf` and `a_b.pdf` collide, and a re-upload silently deletes the old vectors. |
| `build_collection()` | `services/ingestion.py`, split into 4 steps | See below. |
| `load_collection()` | `providers/vector_store.py` as `get_store(collection_name)` | Same `Chroma(...)` call, with the client and embeddings coming from the providers. |
| `scroll_all_documents()` | `services/retrieval.py` | Kept, but with a per-collection BM25 cache (see `hybrid_retrieve`). |
| `hybrid_retrieve()` | `services/retrieval.py` | Dense and BM25 stay. Merge with Reciprocal Rank Fusion instead of concatenating. |
| `rerank()` | `services/retrieval.py` | Unchanged logic. It takes `top_n` from config. |
| `ask_question_stream()` | Split three ways, see below | |
| `debug_print_chunks()` | `core/logging.py` | Replaced by `logger.debug`. All the `print(...)` calls become the `logging` module. |
| `SYSTEM_PROMPT` | `services/generation.py` | A module constant, or `prompts.py`. |

**`build_collection` splits into `services/ingestion.py`:**
- `load_pdf(path)` runs PDFPlumber and returns pages.
- `chunk_pages(pages)` is the splitter, with the legal separators (`\nArticle` and so on) kept as config.
- `index_chunks(collection, chunks)` deletes the old collection, re-creates it, adds the chunks, and verifies `count() > 0`.
- `ingest_document(document_id)` orchestrates the three and updates `documents.status`.

**`ask_question_stream` splits three ways:**
- `retrieval.retrieve(collections, query)` loops over collections, runs hybrid retrieval, deduplicates, reranks and returns the docs.
- `generation.build_messages(context_docs, summary, history, query)` assembles the System, Summary, History and Human messages.
- `generation.stream_answer(messages)` calls `llm.stream`.
- `chat_service.answer(...)` ties them together. This is what the route calls.

**`hybrid_retrieve` fix:** it currently rebuilds a BM25 index from every chunk in Chroma on every question. In `retrieval.py`, cache one BM25 retriever per collection and invalidate it when ingestion finishes.

### From `main.py`

| Current route | Goes to | What changes |
|---|---|---|
| `POST /auth/signup(username, password)` | `api/auth.py` plus `repositories/user_repo.py` and `core/security.py` | **Security fix.** Passwords are stored in plaintext today, and credentials travel as query params. The body becomes a pydantic `SignupRequest`, and the password is hashed with bcrypt or argon2 (`hash_password`). The repo has `create_user` and `get_by_username`. |
| `POST /auth/login` | `api/auth.py` | `verify_password`, then `create_access_token` (JWT) returned to the client. It returns a single "invalid credentials" error, so it no longer reveals which usernames exist. |
| `x_user_id: int = Header(...)` on every route | `api/deps.py` as `get_current_user` | **Security fix.** Any client can send `X-User-Id: 1` and read another user's chats today. This becomes `Authorization: Bearer <jwt>`, decoded in one FastAPI dependency. |
| `POST /upload` | `api/documents.py` | The route only validates (PDF type, size cap), saves the file, inserts a `documents` row with `status=pending`, enqueues the job, and returns `202` with the document id. `shutil.copyfileobj` and `build_collection` no longer run inside the request. The filename is sanitized and given a UUID, because `file.filename` is currently used raw as a path (path traversal). |
| `GET /collections` | `api/documents.py` as `GET /documents` | Returns id, filename and status. It uses `document_repo.list_by_user`. |
| `POST /ask(data: dict)` | `api/chat.py` | `data: dict` becomes a `ChatRequest` schema with `document_ids` (max 3, enforced by validation) and `question`. The route calls `chat_service`. The error path returns an HTTP 422, not `{"error": ...}` with a 200. |
| `stream()` inner generator | `services/chat_service.py` as `stream_chat_turn()` | It verifies the user owns the documents (not checked today), saves the user message, streams, saves the assistant message in `finally`, then calls `maybe_update_summary`. |
| `GET /conversations` | `api/chat.py` | The `json.loads(convo.pdf_names)` moves into a repo or schema layer. |
| `GET /conversations/{id}/messages` | `api/chat.py` | Same ownership check, now raising a 404. |
| `GET /api/health` | `api/health.py` | Also checks DB and Chroma reachability. |
| `CORSMiddleware(allow_origins=["*"])` | `main.py`, origins from config | |
| Static frontend mount | `main.py` | Kept, and it must be registered last so it doesn't shadow the routers. |
| New | `main.py` | `create_app()` factory, router registration, a lifespan handler that warms the models, and a global exception handler from `core/errors.py`. |

### From `chat_history.py`

| Current | Goes to | What changes |
|---|---|---|
| `get_or_create_conversation` | `repositories/conversation_repo.py` as `get_or_create` | Same logic. Matching by a JSON string in a `Text` column is fragile. The better design is a `conversation_documents` join table. |
| `save_message` | `repositories/message_repo.py` as `add` | |
| `get_langchain_messages` | `repositories/message_repo.py` as `last_n`, and `chat_service.get_history` | The repo returns rows. The role/content dict conversion is service logic. |
| `get_summary`, `save_summary` | `repositories/conversation_repo.py` | They use the ORM `ConversationSummary` model, not raw SQL. `ON DUPLICATE KEY UPDATE` is MySQL-only, so this removes that dependency. |
| `maybe_update_summary` | `services/chat_service.py` | The summarization prompt lives in `generation.py`. It currently summarizes only the last 12 messages and overwrites the old summary. It should feed in the previous summary and the new messages. |
| The second `ChatGroq` instance | **Deleted** | It uses `providers/llm.py`. |

### From `models.py` and `db.py`

- `db.py` becomes `app/db/session.py`, with `engine`, `SessionLocal` and a `get_db()` dependency that yields a session and closes it. Every route currently hand-writes `SessionLocal()` and `db.close()`, and some paths leak the session.
- `models.py` becomes `app/models/{user,conversation,message,document}.py`. `UserPDF` becomes `Document`, with added `status`, `error`, `stored_path` and `size` columns.
- `schemas/` is new, with pydantic request and response shapes for auth, documents and chat.
- `scripts/check_and_create_prod_tables.py` goes away, replaced by Alembic. `issues.md` already flags the missing migration path.

### New pieces

- `core/security.py`: `hash_password`, `verify_password`, `create_access_token`, `decode_token`.
- `core/errors.py`: `NotFound`, `Forbidden` and `DocumentProcessingError`, plus handlers.
- `core/logging.py`: `setup_logging()`.
- `workers/ingest_worker.py`: a job function `process_pdf(document_id)`. Start with FastAPI `BackgroundTasks`, so there's no new infrastructure. It can move to RQ or Celery later without touching the service.
- `evaluation/`: `golden.jsonl` (question, expected answer, source page) and `run_ragas.py`. It calls `retrieval.retrieve` and `generation` directly and reports faithfulness, answer relevancy, and context precision and recall.
- `tests/`: unit tests for chunking, name generation, RRF merging and security. Integration tests for the auth and ownership checks use FastAPI `TestClient`, with the LLM and the vector store faked through the providers.

### Frontend impact

`frontend/auth.js` and `script.js` need small edits: store the JWT and send `Authorization: Bearer ...` instead of `X-User-Id`. The upload flow has to poll `/documents` until `status=ready`. The `collections` payload becomes `document_ids`. Those are the only breaking API changes.

## Order of work (the app stays runnable after each step)

1. **Skeleton and config.** Create `app/`, `config.py`, the logging setup, and move `main.py` over with the routes unchanged. Update the Dockerfile CMD to `app.main:app`.
2. **Providers.** Extract the LLM, embeddings, vector store and reranker, cached. Pure refactor with no behavior change; it also fixes the repeated model loading.
3. **Models, repositories and `get_db`.** Move the tables and replace the inline `SessionLocal` usage. Add Alembic.
4. **Services.** Split `rag.py` into ingestion, retrieval and generation, and `chat_history.py` into `chat_service`. Then thin the routes to call them.
5. **Security.** JWT, password hashing and the `get_current_user` dependency, with the frontend change. This is the first breaking step, so do it as its own commit. Existing plaintext passwords need a one-time reset or a migration.
6. **Background ingestion.** Add the document status column, the worker, the 202 response and frontend polling.
7. **Tests and evaluation.**
8. **Retrieval upgrades** (RRF, BM25 cache, summary fix), after the structure is stable.

## Open decisions

- **Task queue:** FastAPI `BackgroundTasks` is the simplest and is enough for now. RQ or Celery are better for retries and a separate worker container. Start with `BackgroundTasks`.
- **Hashing:** bcrypt or argon2. Argon2 preferred.
- **Existing users and data:** whether to wipe or migrate the plaintext passwords and old Chroma collection names. Collection names change to `user_id`+UUID. If the data is only test data, wiping is much simpler.
