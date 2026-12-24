from functools import lru_cache

from app.config import get_settings
from app.core.logging import get_logger
from app.providers.embeddings import get_embeddings

logger = get_logger(__name__)


@lru_cache
def get_chroma_client():
    """APP_ENV=local -> embedded on-disk Chroma; dev/prod -> remote Chroma server
    (config guarantees host/port are set in those envs)."""
    import chromadb

    s = get_settings()
    if s.is_cloud:
        logger.info("Using remote Chroma at %s:%s", s.chroma_host, s.chroma_port)
        return chromadb.HttpClient(host=s.chroma_host, port=s.chroma_port)
    s.chroma_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Using local Chroma at %s", s.chroma_dir)
    return chromadb.PersistentClient(path=str(s.chroma_dir))


def get_store(collection_name: str):
    from langchain_community.vectorstores import Chroma

    return Chroma(
        client=get_chroma_client(),
        collection_name=collection_name,
        embedding_function=get_embeddings(),
    )


def delete_collection(collection_name: str) -> None:
    try:
        get_chroma_client().delete_collection(collection_name)
    except Exception:  # collection may not exist yet
        pass
