from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import admin, auth, chat, documents, health
from app.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.metrics import metrics_middleware
from app.core.logging import get_logger, setup_logging
from app.db.session import Base, engine, ensure_columns

# Import for side effect: registers tables on Base.metadata
import app.models  # noqa: F401

logger = get_logger(__name__)
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    Base.metadata.create_all(engine)
    ensure_columns()
    from app.services.ingestion import backfill_content_hashes

    n = backfill_content_hashes()
    if n:
        logger.info("Backfilled content hashes for %d documents", n)
    if s.warm_models:
        from app.providers.embeddings import get_embeddings
        from app.providers.reranker import get_reranker

        logger.info("Warming models")
        get_embeddings()
        get_reranker()
    yield


def create_app() -> FastAPI:
    setup_logging()
    s = get_settings()
    app = FastAPI(lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Conversation-Id", "X-Sources"],
    )
    app.middleware("http")(metrics_middleware)
    register_exception_handlers(app)

    for module in (health, auth, documents, chat, admin):
        app.include_router(module.router)

    # Must be registered last so it doesn't shadow the API routes.
    if FRONTEND_DIR.exists():
        # Clean URLs for every page in frontend/: foo.html is served at /foo, and the old
        # /foo.html redirects there. index.html is the root. A new .html file is picked up
        # automatically on the next start; no change needed here.
        for html_file in sorted(FRONTEND_DIR.glob("*.html")):
            name = html_file.stem
            clean = "/" if name == "index" else f"/{name}"
            if clean != "/":
                app.add_api_route(
                    clean,
                    lambda f=html_file: FileResponse(f),
                    methods=["GET"],
                    include_in_schema=False,
                )
            app.add_api_route(
                f"/{name}.html",
                lambda clean=clean: RedirectResponse(clean, status_code=308),
                methods=["GET"],
                include_in_schema=False,
            )
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="static")
    else:
        logger.warning("Frontend directory not found: %s", FRONTEND_DIR)
    return app


app = create_app()
