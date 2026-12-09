from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
import json

from sqlalchemy import select

from database import SessionLocal, init_db
from models.invoice_audit import InvoiceAudit, InvoiceLineItem
from models.processed_file import ProcessedFile
from schemas.invoice_state import InvoiceState


MAX_REVIEW_ITERATIONS = 3
VALID_DECISIONS = {"approved", "rejected", "changes_requested"}


def to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"Invalid numeric value: {value}")


def human_review_agent(state: InvoiceState) -> dict[str, Any]:
    """Create or maintain the mandatory human-review stage."""
    init_db()

    document_id = state.get("document_id")
    checksum = state.get("file_checksum")

    if not document_id or not checksum:
        return {
            "review_status": "failed",
            "review_error": "Missing document ID or file checksum.",
        }

    with SessionLocal() as session:
        invoice = session.scalar(
            select(InvoiceAudit).where(InvoiceAudit.invoice_id == document_id)
        )
        if invoice is None:
            return {
                "review_status": "failed",
                "review_error": "Invoice audit record was not found.",
            }

        iteration = invoice.review_iteration or 0
        status = invoice.review_status or "pending_review"

    return {
        "review_status": status,
        "review_decision": "",
        "review_notes": "",
        "review_iteration": iteration,
        "review_error": "",
        "persistence_status": "pending_review" if status != "rejected" else "rejected",
    }


def list_review_queue() -> list[dict[str, Any]]:
    """Return database-backed invoice review records for Streamlit."""
    init_db()

    with SessionLocal() as session:
        invoices = session.scalars(
            select(InvoiceAudit).order_by(InvoiceAudit.processed_at.desc())
        ).all()

        queue: list[dict[str, Any]] = []
        for invoice in invoices:
            line_items = session.scalars(
                select(InvoiceLineItem)
                .where(InvoiceLineItem.invoice_id == invoice.invoice_id)
                .order_by(InvoiceLineItem.line_number, InvoiceLineItem.id)
            ).all()

            queue.append({
                "invoice_id": invoice.invoice_id,
                "file_checksum": invoice.file_checksum,
                "file_path": invoice.file_path,
                "invoice_number": invoice.invoice_number or "",
                "vendor_name": invoice.vendor_name or "",
                "po_number": invoice.po_number or "",
                "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else "",
                "currency": invoice.currency or "",
                "total_amount": float(invoice.total_amount) if invoice.total_amount is not None else 0.0,
                "review_status": invoice.review_status or "pending_review",
                "review_decision": invoice.review_decision,
                "review_notes": invoice.review_notes or "",
                "review_iteration": invoice.review_iteration or 0,
                "confidence": float(invoice.translation_confidence) if invoice.translation_confidence is not None else None,
                "issues": (invoice.audit_report or {}).get("unresolved_discrepancies", []) if invoice.audit_report else [],
                "audit_score": (invoice.audit_report or {}).get("audit_score") if invoice.audit_report else None,
                "report": invoice.audit_report or {},
                "lines": [
                    {
                        "line_number": item.line_number,
                        "item_code": item.item_code or "",
                        "description": item.description or "",
                        "quantity": float(item.quantity) if item.quantity is not None else 0.0,
                        "unit_price": float(item.unit_price) if item.unit_price is not None else 0.0,
                        "line_total": float(item.line_total) if item.line_total is not None else 0.0,
                    }
                    for item in line_items
                ],
            })

    return queue


