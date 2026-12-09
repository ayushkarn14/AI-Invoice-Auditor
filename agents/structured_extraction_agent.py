import json
import re

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from litellm import completion
from sqlalchemy import select

from schemas.invoice_state import InvoiceState
from database import SessionLocal, init_db

from models.invoice_audit import InvoiceAudit, InvoiceLineItem
from models.processed_file import ProcessedFile


STRUCTURED_EXTRACTION_MODEL = "bedrock/global.amazon.nova-2-lite-v1:0"

PROMPT = """
You are an invoice data extraction system.

Extract structured information from the complete invoice provided.

Extract the following invoice-level fields:

- invoice_number
- vendor_name
- po_number
- invoice_date
- currency
- total_amount

Also extract every invoice line item with:

- line_number
- item_code
- description
- quantity
- unit_price
- line_total

Instructions:

1. Extract information only when explicitly available.
2. Use null for missing or unavailable fields.
3. Never invent or calculate missing values.
4. Preserve invoice numbers, PO numbers and item codes exactly.
5. Dates should use YYYY-MM-DD format where possible.
6. Currency should use its three-letter ISO code when identifiable.
7. Numeric fields must contain numbers, not formatted strings.
8. Extract every line item separately.
9. Preserve English descriptions from the translated invoice.
10. Do not merge multiple line items.
11. Store additional extracted invoice information that does not
    fit the specified fields inside extracted_raw.
12. Return valid JSON only. Do not use Markdown fences.

Required JSON structure:

{
    "invoice_number": null,
    "vendor_name": null,
    "po_number": null,
    "invoice_date": null,
    "currency": null,
    "total_amount": null,
    "extracted_raw": {},
    "line_items": [
        {
            "line_number": null,
            "item_code": null,
            "description": null,
            "quantity": null,
            "unit_price": null,
            "line_total": null
        }
    ]
}
"""


def to_decimal(value: Any) -> Decimal | None:
    """Convert a numeric value into Decimal."""

    if value is None or value == "":
        return None

    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def extract_structured_data(text: str) -> dict:
    """Extract structured invoice data using the configured LLM."""

    response = completion(
        model=STRUCTURED_EXTRACTION_MODEL,
        messages=[
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": text}
        ],
        temperature=0,
        max_tokens=4096
    )

    content = response.choices[0].message.content

    if not content:
        raise ValueError("Empty response from the LLM.")

    content = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        content.strip()
    )

    data = json.loads(content)

    if not isinstance(data, dict):
        raise ValueError("LLM response must be a JSON object.")

    if not isinstance(data.get("line_items", []), list):
        raise ValueError("line_items must be a list.")

    if not isinstance(data.get("extracted_raw") or {}, dict):
        raise ValueError("extracted_raw must be a JSON object.")

    return data


def mark_file_failed(checksum: str | None) -> None:
    """Mark the registered file as failed."""

    if not checksum:
        return

    with SessionLocal.begin() as session:
        record = session.scalar(
            select(ProcessedFile).where(
                ProcessedFile.file_checksum == checksum
            )
        )

        if record:
            record.processing_status = "failed"


