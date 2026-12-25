"""RAGAS wiring: the judge LLM and the app's embedding model.

The judge is set with JUDGE_PROVIDER and JUDGE_MODEL (see llms.py); the default is the app's
Groq model. Judging with a different model than the one that answers avoids inflated scores.
"""
import os

import common  # noqa: F401  (sys.path / env setup)
from llms import make_llm
from ragas import RunConfig
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.llms import LangchainLLMWrapper

from app.providers.embeddings import get_embeddings


def get_judge_llm():
    return make_llm(os.environ.get("JUDGE_PROVIDER", "groq"))


ragas_llm = LangchainLLMWrapper(get_judge_llm())
ragas_emb = LangchainEmbeddingsWrapper(get_embeddings())
# Keep concurrency low so free-tier rate limits are not hit; raise it with RAGAS_WORKERS
run_cfg = RunConfig(max_workers=int(os.environ.get("RAGAS_WORKERS", "2")), max_retries=8, timeout=180)
