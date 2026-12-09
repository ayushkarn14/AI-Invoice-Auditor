"""python file_worker.py --incoming data/incoming --processed data/processed --interval 5"""
import argparse
import shutil
import time
import uuid
from pathlib import Path

from sqlalchemy import select

from database import SessionLocal, init_db
from models.processed_file import ProcessedFile
from models.processing_event import ProcessingEvent
from models.invoice_audit import InvoiceAudit
from workflow import invoice_workflow
from app_config import INCOMING_DIR, PROCESSED_DIR


SUPPORTED_FORMATS = {".pdf", ".docx", ".png", ".jpg", ".jpeg"}
MAX_FILE_SIZE = 15 * 1024 * 1024


def stable_signature(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def move_to_processed(path: Path, processed_dir: Path, failed: bool = False) -> Path:
    destination_dir = processed_dir / "failed" if failed else processed_dir
    destination_dir.mkdir(parents=True, exist_ok=True)

    destination = destination_dir / path.name
    if destination.exists():
        destination = destination_dir / (
            f"{path.stem}_{uuid.uuid4().hex}{path.suffix.lower()}"
        )

    moved = Path(shutil.move(str(path), str(destination)))

    from agents.monitoring_agent import calculate_checksum
    checksum = calculate_checksum(moved)
    with SessionLocal.begin() as session:
        invoice = session.scalar(
            select(InvoiceAudit).where(InvoiceAudit.file_checksum == checksum)
        )
        if invoice:
            invoice.file_path = str(moved.resolve())

    return moved


def register_pending(checksum: str, path: Path) -> ProcessedFile:
    with SessionLocal.begin() as session:
        record = session.scalar(
            select(ProcessedFile).where(ProcessedFile.file_checksum == checksum)
        )

        if record:
            return record

        record = ProcessedFile(
            file_checksum=checksum,
            document_id=str(uuid.uuid4()),
            filename=path.name,
            processing_status="pending",
        )
        session.add(record)
        session.flush()
        return record


def get_status(checksum: str) -> str | None:
    with SessionLocal() as session:
        record = session.scalar(
            select(ProcessedFile).where(ProcessedFile.file_checksum == checksum)
        )
        return record.processing_status if record else None


def record_event(checksum: str, status: str, message: str | None = None) -> None:
    with SessionLocal.begin() as session:
        record = session.scalar(
            select(ProcessedFile).where(ProcessedFile.file_checksum == checksum)
        )
        if record:
            record.processing_status = status
        session.add(ProcessingEvent(
            file_checksum=checksum,
            status=status,
            message=message,
        ))


def scan_once(incoming_dir: Path, processed_dir: Path, stable_files: list[Path] | None = None) -> int:
    incoming_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    processed_count = 0
    candidates = stable_files if stable_files is not None else sorted(
        incoming_dir.iterdir(), key=lambda item: item.name
    )

    for path in candidates:
        if not path.is_file():
            continue

        from agents.monitoring_agent import calculate_checksum

        checksum = calculate_checksum(path)
        record = register_pending(checksum, path)

        if path.suffix.lower() not in SUPPORTED_FORMATS:
            record_event(checksum, "failed", f"Unsupported file format: {path.suffix.lower()}")
            move_to_processed(path, processed_dir, failed=True)
            processed_count += 1
            continue

        if path.stat().st_size == 0:
            record_event(checksum, "failed", "The uploaded file is empty")
            move_to_processed(path, processed_dir, failed=True)
            processed_count += 1
            continue

        if path.stat().st_size > MAX_FILE_SIZE:
            record_event(checksum, "failed", "File size exceeds the 15 MB limit")
            move_to_processed(path, processed_dir, failed=True)
            processed_count += 1
            continue

        if record.processing_status in {"completed", "rejected", "pending_review", "changes_requested"}:
            record_event(checksum, record.processing_status, "Duplicate file detected")
            if record.processing_status == "completed":
                move_to_processed(path, processed_dir)
            elif record.processing_status == "rejected":
                move_to_processed(path, processed_dir, failed=True)
            else:
                move_to_processed(path, processed_dir / "review_pending")
            processed_count += 1
            continue

        record_event(checksum, "processing", "File detected and processing started")

        initial_state = {
            "file_path": str(path.resolve()),
            "document_id": str(record.document_id),
            "file_checksum": checksum,
            "thread_id": str(record.document_id),
        }

        try:
            result = invoice_workflow.invoke(initial_state)

            persistence_status = result.get("persistence_status")
            if result.get("is_duplicate"):
                record_event(checksum, "completed", "Duplicate detected by workflow")
                move_to_processed(path, processed_dir)
                processed_count += 1
            elif persistence_status == "success":
                record_event(checksum, "completed", "Processing completed successfully")
                move_to_processed(path, processed_dir)
                processed_count += 1
            elif persistence_status == "pending_review":
                record_event(checksum, "pending_review", "Processing requires human review")
                review_dir = processed_dir / "review_pending"
                move_to_processed(path, review_dir)
                processed_count += 1
            elif persistence_status == "rejected":
                record_event(checksum, "rejected", "Processing rejected")
                move_to_processed(path, processed_dir, failed=True)
                processed_count += 1
            else:
                record_event(checksum, "failed", f"Processing failed: {persistence_status or 'unknown'}")
                move_to_processed(path, processed_dir, failed=True)
                processed_count += 1

        except Exception as error:
            record_event(checksum, "failed", f"Processing exception: {type(error).__name__}: {error}")
            move_to_processed(path, processed_dir, failed=True)
            processed_count += 1

    return processed_count


def run_worker(incoming_dir: Path, processed_dir: Path, poll_interval: float = 5.0) -> None:
    init_db()
    incoming_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    observed_signatures: dict[Path, tuple[int, int]] = {}

    print(
        f"Invoice worker started: watching {incoming_dir.resolve()} "
        f"every {poll_interval:g}s"
    )

    while True:
        stable_files: list[Path] = []

        for path in sorted(incoming_dir.iterdir(), key=lambda item: item.name):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_FORMATS:
                observed_signatures.pop(path, None)
                continue

            signature = stable_signature(path)
            if observed_signatures.get(path) == signature:
                stable_files.append(path)
            else:
                observed_signatures[path] = signature

        for path in stable_files:
            observed_signatures.pop(path, None)

        try:
            scan_once(incoming_dir, processed_dir, stable_files)
        except Exception as error:
            print(f"Worker cycle failed: {error}")

        time.sleep(poll_interval)


def move_and_update_invoice(path: Path, processed_dir: Path, checksum: str, failed: bool = False) -> Path:
    destination = move_to_processed(path, processed_dir, failed=failed)
    with SessionLocal.begin() as session:
        invoice = session.scalar(
            select(InvoiceAudit).where(InvoiceAudit.file_checksum == checksum)
        )
        if invoice:
            invoice.file_path = str(destination.resolve())
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="Poll for incoming invoice files")
    parser.add_argument("--incoming", type=Path, default=INCOMING_DIR)
    parser.add_argument("--processed", type=Path, default=PROCESSED_DIR)
    parser.add_argument("--interval", type=float, default=5.0)
    args = parser.parse_args()

    run_worker(args.incoming, args.processed, args.interval)


if __name__ == "__main__":
    main()
