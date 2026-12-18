"""Central configuration. Nothing else in the app reads os.environ."""
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env", extra="ignore", case_sensitive=False
    )

    # Environment: the one switch that decides local vs cloud for every resource below.
    #   local      -> files on disk, embedded Chroma
    #   dev / prod -> S3 for files, remote Chroma server, secrets must be explicit
    app_env: Literal["local", "dev", "prod"] = "local"

    # Database (same code everywhere; only the URL changes per environment)
    database_url: str

    # Auth
    jwt_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24

    # LLM (the legacy env var name was "api_key")
    groq_api_key: str = Field(
        default="", validation_alias=AliasChoices("groq_api_key", "api_key")
    )
    llm_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.1
    llm_max_retries: int = 3

    # Embeddings / reranker
    embedding_model: str = "all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Storage
    upload_dir: Path = BACKEND_DIR / "uploads"      # local only
    chroma_dir: Path = BACKEND_DIR / "chroma_db"    # local only
    chroma_host: str | None = None                  # cloud only (required there)
    chroma_port: int | None = None                  # cloud only (required there)
    s3_bucket: str | None = None                    # cloud only (required there)
    s3_region: str | None = None
    s3_prefix: str = "uploads"
    max_upload_mb: int = 25

    # Chunking
    chunk_size: int = 1200
    chunk_overlap: int = 200
    chunk_separators: list[str] = [
        "\nArticle ", "\nARTICLE ", "\nClause ", "\nCLAUSE ",
        "\nSection ", "\nSECTION ", "\n\n", "\n", " ",
    ]

    # Retrieval / generation
    k_dense: int = 6
    k_sparse: int = 6
    rerank_top_n: int = 5
    rrf_k: int = 60
    max_context_chars: int = 3000
    history_limit: int = 6
    summary_threshold: int = 12
    max_documents_per_chat: int = 3

    # Admin: usernames always treated as admins (in addition to users flagged is_admin)
    admin_usernames: list[str] = []

    # App
    # Local: "*" for convenience. Cloud: defaults to [] (the frontend is served by this
    # app, so it is same-origin and needs no CORS); set explicit origins to allow others.
    cors_origins: list[str] = ["*"]
    log_level: str = "INFO"
    warm_models: bool = True

    @property
    def is_cloud(self) -> bool:
        return self.app_env != "local"

    @property
    def storage_backend(self) -> Literal["local", "s3"]:
        return "s3" if self.is_cloud else "local"

    @model_validator(mode="after")
    def _require_cloud_settings(self):
        """Fail at startup, not at the first request, if a cloud env is misconfigured."""
        if not self.is_cloud:
            return self
        if "cors_origins" not in self.model_fields_set:
            self.cors_origins = []
        problems = []
        if "*" in self.cors_origins:
            problems.append('CORS_ORIGINS without "*" (list your real origins, e.g. \'["https://app.example.com"]\')')
        if not self.s3_bucket:
            problems.append("S3_BUCKET")
        if not (self.chroma_host and self.chroma_port):
            problems.append("CHROMA_HOST and CHROMA_PORT")
        if "jwt_secret" not in self.model_fields_set:
            problems.append("JWT_SECRET (a random one per restart would log everyone out)")
        if self.database_url.startswith("sqlite"):
            problems.append("a non-SQLite DATABASE_URL")
        if problems:
            raise ValueError(f"APP_ENV={self.app_env} requires: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
