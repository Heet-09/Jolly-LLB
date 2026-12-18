from app.config import get_settings
from app.core.errors import Conflict, DocumentProcessingError
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models import Document
from app.models import document as doc_states
from app.providers.file_store import get_file_store
from app.providers.vector_store import delete_collection, get_store
from app.repositories import document_repo
from app.services.retrieval import invalidate_bm25

logger = get_logger(__name__)


def make_collection_name(user_id: int, document_id: str) -> str:
    """Deterministic and collision-free: depends on ids, never on the filename."""
    return f"u{user_id}_{document_id.replace('-', '')}"


def load_pdf(path: str):
    from langchain_community.document_loaders import PDFPlumberLoader

    return PDFPlumberLoader(path).load()


def chunk_pages(pages):
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    s = get_settings()
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=s.chunk_size,
        chunk_overlap=s.chunk_overlap,
        separators=s.chunk_separators,
    )
    return splitter.split_documents(pages)


def index_chunks(collection_name: str, chunks) -> int:
    if not chunks:
        raise DocumentProcessingError("No text could be extracted from this PDF")

    delete_collection(collection_name)  # re-index replaces old vectors
    store = get_store(collection_name)
    store.add_documents(chunks)

    count = store._collection.count()
    if count == 0:
        raise DocumentProcessingError(f"Indexing '{collection_name}' wrote no vectors")
    invalidate_bm25(collection_name)
    return count


def ingest_document(document_id: str) -> None:
    """Background job: PDF -> chunks -> vectors, tracking status on the document row."""
    db = SessionLocal()
    try:
        doc = document_repo.get(db, document_id)
        if doc is None:
            logger.error("ingest_document: %s not found", document_id)
            return
        document_repo.set_status(db, doc, doc_states.PROCESSING)
        try:
            with get_file_store().local_copy(doc.stored_path) as path:
                chunks = chunk_pages(load_pdf(str(path)))
            count = index_chunks(doc.collection_name, chunks)
        except Exception as e:
            logger.exception("Ingestion failed for %s", document_id)
            msg = e.detail if isinstance(e, DocumentProcessingError) else "Failed to process PDF"
            document_repo.set_status(db, doc, doc_states.FAILED, msg)
            return
        document_repo.set_status(db, doc, doc_states.READY)
        logger.info("Indexed %s (%d vectors)", doc.collection_name, count)
    finally:
        db.close()


def delete_document(db, doc: Document) -> None:
    """Delete the DB row first (the source of truth), then best-effort clean the file
    and vectors. A cleanup failure leaves an orphan, never a document with missing data."""
    if doc.status in (doc_states.PENDING, doc_states.PROCESSING):
        raise Conflict("Document is still being processed; try again once it finishes")
    stored_key, collection = doc.stored_path, doc.collection_name
    document_repo.delete(db, doc)
    try:
        get_file_store().delete(stored_key)
    except Exception:
        logger.exception("Could not delete stored file %s", stored_key)
    try:
        delete_collection(collection)
        invalidate_bm25(collection)
    except Exception:
        logger.exception("Could not delete vectors %s", collection)


def backfill_content_hashes() -> int:
    """One-time upgrade for documents uploaded before duplicate detection existed.
    Idempotent: only touches rows with no hash; files that can't be read are skipped."""
    import hashlib

    db = SessionLocal()
    updated = 0
    try:
        for doc in db.query(Document).filter(Document.content_hash.is_(None)).all():
            try:
                with get_file_store().local_copy(doc.stored_path) as path:
                    doc.content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
                updated += 1
            except Exception:
                logger.warning("Could not hash %s (%s); skipping", doc.id, doc.stored_path)
        db.commit()
    finally:
        db.close()
    return updated
