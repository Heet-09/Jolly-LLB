from functools import lru_cache

from app.config import get_settings


@lru_cache
def get_reranker():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(get_settings().reranker_model)
