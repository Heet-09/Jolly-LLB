import hashlib
import os
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import get_settings
from app.core.errors import AppError, BadRequest, Conflict, NotFound
from app.db.session import get_db
from app.models import User
from app.providers.file_store import get_file_store
from app.repositories import document_repo
from app.schemas.documents import BulkDeleteRequest, BulkDeleteResult, DocumentOut
from app.services.ingestion import delete_document, make_collection_name
from workers.ingest_worker import process_pdf

router = APIRouter(tags=["documents"])


@router.post("/upload", status_code=202, response_model=DocumentOut)
def upload_pdf(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = get_settings()
    display_name = os.path.basename((file.filename or "").replace("\\", "/"))
    if not display_name.lower().endswith(".pdf"):
        raise BadRequest("Only PDF files are supported")

    document_id = str(uuid.uuid4())
    key = f"{document_id}.pdf"  # never use the client's filename for storage

    # Validate while spooling to a temp file, then hand it to the configured store.
    max_bytes = s.max_upload_mb * 1024 * 1024
    size = 0
    digest = hashlib.sha256()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    tmp_path = Path(tmp.name)
    try:
        with tmp:
            head = file.file.read(5)
            if head != b"%PDF-":
                raise BadRequest("File is not a valid PDF")
            tmp.write(head)
            digest.update(head)
            size = len(head)
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise BadRequest(f"File exceeds {s.max_upload_mb} MB limit")
                tmp.write(chunk)
                digest.update(chunk)
        content_hash = digest.hexdigest()
        existing = document_repo.find_by_hash(db, user.id, content_hash)
        if existing:
            raise Conflict(f'This file was already uploaded as "{existing.filename}"')
        stored_key = get_file_store().save(key, tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    doc = document_repo.create(
        db,
        id=document_id,
        user_id=user.id,
        filename=display_name,
        stored_path=stored_key,
        collection_name=make_collection_name(user.id, document_id),
        size=size,
        content_hash=content_hash,
        status="pending",
    )
    background.add_task(process_pdf, document_id)
    return doc


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return document_repo.list_by_user(db, user.id)


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: str, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    doc = document_repo.get(db, document_id)
    if doc is None or doc.user_id != user.id:
        raise NotFound("Document not found")
    delete_document(db, doc)
    return Response(status_code=204)


@router.post("/documents/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete_documents(body: BulkDeleteRequest, user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Best-effort: deletes what it can and reports the rest. Ids that are missing or
    belong to someone else are reported identically, so ids can't be probed."""
    deleted: list[str] = []
    skipped: list[dict] = []
    for document_id in dict.fromkeys(body.ids):  # de-duplicated, order kept
        doc = document_repo.get(db, document_id)
        if doc is None or doc.user_id != user.id:
            skipped.append({"id": document_id, "reason": "Document not found"})
            continue
        try:
            delete_document(db, doc)
            deleted.append(document_id)
        except AppError as e:
            skipped.append({"id": document_id, "reason": e.detail})
    return {"deleted": deleted, "skipped": skipped}
