from langchain_core.documents import Document

from app.config import get_settings
from app.core.logging import get_logger
from app.providers.reranker import get_reranker
from app.providers.vector_store import get_store

logger = get_logger(__name__)

_bm25_cache: dict[str, object] = {}


def invalidate_bm25(collection_name: str) -> None:
    _bm25_cache.pop(collection_name, None)


def scroll_all_documents(store) -> list[Document]:
    """Fetch all chunk texts from a Chroma collection (for BM25)."""
    data = store.get(include=["documents", "metadatas"])
    texts = data.get("documents") or []
    metadatas = data.get("metadatas") or []
    return [
        Document(page_content=t, metadata=(metadatas[i] if i < len(metadatas) and metadatas[i] else {}))
        for i, t in enumerate(texts)
        if t
    ]


def _get_bm25(collection_name: str, store):
    if collection_name not in _bm25_cache:
        from langchain_community.retrievers import BM25Retriever

        docs = scroll_all_documents(store)
        _bm25_cache[collection_name] = BM25Retriever.from_documents(docs) if docs else None
    return _bm25_cache[collection_name]


def rrf_merge(rankings: list[list[Document]], k: int = 60) -> list[Document]:
    """Reciprocal Rank Fusion over several ranked lists, deduplicated by content."""
    scores: dict[str, float] = {}
    first: dict[str, Document] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            key = doc.page_content
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            first.setdefault(key, doc)
    return [first[key] for key in sorted(scores, key=scores.get, reverse=True)]


def hybrid_retrieve(collection_name: str, query: str) -> list[Document]:
    s = get_settings()
    store = get_store(collection_name)
    dense = store.similarity_search(query, k=s.k_dense)

    sparse: list[Document] = []
    bm25 = _get_bm25(collection_name, store)
    if bm25 is not None:
        bm25.k = s.k_sparse
        sparse = bm25.invoke(query)

    return rrf_merge([dense, sparse], k=s.rrf_k)


def rerank(query: str, docs: list[Document], top_n: int) -> list[Document]:
    if not docs:
        return []
    scores = get_reranker().predict([(query, d.page_content) for d in docs])
    ranked = sorted(zip(docs, scores), key=lambda x: x[1], reverse=True)
    return [doc for doc, _ in ranked[:top_n]]


def retrieve(collection_names: list[str], query: str) -> list[Document]:
    candidates: list[Document] = []
    for name in collection_names:
        candidates.extend(hybrid_retrieve(name, query))

    seen, unique = set(), []
    for d in candidates:
        if d.page_content not in seen:
            seen.add(d.page_content)
            unique.append(d)

    logger.debug("Retrieved %d unique candidates", len(unique))
    return rerank(query, unique, get_settings().rerank_top_n)
