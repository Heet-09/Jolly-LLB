only show the pdf uploaded by the user ✅
pdf selection ko thoda bada karna hai ✅
woh three dot dikhana hai ✅
authoriztion and authentication(normal login) ✅
api limit ✅
frontend acha karna hai ✅
google sign in+ auth0
Streaming abort
Pagination for messages
Background indexing

RAG GOALS
| Level         | Techniques              | Accuracy | Complexity |
| ------------- | ----------------------- | -------- | ---------- |
| L1 Basic      | Semantic                | 75%      | Easy       |✅
| L2 Production | Hybrid + Rerank         | 92%      | Medium     |✅
| L3 Enterprise | Multi-Vector + GraphRAG | 97%      | Hard       |
| L4 SOTA       | ColPali + Recursive     | 99%      | Expert     |




🎯 FINAL 
You have:
🧠 ChatGPT-style sidebar ✅
👤 Multiple users ✅
💬 Multiple chats per user ✅
💾 Chats saved in DB ✅
📄 Chats linked to PDFs ✅
🔁 Resume old chats ✅
⚡ Streaming responses  ✅
🔐 Auth + sessions

🔵 PHASE 7 — SCALE & PRODUCTION HARDENING
Later (optional but important):
Rate limiting
Streaming abort
Pagination for messages
Background indexing
Admin dashboard
Alembic migrations for DB schema (no migration path currently — create_all() only creates missing tables, doesn't alter existing ones)

🧠 TECH STACK
Backend
   FastAPI
   SQLAlchemy
   JWT Auth
   Chroma (vector DB)
   LangChain + Groq

Frontend
   Current HTML/JS (OK for now)
   Later: React / Next.js

Database
   MYSQL