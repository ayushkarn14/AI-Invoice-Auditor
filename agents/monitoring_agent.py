import hashlib
import uuid

from pathlib import Path
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from schemas.invoice_state import InvoiceState
from database import SessionLocal, init_db
from models.processed_file import ProcessedFile


SUPPORTED_FORMATS = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image"
}

MAX_FILE_SIZE = 15 * 1024 * 1024

# Create the database table if it does not exist.
init_db()


def calculate_checksum(file_path: Path) -> str:
    """Calculate the SHA-256 checksum of a file."""

    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def monitor_agent(state: InvoiceState) -> dict:
    """
    Monitoring Agent:
    1. Validates the incoming file.
    2. Calculates its SHA-256 checksum.
    3. Checks whether it has already been processed.
    4. Registers new files in SQLite.
    """

    file_path = state.get("file_path")

    if not file_path:
        raise ValueError("File path is missing from the state.")

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"Invoice file not found: {file_path}")

    if not path.is_file():
        raise ValueError("The provided path is not a file.")

    extension = path.suffix.lower()

    if extension not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported file format: {extension}")

    file_size = path.stat().st_size

    if file_size == 0:
        raise ValueError("The uploaded file is empty.")

    if file_size > MAX_FILE_SIZE:
        raise ValueError("File size exceeds the 15 MB limit.")

    # Identify the file by its content, not its filename.
    checksum = calculate_checksum(path)

    document_id = state.get("document_id") or str(uuid.uuid4())

    try:
        with SessionLocal.begin() as session:

            existing_file = session.scalar(
                select(ProcessedFile).where(
                    ProcessedFile.file_checksum == checksum
                )
            )

            if existing_file:
                # Do not process files that are already processing
                # or have been successfully processed.
                if existing_file.processing_status in {
                    "completed", "pending_review", "changes_requested"
                }:
                    return {
                        "file_path": str(path.resolve()),
                        "filename": path.name,
                        "file_type": SUPPORTED_FORMATS[extension],
                        "file_size": file_size,
                        "file_checksum": checksum,
                        "document_id": existing_file.document_id,
                        "is_duplicate": True,
                        "duplicate_of": existing_file.filename,
                        "monitor_status": "duplicate"
                    }

                # Failed or rejected retry attempts may restart with the original ID.
                existing_file.filename = path.name
                existing_file.processing_status = "processing"
                document_id = existing_file.document_id

            else:
                new_file = ProcessedFile(
                    file_checksum=checksum,
                    document_id=document_id,
                    filename=path.name,
                    processing_status="processing"
                )

                session.add(new_file)

    except IntegrityError:
        # Another process may have registered the same checksum
        # between our initial check and insert.
        with SessionLocal() as session:
            existing_file = session.scalar(
                select(ProcessedFile).where(
                    ProcessedFile.file_checksum == checksum
                )
            )

            if existing_file:
                return {
                    "file_path": str(path.resolve()),
                    "filename": path.name,
                    "file_type": SUPPORTED_FORMATS[extension],
                    "file_size": file_size,
                    "file_checksum": checksum,
                    "document_id": existing_file.document_id,
                    "is_duplicate": True,
                    "duplicate_of": existing_file.filename,
                    "monitor_status": "duplicate"
                }

        raise

    return {
        "file_path": str(path.resolve()),
        "filename": path.name,
        "file_type": SUPPORTED_FORMATS[extension],
        "file_size": file_size,
        "file_checksum": checksum,
        "document_id": document_id,
        "is_duplicate": False,
        "duplicate_of": "",
        "monitor_status": "success"
    }

def update_processing_status(checksum: str, status: str) -> None:
    """Update the processing status of a registered invoice."""

    if status not in {"pending", "processing", "completed", "failed", "rejected", "pending_review", "changes_requested"}:
        raise ValueError(f"Invalid processing status: {status}")

    with SessionLocal.begin() as session:
        file_record = session.scalar(
            select(ProcessedFile).where(
                ProcessedFile.file_checksum == checksum
            )
        )

        if file_record:
            file_record.processing_status = status