from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
import json

from sqlalchemy import select

from database import SessionLocal, init_db
from models.invoice_audit import InvoiceAudit, InvoiceDiscrepancy
from app_config import load_validation_rules


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, set):
        return list(value)
    return str(value)


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=_json_default))


def _unique(*groups: Any) -> list[str]:
    result: list[str] = []
    for group in groups:
        if isinstance(group, list):
            for value in group:
                message = str(value).strip()
                if message and message not in result:
                    result.append(message)
    return result


def generate_report(state: dict[str, Any]) -> dict[str, Any]:
    """Create the report object and optionally write a JSON report file."""
    discrepancies = [
        item for item in (state.get("discrepancies") or [])
        if isinstance(item, dict)
    ]
    unresolved = [
        item for item in discrepancies
        if str(item.get("status") or "open").lower() not in {"resolved", "closed", "dismissed"}
    ]

    errors = _unique(
        state.get("validation_errors"),
        state.get("data_validation_errors"),
        state.get("business_validation_errors"),
        state.get("errors"),
    )
    warnings = _unique(
        state.get("validation_warnings"),
        state.get("data_validation_warnings"),
        state.get("business_validation_warnings"),
        state.get("warnings"),
    )

    data_passed = state.get("data_validation_passed") is True
    business_passed = state.get("business_validation_passed") is True
    rules = load_validation_rules()
    threshold = float(rules.get("validation_policies", {}).get("auto_approve_confidence_threshold", 0.95))
    translation_confidence = float(state.get("translation_confidence") if state.get("translation_confidence") is not None else 1.0)
    if state.get("is_duplicate"):
        status, recommendation, review_required = "duplicate", "reject", False
    elif (
        data_passed
        and business_passed
        and not unresolved
        and translation_confidence >= threshold
    ):
        status, recommendation, review_required = "approved", "approve", True
    else:
        status, recommendation, review_required = "manual_review", "manual_review", True

    checks = [
        state.get("required_fields_valid"),
        state.get("date_valid"),
        state.get("currency_valid"),
        state.get("total_valid"),
        state.get("line_totals_valid"),
        state.get("vendor_match"),
        state.get("po_match"),
        state.get("currency_match"),
        state.get("sku_match"),
        state.get("quantity_match"),
        state.get("unit_price_match"),
    ]
    known_checks = [value for value in checks if isinstance(value, bool)]
    audit_score = round(100 * sum(known_checks) / len(known_checks), 2) if known_checks else 0.0

    invoice = {
        "document_id": state.get("document_id"),
        "filename": state.get("filename"),
        "invoice_number": state.get("invoice_number"),
        "vendor_name": state.get("vendor_name"),
        "po_number": state.get("po_number"),
        "invoice_date": state.get("invoice_date"),
        "currency": state.get("currency"),
        "total_amount": state.get("total_amount"),
        "line_items": state.get("line_items") or [],
    }

    report = {
        "report_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "document_id": state.get("document_id"),
        "filename": state.get("filename"),
        "validation_status": status,
        "recommendation": recommendation,
        "audit_score": audit_score,
        "invoice": invoice,
        "validation": {
            "data_validation_passed": state.get("data_validation_passed"),
            "business_validation_passed": state.get("business_validation_passed"),
            "required_fields_valid": state.get("required_fields_valid"),
            "date_valid": state.get("date_valid"),
            "currency_valid": state.get("currency_valid"),
            "total_valid": state.get("total_valid"),
            "line_totals_valid": state.get("line_totals_valid"),
            "vendor_match": state.get("vendor_match"),
            "po_match": state.get("po_match"),
            "currency_match": state.get("currency_match"),
            "sku_match": state.get("sku_match"),
            "quantity_match": state.get("quantity_match"),
            "unit_price_match": state.get("unit_price_match"),
        },
        "validation_errors": errors,
        "validation_warnings": warnings,
        "discrepancies": discrepancies,
        "unresolved_discrepancies": unresolved,
        "erp": {
            "vendor": state.get("erp_vendor") or {},
            "purchase_order": state.get("erp_purchase_order") or {},
            "missing_records": state.get("missing_erp_records") or [],
            "lookup_failed": bool(state.get("erp_lookup_failed")),
        },
        "extraction": {
            "method": state.get("extraction_method"),
            "status": state.get("extraction_status"),
            "language": state.get("detected_language"),
            "language_confidence": state.get("language_confidence"),
            "translation_status": state.get("translation_status"),
            "translation_confidence": state.get("translation_confidence"),
        },
        "human_review": {
            "required": review_required,
            "decision": state.get("human_decision") or state.get("review_decision"),
            "feedback": state.get("human_feedback") or state.get("review_notes") or [],
        },
    }
    report = _json_safe(report)

    summary = (
        f"Invoice {invoice.get('invoice_number') or '(number unavailable)'}; "
        f"status: {status}; recommendation: {recommendation}; "
        f"audit score: {audit_score}/100; "
        f"unresolved discrepancies: {len(unresolved)}"
    )

    result: dict[str, Any] = {
        "report": report,
        "report_summary": summary,
        "validation_status": status,
        "recommendation": recommendation,
        "human_review_required": review_required,
        "audit_score": audit_score,
        "validation_errors": errors,
        "validation_warnings": warnings,
        "processing_status": "reporting_complete",
    }

    # Optional filesystem output. Set report_output_dir in state to enable it.
    output_dir = state.get("report_output_dir")
    if not output_dir:
        from app_config import REPORT_DIR
        output_dir = str(REPORT_DIR)
    if output_dir:
        directory = Path(str(output_dir))
        directory.mkdir(parents=True, exist_ok=True)
        safe_id = str(state.get("document_id") or state.get("invoice_number") or "invoice")
        safe_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in safe_id)
        report_path = directory / f"{safe_id}_audit_report.json"
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        result["report_path"] = str(report_path)

    return result


