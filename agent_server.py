from contextlib import asynccontextmanager
import hashlib
import mimetypes
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text, select

from app_config import INCOMING_DIR, PROCESSED_DIR, REPORT_DIR, QDRANT_DIR, REDIS_URL
from database import SessionLocal, init_db
from models.invoice_audit import InvoiceAudit, InvoiceLineItem, InvoiceDiscrepancy
from models.processing_event import ProcessingEvent
from models.processed_file import ProcessedFile
from workflow import invoice_workflow

SUPPORTED_FORMATS = {".pdf", ".docx", ".png", ".jpg", ".jpeg"}
MAX_FILE_SIZE = 15 * 1024 * 1024


class WorkflowRequest(BaseModel):
    file_path: str
    document_id: str | None = None
    file_checksum: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Invoice Agent API", version="1.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
        return {"status": "healthy"}
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"database unavailable: {error}")


@app.post("/workflow")
def run_workflow(request: WorkflowRequest) -> dict:
    try:
        return invoice_workflow.invoke(request.model_dump(exclude_none=True))
    except Exception as error:
        raise HTTPException(status_code=500, detail=str(error))


@app.post("/uploads")
async def upload_invoices(files: list[UploadFile] = File(...)) -> dict:
    INCOMING_DIR.mkdir(parents=True, exist_ok=True)
    results = []

    for upload in files:
        original_name = Path(upload.filename or "invoice").name
        suffix = Path(original_name).suffix.lower()
        result = {"filename": original_name, "status": "uploaded"}

        if suffix not in SUPPORTED_FORMATS:
            result["status"] = "rejected"
            result["reason"] = f"Unsupported file format: {suffix or '(none)'}"
            results.append(result)
            continue

        content = await upload.read(MAX_FILE_SIZE + 1)
        if not content:
            result["status"] = "rejected"
            result["reason"] = "The uploaded file is empty"
            results.append(result)
            continue
        if len(content) > MAX_FILE_SIZE:
            result["status"] = "rejected"
            result["reason"] = "File size exceeds the 15 MB limit"
            results.append(result)
            continue

        # Calculate SHA-256 checksum
        file_checksum = hashlib.sha256(content).hexdigest()
        result["file_checksum"] = file_checksum

        # Check for existing processed file
        with SessionLocal() as session:
            existing_file = session.scalar(
                select(ProcessedFile).where(ProcessedFile.file_checksum == file_checksum)
            )
            if existing_file:
                result["status"] = "duplicate"
                result["existing_record"] = {
                    "filename": existing_file.filename,
                    "processed_at": existing_file.processed_at.isoformat() if existing_file.processed_at else None,
                    "document_id": existing_file.document_id,
                    "processing_status": existing_file.processing_status,
                }
                results.append(result)
                continue

        destination = INCOMING_DIR / original_name
        if destination.exists():
            destination = INCOMING_DIR / f"{Path(original_name).stem}_{uuid.uuid4().hex}{suffix}"

        temporary = destination.with_suffix(destination.suffix + ".uploading")
        temporary.write_bytes(content)
        temporary.replace(destination)
        result["saved_as"] = destination.name
        results.append(result)

    return {
        "uploaded": sum(item["status"] == "uploaded" for item in results),
        "rejected": sum(item["status"] == "rejected" for item in results),
        "duplicate": sum(item["status"] == "duplicate" for item in results),
        "files": results,
    }


def resolve_invoice_file(invoice: InvoiceAudit) -> Path:
    candidates = []
    if invoice.file_path:
        stored = Path(invoice.file_path)
        candidates.append(stored if stored.is_absolute() else Path(__file__).resolve().parent / stored)

    candidates.extend(sorted(INCOMING_DIR.rglob("*"), key=lambda path: path.name))
    candidates.extend(sorted(PROCESSED_DIR.rglob("*"), key=lambda path: path.name))

    seen = set()
    for candidate in candidates:
        candidate = candidate.resolve()
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.is_file():
            if candidate.name == Path(invoice.file_path or "").name:
                return candidate

    raise HTTPException(status_code=404, detail="Original invoice file is missing")


@app.get("/invoices/{invoice_id}/original")
def get_original_invoice(invoice_id: str):
    init_db()
    with SessionLocal() as session:
        invoice = session.scalar(select(InvoiceAudit).where(InvoiceAudit.invoice_id == invoice_id))
        if invoice is None:
            raise HTTPException(status_code=404, detail="Invoice not found")

    path = resolve_invoice_file(invoice)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=path.name)


def clear_directory(directory: Path) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    removed = 0
    for child in directory.iterdir():
        if child.is_dir():
            removed += sum(1 for _ in child.rglob("*") if _.is_file())
            shutil.rmtree(child)
        elif child.is_file() or child.is_symlink():
            child.unlink()
            removed += 1
    return removed


@app.post("/reset/database")
def reset_database() -> dict:
    init_db()
    with SessionLocal.begin() as session:
        session.query(InvoiceDiscrepancy).delete(synchronize_session=False)
        session.query(InvoiceLineItem).delete(synchronize_session=False)
        session.query(ProcessingEvent).delete(synchronize_session=False)
        session.query(InvoiceAudit).delete(synchronize_session=False)
        session.query(ProcessedFile).delete(synchronize_session=False)
    init_db()
    return {"database": "cleared", "erp_seed_data": "preserved"}


@app.post("/reset/cache")
def reset_cache() -> dict:
    result = {"redis": "skipped", "qdrant_collections": []}
    try:
        from redis import Redis
        cache = Redis.from_url(REDIS_URL, socket_connect_timeout=1.0)
        cache.flushdb()
        cache.close()
        result["redis"] = "cleared"
    except Exception as error:
        result["redis"] = f"unavailable: {type(error).__name__}"

    try:
        from qdrant_client import QdrantClient
        qdrant = QdrantClient(path=str(QDRANT_DIR))
        for name in ("invoice_audit", "invoice_audit_manifests"):
            if qdrant.collection_exists(name):
                qdrant.delete_collection(name)
                result["qdrant_collections"].append(name)
        qdrant.close()
    except Exception as error:
        result["qdrant_error"] = str(error)

    return result


@app.post("/reset/files")
def reset_files() -> dict:
    return {
        "incoming_removed": clear_directory(INCOMING_DIR),
        "processed_removed": clear_directory(PROCESSED_DIR),
        "reports_removed": clear_directory(REPORT_DIR),
    }
