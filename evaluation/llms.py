"""Builds the LLM that answers the questions and the LLM that judges the answers.

Providers:
  groq    GROQ_API_KEY
  gemini  GOOGLE_API_KEY (or GEMINI_API_KEY)
  openai  OPENAI_API_KEY, plus OPENAI_BASE_URL for any OpenAI-compatible server
          (Ollama, LM Studio, vLLM, OpenRouter, ...)

To use different keys or servers for the two roles, prefix the variable with
ANSWER_ or JUDGE_, e.g. ANSWER_BASE_URL=http://localhost:11434/v1.
Values are read from the environment or the .env file in the repo root.
"""
import os

import common as C
from dotenv import load_dotenv

load_dotenv(C.ROOT / ".env")

PROVIDERS = ["groq", "gemini", "openai"]
DEFAULT_MODELS = {"gemini": "gemini-3.5-flash-lite"}


def make_llm(provider: str | None = None, model: str | None = None, temperature: float = 0,
             role: str = "JUDGE"):
    """role is "ANSWER" or "JUDGE"; it selects the prefixed environment variables."""
    provider = (provider or "groq").lower()
    if provider not in PROVIDERS:
        raise SystemExit(f"Unknown provider '{provider}'. Choose one of: {', '.join(PROVIDERS)}")

    def env(*names):
        for name in names:
            value = os.environ.get(f"{role}_{name}") or os.environ.get(name)
            if value:
                return value
        return None

    model = model or os.environ.get(f"{role}_MODEL") or DEFAULT_MODELS.get(provider)

    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        key = env("API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY")
        if not key:
            raise SystemExit("Set GOOGLE_API_KEY in .env to use the gemini provider.")
        return ChatGoogleGenerativeAI(model=model, temperature=temperature, max_retries=6, google_api_key=key)

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        base_url = env("BASE_URL", "OPENAI_BASE_URL")
        key = env("API_KEY", "OPENAI_API_KEY")
        if not model:
            raise SystemExit(f"Set {role}_MODEL (or pass --{role.lower()}-model) for the openai provider.")
        if not key and not base_url:
            raise SystemExit("Set OPENAI_API_KEY, or OPENAI_BASE_URL for a local server, in .env.")
        # local servers ignore the key but the client requires one
        return ChatOpenAI(model=model, temperature=temperature, max_retries=6,
                          api_key=key or "not-needed", base_url=base_url)

    from langchain_groq import ChatGroq

    from app.config import get_settings

    s = get_settings()
    key = env("API_KEY", "GROQ_API_KEY") or s.groq_api_key
    if not key:
        raise SystemExit("Set GROQ_API_KEY in .env, or choose another provider.")
    return ChatGroq(model=model or s.llm_model, temperature=temperature, max_retries=6, api_key=key)


def model_name(llm) -> str | None:
    return getattr(llm, "model_name", None) or getattr(llm, "model", None)