def _persist_report_decision(state: dict[str, Any], status: str, recommendation: str, report: dict[str, Any] | None = None) -> None:
    """Keep the persisted invoice audit status aligned with the generated report."""
    document_id = state.get("document_id")
    if not document_id:
        return

    init_db()
    with SessionLocal.begin() as session:
        invoice = session.scalar(
            select(InvoiceAudit).where(InvoiceAudit.invoice_id == document_id)
        )
        if invoice is None:
            from models.processed_file import ProcessedFile
            processed_file = session.scalar(
                select(ProcessedFile).where(ProcessedFile.document_id == document_id)
            )
            if processed_file is None:
                return
            invoice = InvoiceAudit(
                invoice_id=document_id,
                file_path=state.get("file_path"),
                file_checksum=processed_file.file_checksum,
                extraction_method=state.get("extraction_method"),
                raw_extracted_text=state.get("extracted_text"),
                translated_text=state.get("translated_text") or state.get("extracted_text"),
                source_language=state.get("detected_language"),
                translation_confidence=state.get("translation_confidence"),
                review_status="pending_review",
                validation_status=status,
                recommendation=recommendation,
            )
            session.add(invoice)
            session.flush()

        invoice.audit_report = report
        invoice.validation_status = status
        invoice.recommendation = recommendation

        from models.processed_file import ProcessedFile
        processed_file = session.scalar(
            select(ProcessedFile).where(ProcessedFile.file_checksum == invoice.file_checksum)
        )
        if processed_file:
            processed_file.processing_status = "pending_review"

        if status == "approved":
            # Report approval is still provisional until an explicit human decision.
            if invoice.review_status not in {"approved", "rejected", "changes_requested"}:
                invoice.review_status = "pending_review"
        elif status == "manual_review":
            if invoice.review_status not in {"approved", "rejected", "changes_requested"}:
                invoice.review_status = "pending_review"


