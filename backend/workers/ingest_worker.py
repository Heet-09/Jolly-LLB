"""Background job entrypoint. Runs under FastAPI BackgroundTasks today; the same
function can be handed to RQ/Celery later without touching the service."""
from app.services.ingestion import ingest_document


def process_pdf(document_id: str) -> None:
    ingest_document(document_id)
