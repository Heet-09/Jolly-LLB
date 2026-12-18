# RAG PDF Chatbot (FastAPI + LangChain + Chroma)

A Retrieval-Augmented Generation (RAG) application where users can:

- Sign up and log in
- Upload PDF files
- Ask questions against one or more uploaded PDFs
- Receive streamed answers grounded in retrieved document chunks
- Keep per-user chat history and conversations

The backend is a FastAPI app and also serves the frontend static files from the `frontend/` folder.

## Screenshot

![Chat page: a conversation about the Indian Contract Act with a cited source](docs/chat-page.png)

*The chat page: matters on the left, case documents below them, and an answer citing its source document and page. The screenshot shows sample data.*

## Project Structure

- `backend/`: API, RAG pipeline, DB models, conversation history
- `frontend/`: HTML/CSS/JS client pages
- `docs/`: README images
- `Dockerfile`: container build for backend
- `buildspec.yml`: AWS CodeBuild pipeline

## Key Features

- Hybrid retrieval: dense vectors (Chroma) + sparse BM25
- Reranking with cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`)
- Streaming answer generation (`/ask` endpoint)
- Multi-user isolation for uploaded PDFs
- Persistent chat/conversation storage in SQL database

## Tech Stack

- FastAPI, Uvicorn
- LangChain + LangChain Community
- ChromaDB
- HuggingFace embeddings (`all-MiniLM-L6-v2`)
- Groq LLM via `langchain-groq` (`openai/gpt-oss-120b`)
- SQLAlchemy + MySQL (default in current code)
- Vanilla HTML/CSS/JS frontend

## Prerequisites

- Python 3.11+
- pip
- A running MySQL-compatible database
- Groq API key

## Environment Variables

Create a `.env` file at the project root (`.env` next to `backend/`).

Required values:

- `api_key`: your Groq API key
- `DATABASE_URL`: SQLAlchemy DB URL

Example:

```env
api_key=your_groq_api_key
JWT_SECRET=a_long_random_string
DATABASE_URL=mysql+pymysql://username:password@127.0.0.1:3306/chatdb
```

Notes:

- All settings are read from the environment or the root `.env` by `backend/app/config.py`.
- `DATABASE_URL` is required. Set `JWT_SECRET` in production, otherwise a random one is generated per start and logins don't survive restarts.
- Do not commit real secrets.

## Local Setup (Windows PowerShell)

From workspace root 

1. Create and activate virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

2. Install backend dependencies

```powershell
pip install -r backend/requirements.txt
```

3. Database tables are created on startup, and the `conversations.title` and `messages.sources` columns are added automatically to an existing database. If you have a database from the old flat backend, drop and recreate it first: the `conversations`, `documents` and password schema changed, and old plaintext passwords can't be used.

4. Start the API server

```powershell
cd backend
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

5. Open app in browser

- `http://localhost:8000`

The frontend is served by FastAPI static mounting, so no separate frontend server is needed.

## Tests

```powershell
cd backend
pytest
```

## First Run Flow

1. Open `http://localhost:8000/login.html`
2. Sign up (or log in)
3. Upload a PDF
4. Select up to 3 indexed PDFs
5. Ask questions and watch streamed responses

## API Endpoints (Main)

- `POST /auth/signup`
- `POST /auth/login`
All routes except auth and health need an `Authorization: Bearer <token>` header.

- `POST /upload` (PDF, indexed in the background)
- `GET /documents` (status: `pending`, `processing`, `ready`, `failed`)
- `POST /ask` (streaming answer; response headers `X-Conversation-Id` and `X-Sources`, a JSON list of `{document, page}`)
- `GET /conversations`
- `PATCH /conversations/{conversation_id}` (rename: `{"title": "..."}`, blank resets to the automatic title)
- `DELETE /conversations/{conversation_id}` (removes the chat and its messages, keeps the documents)
- `GET /conversations/{conversation_id}/messages` (assistant messages include `sources`)
- `GET /api/health`

## Deployment

- Docker build: `Dockerfile` (starts `uvicorn app.main:app` on port 8000)
- AWS build pipeline: `buildspec.yml`
- `APP_ENV=dev` or `prod` needs `S3_BUCKET`, `CHROMA_HOST`/`CHROMA_PORT`, `JWT_SECRET` and a non-SQLite `DATABASE_URL`; the app refuses to start without them.

## Troubleshooting

- `ModuleNotFoundError` or import issues:
  - Run commands from the expected directory (`backend/` for local server commands).
- Database connection errors:
  - Recheck `DATABASE_URL` in `.env`.
  - Ensure MySQL host/user/password/database are valid and reachable.
- Upload works but answers fail:
  - Confirm `api_key` is set and valid.
  - Check backend logs for retrieval/LLM exceptions.
- Empty PDF list:
  - Ensure you are logged in: the frontend sends the JWT stored in `localStorage` as `Authorization: Bearer <token>`.

## Current Limitations

- Passwords are hashed with argon2 and sessions use JWT, but there is no password reset or email verification.
- Schema changes are applied automatically at startup; there are no Alembic migrations yet.

## Suggested Next Improvements

1. Add DB migrations (Alembic).
2. Add an offline evaluation set and runner (golden dataset + RAGAS).
3. Add test coverage for streaming `/ask` edge cases.