def _discrepancy_field(item: dict[str, Any]) -> str:
    kind = str(item.get("type") or "discrepancy")
    details = item.get("details") or {}
    field_map = {
        "missing_required_field": str(details.get("field") or "required_field"),
        "invalid_invoice_date": "invoice_date",
        "invalid_currency": "currency",
        "invalid_total_amount": "total_amount",
        "line_total_mismatch": f"line_{details.get('line', '')}_line_total",
        "vendor_mismatch": "vendor_name",
        "purchase_order_mismatch": "po_number",
        "purchase_order_vendor_mismatch": "po_vendor_id",
        "currency_mismatch": "currency",
        "quantity_mismatch": f"line_{details.get('line', '')}_quantity",
        "unit_price_mismatch": f"line_{details.get('line', '')}_unit_price",
        "po_line_not_found": f"line_{details.get('line', '')}_sku",
        "invoice_line_items_missing": "line_items",
    }
    return field_map.get(kind, kind)


def _discrepancy_values(item: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    details = item.get("details") or {}
    kind = str(item.get("type") or "")
    actual = details.get("actual") or details.get("value") or details.get("invoice_vendor") or details.get("invoice_currency") or details.get("actual_quantity")
    expected = details.get("expected") or details.get("erp_vendor") or details.get("po_currency") or details.get("erp_currency") or details.get("po_quantity")
    if kind == "missing_required_field":
        return None, "required", "missing"
    if kind in {"line_total_mismatch", "quantity_mismatch", "unit_price_mismatch"}:
        actual = actual if actual is not None else details.get("actual")
        expected = expected if expected is not None else details.get("expected")
        deviation = str(details.get("deviation") or (
            f"actual={actual}; expected={expected}" if actual is not None and expected is not None else "mismatch"
        ))
        return str(actual) if actual is not None else None, str(expected) if expected is not None else None, deviation
    deviation = str(details.get("deviation") or "mismatch")
    return (str(actual) if actual is not None else None,
            str(expected) if expected is not None else None,
            deviation)


def _persist_discrepancies(invoice_id: str, discrepancies: list[dict[str, Any]]) -> None:
    with SessionLocal.begin() as session:
        old_rows = session.scalars(
            select(InvoiceDiscrepancy).where(InvoiceDiscrepancy.invoice_id == invoice_id)
        ).all()
        for row in old_rows:
            session.delete(row)
        session.flush()
        for item in discrepancies:
            actual, expected, deviation = _discrepancy_values(item)
            session.add(InvoiceDiscrepancy(
                invoice_id=invoice_id,
                field_name=_discrepancy_field(item),
                discrepancy_type=str(item.get("type") or "discrepancy"),
                actual_value=actual,
                expected_value=expected,
                deviation=deviation,
                severity=str(item.get("severity") or "high"),
                message=str(item.get("message") or "Discrepancy detected"),
                status=str(item.get("status") or "open"),
            ))


def _normalize_discrepancies(discrepancies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for item in discrepancies:
        copy_item = dict(item)
        details = item.get("details") or {}
        actual = (
            item.get("actual_value")
            or details.get("actual")
            or details.get("value")
            or details.get("invoice_vendor")
            or details.get("invoice_currency")
            or details.get("actual_quantity")
        )
        expected = (
            item.get("expected_value")
            or details.get("expected")
            or details.get("erp_vendor")
            or details.get("po_currency")
            or details.get("erp_currency")
            or details.get("po_quantity")
        )
        copy_item["actual_value"] = None if actual is None else str(actual)
        copy_item["expected_value"] = None if expected is None else str(expected)
        normalized.append(copy_item)
    return normalized


def reporting_node(state: dict[str, Any]) -> dict[str, Any]:
    result = generate_report(state)
    document_id = state.get("document_id")
    if document_id:
        _persist_discrepancies(document_id, result.get("report", {}).get("discrepancies", []))
    _persist_report_decision(
        state,
        str(result.get("validation_status") or "manual_review"),
        str(result.get("recommendation") or "manual_review"),
        result.get("report"),
    )
    return result