def structured_extraction_agent(
    state: InvoiceState
) -> dict[str, Any]:
    """
    1. Extract structured invoice data.
    2. Insert invoice information into invoice_audit.
    3. Insert line items into invoice_line_items.
    4. Mark the file as completed.
    """

    checksum = state.get("file_checksum")

    try:
        translated_text = state.get("translated_text") or ""

        if not translated_text.strip():
            raise ValueError("Translated invoice text is empty.")

        document_id = state.get("document_id")

        if not document_id or not checksum:
            raise ValueError("Missing document ID or file checksum.")

        # Step 1: Extract structured data.
        data = extract_structured_data(translated_text)

        # Step 2: Convert invoice date.
        invoice_date = data.get("invoice_date")
        if isinstance(invoice_date, str) and invoice_date:
            try:
                invoice_date = date.fromisoformat(invoice_date[:10])
            except ValueError:
                invoice_date = None

        # Step 3: Prepare invoice fields.
        line_items = data.get("line_items", [])

        invoice_fields = {
            "invoice_number": data.get("invoice_number"),
            "vendor_name": data.get("vendor_name"),
            "po_number": data.get("po_number"),
            "invoice_date": invoice_date,
            "currency": data.get("currency"),
            "total_amount": to_decimal(data.get("total_amount"))
        }

        # Step 4: Save invoice and line items in one transaction.
        with SessionLocal.begin() as session:

            existing_invoice = session.scalar(
                select(InvoiceAudit).where(
                    InvoiceAudit.invoice_id == document_id
                )
            )

            if existing_invoice:
                invoice = existing_invoice
                invoice.file_path = state.get("file_path")
                invoice.file_checksum = checksum
                invoice.extraction_method = state.get("extraction_method")
                invoice.raw_extracted_text = state.get("extracted_text")
                invoice.translated_text = translated_text
                invoice.source_language = state.get("detected_language")
                invoice.translation_confidence = to_decimal(state.get("translation_confidence"))
                invoice.invoice_number = invoice_fields["invoice_number"]
                invoice.vendor_name = invoice_fields["vendor_name"]
                invoice.po_number = invoice_fields["po_number"]
                invoice.invoice_date = invoice_fields["invoice_date"]
                invoice.currency = invoice_fields["currency"]
                invoice.total_amount = invoice_fields["total_amount"]
                invoice.extracted_raw = data.get("extracted_raw") or {}
                old_items = session.scalars(select(InvoiceLineItem).where(InvoiceLineItem.invoice_id == document_id)).all()
                for old_item in old_items:
                    session.delete(old_item)
                session.flush()
            else:
                processed_file = session.scalar(
                    select(ProcessedFile).where(
                        ProcessedFile.file_checksum == checksum
                    )
                )

                if processed_file:
                    processed_file.processing_status = "processing"

                invoice = InvoiceAudit(
                    invoice_id=document_id,
                    file_path=state.get("file_path"),
                    file_checksum=checksum,
                    extraction_method=state.get("extraction_method"),
                    raw_extracted_text=state.get("extracted_text"),
                    translated_text=translated_text,
                    source_language=state.get("detected_language"),
                    translation_confidence=to_decimal(state.get("translation_confidence")),
                    **invoice_fields,
                    extracted_raw=data.get("extracted_raw") or {},
                    thread_id=state.get("thread_id"),
                    review_status="pending_review",
                    review_decision=None,
                    review_iteration=0,
                    validation_status="pending_review",
                    recommendation="human_review_required",
                )
                session.add(invoice)

            for item in line_items:
                if not isinstance(item, dict):
                    continue
                line_number = item.get("line_number")
                if line_number is not None:
                    try:
                        line_number = int(line_number)
                    except (TypeError, ValueError):
                        line_number = None

                session.add(InvoiceLineItem(
                    invoice_id=document_id,
                    line_number=line_number,
                    item_code=item.get("item_code"),
                    description=item.get("description"),
                    quantity=to_decimal(item.get("quantity")),
                    unit_price=to_decimal(item.get("unit_price")),
                    line_total=to_decimal(item.get("line_total")),
                ))

            processed_file = session.scalar(select(ProcessedFile).where(ProcessedFile.file_checksum == checksum))
            if processed_file:
                processed_file.processing_status = "processing"

        return {
            **invoice_fields,
            "extracted_raw": data.get("extracted_raw") or {},
            "line_items": line_items,
            "structured_extraction_status": "success",
            "structured_extraction_error": "",
            "persistence_status": "pending_review",
            "review_status": "pending_review",
            "review_decision": None,
            "review_iteration": 0,
            "review_error": "",
        }

    except Exception as error:
        try:
            mark_file_failed(checksum)
        except Exception:
            pass
        return {
            "structured_extraction_status": "failed",
            "structured_extraction_error": str(error),
            "persistence_status": "failed",
        }