def submit_human_review(
    invoice_id: str,
    decision: str,
    corrections: dict[str, Any] | None = None,
    line_items: list[dict[str, Any]] | None = None,
    notes: str = "",
    reviewed_by: str = "Human Reviewer",
) -> dict[str, Any]:
    """Persist a human decision and optional corrected invoice data."""
    init_db()

    if decision not in VALID_DECISIONS:
        raise ValueError(f"Invalid review decision: {decision}")

    corrections = corrections or {}

    with SessionLocal.begin() as session:
        invoice = session.scalar(
            select(InvoiceAudit).where(InvoiceAudit.invoice_id == invoice_id)
        )
        if invoice is None:
            raise ValueError("Invoice audit record was not found.")

        processed_file = session.scalar(
            select(ProcessedFile).where(
                ProcessedFile.file_checksum == invoice.file_checksum
            )
        )

        iteration = invoice.review_iteration or 0
        if decision == "changes_requested":
            if iteration >= MAX_REVIEW_ITERATIONS:
                raise ValueError(
                    "Three change cycles are already used. Approve or Reject this invoice."
                )
            iteration += 1

        invoice_number = corrections.get("invoice_number", invoice.invoice_number)
        vendor_name = corrections.get("vendor_name", invoice.vendor_name)
        po_number = corrections.get("po_number", invoice.po_number)
        invoice_date_value = corrections.get("invoice_date", invoice.invoice_date)

        if isinstance(invoice_date_value, str):
            invoice_date_value = date.fromisoformat(invoice_date_value) if invoice_date_value else None

        invoice.invoice_number = invoice_number
        invoice.vendor_name = vendor_name
        invoice.po_number = po_number
        invoice.invoice_date = invoice_date_value
        invoice.currency = corrections.get("currency", invoice.currency)
        invoice.total_amount = to_decimal(
            corrections.get("total_amount", invoice.total_amount)
        )

        if line_items is not None:
            existing_items = session.scalars(
                select(InvoiceLineItem).where(
                    InvoiceLineItem.invoice_id == invoice_id
                )
            ).all()
            for item in existing_items:
                session.delete(item)

            session.flush()

            for index, line in enumerate(line_items, start=1):
                session.add(InvoiceLineItem(
                    invoice_id=invoice_id,
                    line_number=line.get("line_number", index),
                    item_code=line.get("item_code") or None,
                    description=line.get("description") or None,
                    quantity=to_decimal(line.get("quantity")),
                    unit_price=to_decimal(line.get("unit_price")),
                    line_total=to_decimal(line.get("line_total")),
                ))

        invoice.review_notes = notes
        invoice.reviewed_by = reviewed_by
        invoice.reviewed_at = datetime.now(timezone.utc)
        invoice.review_iteration = iteration
        invoice.review_decision = decision

        if decision == "approved":
            invoice.review_status = "approved"
            invoice.validation_status = "approved"
            invoice.recommendation = "approved"
            if processed_file:
                processed_file.processing_status = "completed"
        elif decision == "rejected":
            invoice.review_status = "rejected"
            invoice.validation_status = "rejected"
            invoice.recommendation = "rejected"
            if processed_file:
                processed_file.processing_status = "rejected"
        else:
            invoice.review_status = "changes_requested"
            invoice.validation_status = "changes_requested"
            invoice.recommendation = "changes_requested"
            if processed_file:
                processed_file.processing_status = "processing"

        if decision == "changes_requested":
            try:
                from agents.data_validation_agent import data_validate
                from agents.business_validation_agent import business_validate
                from agents.reporting_agent import generate_report

                state = {
                    "document_id": invoice_id,
                    "invoice_number": corrections.get("invoice_number"),
                    "vendor_name": corrections.get("vendor_name"),
                    "po_number": corrections.get("po_number"),
                    "invoice_date": corrections.get("invoice_date"),
                    "currency": corrections.get("currency"),
                    "total_amount": corrections.get("total_amount"),
                    "line_items": line_items or [],
                }
                state.update(data_validate(state))
                state.update(business_validate(state))
                state.update(generate_report(state))
                invoice.audit_report = state.get("report")
                invoice.validation_status = state.get("validation_status")
                invoice.recommendation = state.get("recommendation")
                invoice.review_status = "pending_review"
                invoice.review_decision = "changes_requested"
                if processed_file:
                    processed_file.processing_status = "pending_review"
                result_review = state
            except Exception as revalidation_error:
                result_review = {"revalidation_error": str(revalidation_error)}

    result = {
        "invoice_id": invoice_id,
        "decision": decision,
        "review_iteration": iteration,
        "review_status": "approved" if decision == "approved" else (
            "rejected" if decision == "rejected" else "changes_requested"
        ),
    }

    if decision == "approved":
        try:
            result["rag_index"] = index_approved_invoice(invoice_id)
        except Exception as error:
            result["rag_index_error"] = str(error)

    return result


def index_approved_invoice(invoice_id: str) -> dict[str, Any]:
    """Index an approved invoice and report exactly once into the shared RAG store."""
    init_db()
    with SessionLocal() as session:
        invoice = session.scalar(select(InvoiceAudit).where(InvoiceAudit.invoice_id == invoice_id))
        if invoice is None:
            raise ValueError("Invoice audit record was not found.")
        if invoice.review_status != "approved":
            raise ValueError("Only human-approved invoices may be indexed.")
        line_items = session.scalars(
            select(InvoiceLineItem).where(InvoiceLineItem.invoice_id == invoice_id)
            .order_by(InvoiceLineItem.line_number, InvoiceLineItem.id)
        ).all()

    lines = [{
        "line_number": item.line_number,
        "item_code": item.item_code,
        "description": item.description,
        "quantity": float(item.quantity) if item.quantity is not None else None,
        "unit_price": float(item.unit_price) if item.unit_price is not None else None,
        "line_total": float(item.line_total) if item.line_total is not None else None,
    } for item in line_items]
    invoice_text = json.dumps({
        "invoice_number": invoice.invoice_number,
        "vendor_name": invoice.vendor_name,
        "po_number": invoice.po_number,
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "currency": invoice.currency,
        "total_amount": float(invoice.total_amount) if invoice.total_amount is not None else None,
        "line_items": lines,
        "extracted_raw": invoice.extracted_raw,
    }, ensure_ascii=False, indent=2)
    audit_report_text = json.dumps(
        invoice.audit_report or {
            "invoice_id": invoice.invoice_id,
            "validation_status": invoice.validation_status,
            "recommendation": invoice.recommendation,
            "review_status": invoice.review_status,
            "review_notes": invoice.review_notes,
        },
        ensure_ascii=False,
        indent=2,
    )

    from rag_factory import create_rag_graph
    graph, qdrant = create_rag_graph()
    try:
        result = graph.invoke({
            "mode": "index",
            "invoice": {
                "invoice_id": invoice.invoice_id,
                "invoice_text": invoice_text,
                "audit_report_text": audit_report_text,
                "vendor": invoice.vendor_name or "Unknown vendor",
                "language": invoice.source_language or "unknown",
                "invoice_number": invoice.invoice_number,
            },
        })
        return dict(result.get("output") or {})
    finally:
        qdrant.close()


def list_approved_invoices() -> list[dict[str, Any]]:
    """Return the database-backed invoice list eligible for chatbot retrieval."""
    init_db()
    with SessionLocal() as session:
        invoices = session.scalars(
            select(InvoiceAudit)
            .where(InvoiceAudit.review_status == "approved")
            .order_by(InvoiceAudit.processed_at.desc())
        ).all()
        return [{
            "invoice_id": invoice.invoice_id,
            "invoice_number": invoice.invoice_number or "",
            "vendor_name": invoice.vendor_name or "Unknown vendor",
            "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else "",
        } for invoice in invoices]
