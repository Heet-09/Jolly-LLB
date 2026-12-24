from functools import lru_cache

from app.config import get_settings


@lru_cache
def get_llm():
    from langchain_groq import ChatGroq

    s = get_settings()
    return ChatGroq(
        model=s.llm_model,
        temperature=s.llm_temperature,
        max_retries=s.llm_max_retries,
        api_key=s.groq_api_key,
    )
