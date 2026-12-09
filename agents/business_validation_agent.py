from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from agents.erp_client import ERPClientError, erp_client
from app_config import load_validation_rules


AMOUNT_TOLERANCE = Decimal("0.01")
QUANTITY_TOLERANCE = Decimal("0.0001")

_rules = load_validation_rules()
_tolerances = _rules.get("tolerances", {})
PRICE_TOLERANCE_PERCENT = Decimal(str(_tolerances.get("price_difference_percent", 5)))
QUANTITY_TOLERANCE_PERCENT = Decimal(str(_tolerances.get("quantity_difference_percent", 0)))
TAX_TOLERANCE_PERCENT = Decimal(str(_tolerances.get("tax_difference_percent", 2)))


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().strip().split())


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, TypeError, ValueError):
        return None


def _first(item: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if item.get(key) is not None:
            return item[key]
    return None


def _sku(item: dict[str, Any]) -> str:
    return _norm(_first(item, "sku", "sku_code", "product_code", "item_code"))


def _description(item: dict[str, Any]) -> str:
    return _norm(_first(item, "description", "item_description", "name"))


def _add(discrepancies: list[dict[str, Any]], kind: str, message: str,
         severity: str = "high", details: dict[str, Any] | None = None) -> None:
    discrepancies.append({
        "type": kind,
        "severity": severity,
        "message": message,
        "details": details or {},
        "status": "open",
    })


def business_validate(state: dict[str, Any]) -> dict[str, Any]:
    """Cross-check vendor, PO, currency, SKU and PO line values using the ERP API."""
    errors: list[str] = []
    warnings: list[str] = []
    discrepancies: list[dict[str, Any]] = []
    missing_erp_records: list[dict[str, Any]] = []
    lookup_failed = False

    vendor_name = str(state.get("vendor_name") or "").strip()
    po_number = str(state.get("po_number") or "").strip()
    invoice_currency = str(state.get("currency") or "").strip().upper()
    invoice_items = state.get("line_items") or []
    invoice_items = [item for item in invoice_items if isinstance(item, dict)]

    vendor: dict[str, Any] | None = None
    purchase_order: dict[str, Any] | None = None
    vendor_match = False
    po_match = False
    currency_match = False
    sku_match = True
    quantity_match = True
    unit_price_match = True

    if vendor_name:
        try:
            vendor = state.get("erp_vendor") or erp_client.find_vendor(vendor_name)
        except ERPClientError as exc:
            lookup_failed = True
            errors.append(f"ERP vendor lookup failed: {exc}")
            _add(discrepancies, "erp_vendor_lookup_failed", errors[-1])
        if not vendor:
            message = f"Vendor '{vendor_name}' was not found in ERP."
            errors.append(message)
            missing_erp_records.append({"record_type": "vendor", "name": vendor_name, "message": message})
            _add(discrepancies, "vendor_not_found", message, details={
                "actual": vendor_name,
                "expected": "Matching ERP vendor record",
            })
        else:
            erp_vendor_name = _first(vendor, "vendor_name", "name")
            vendor_match = _norm(vendor_name) == _norm(erp_vendor_name)
            if not vendor_match:
                message = f"Invoice vendor '{vendor_name}' does not match ERP vendor '{erp_vendor_name}'."
                errors.append(message)
                _add(discrepancies, "vendor_mismatch", message, details={
                    "invoice_vendor": vendor_name, "erp_vendor": erp_vendor_name
                })
    else:
        errors.append("Vendor name is unavailable; ERP vendor validation was skipped.")
        _add(discrepancies, "vendor_missing_for_erp", errors[-1])

    if po_number:
        try:
            purchase_order = state.get("erp_purchase_order") or erp_client.get_purchase_order(po_number)
        except ERPClientError as exc:
            lookup_failed = True
            errors.append(f"ERP purchase-order lookup failed: {exc}")
            _add(discrepancies, "erp_po_lookup_failed", errors[-1])
        if not purchase_order:
            message = f"Purchase order '{po_number}' was not found in ERP."
            errors.append(message)
            missing_erp_records.append({"record_type": "purchase_order", "po_number": po_number, "message": message})
            _add(discrepancies, "purchase_order_not_found", message)
        else:
            po_match = _norm(_first(purchase_order, "po_number", "number")) == _norm(po_number)
            if not po_match:
                message = f"ERP purchase-order number does not match invoice PO '{po_number}'."
                errors.append(message)
                _add(discrepancies, "purchase_order_mismatch", message)

            if vendor and purchase_order.get("vendor_id") and vendor.get("vendor_id"):
                if _norm(purchase_order["vendor_id"]) != _norm(vendor["vendor_id"]):
                    message = "Purchase order belongs to a different vendor than the invoice."
                    errors.append(message)
                    vendor_match = False
                    _add(discrepancies, "purchase_order_vendor_mismatch", message, details={
                        "po_vendor_id": purchase_order["vendor_id"],
                        "invoice_vendor_id": vendor["vendor_id"],
                    })
    else:
        message = "PO number is missing; purchase-order validation cannot be completed."
        errors.append(message)
        _add(discrepancies, "purchase_order_missing", message)

    if vendor:
        erp_currency = str(_first(vendor, "currency") or "").strip().upper()
        po_currency = str(_first(purchase_order or {}, "currency") or "").strip().upper()
        if erp_currency and invoice_currency:
            currency_match = erp_currency == invoice_currency
            if po_currency:
                currency_match = currency_match and po_currency == invoice_currency
            if not currency_match:
                if po_currency and po_currency != invoice_currency:
                    message = f"Invoice currency '{invoice_currency}' differs from purchase-order currency '{po_currency}'."
                    details = {"invoice_currency": invoice_currency, "po_currency": po_currency}
                else:
                    message = f"Invoice currency '{invoice_currency}' differs from vendor ERP currency '{erp_currency}'."
                    details = {"invoice_currency": invoice_currency, "erp_currency": erp_currency}
                errors.append(message)
                _add(discrepancies, "currency_mismatch", message, details=details)
        else:
            warnings.append("Currency could not be fully checked because ERP currency or invoice currency is missing.")
    else:
        warnings.append("Currency comparison skipped because the ERP vendor record is unavailable.")

    po_items = purchase_order.get("line_items", []) if purchase_order else []
    if purchase_order and invoice_items:
        used_po_indexes: set[int] = set()
        for index, invoice_item in enumerate(invoice_items, start=1):
            invoice_sku = _sku(invoice_item)
            invoice_desc = _description(invoice_item)
            match_index = None

            for po_index, po_item in enumerate(po_items):
                if po_index in used_po_indexes or not isinstance(po_item, dict):
                    continue
                po_sku = _sku(po_item)
                po_desc = _description(po_item)
                if (invoice_sku and po_sku and invoice_sku == po_sku) or (
                    not invoice_sku and invoice_desc and invoice_desc == po_desc
                ):
                    match_index = po_index
                    break

            if match_index is None:
                sku_match = False
                message = f"Invoice line item {index} could not be matched to a PO line."
                errors.append(message)
                _add(discrepancies, "po_line_not_found", message, details={"line": index, "sku": invoice_sku, "description": invoice_desc})
                continue

            used_po_indexes.add(match_index)
            po_item = po_items[match_index]

            invoice_qty = _decimal(_first(invoice_item, "quantity", "qty"))
            po_qty = _decimal(_first(po_item, "quantity", "qty"))
            if invoice_qty is not None and po_qty is not None:
                quantity_difference = abs(invoice_qty - po_qty)
                allowed_quantity = abs(po_qty) * QUANTITY_TOLERANCE_PERCENT / Decimal("100")
                if quantity_difference > allowed_quantity:
                    quantity_match = False
                    message = f"Quantity mismatch for invoice line item {index}: invoice {invoice_qty}, PO {po_qty}."
                    errors.append(message)
                    _add(discrepancies, "quantity_mismatch", message, severity="medium", details={
                        "line": index,
                        "actual": str(invoice_qty),
                        "expected": str(po_qty),
                        "deviation": str(quantity_difference),
                    })

            invoice_price = _decimal(_first(invoice_item, "unit_price", "price"))
            po_price = _decimal(_first(po_item, "unit_price", "price"))
            if invoice_price is not None and po_price is not None:
                price_difference = abs(invoice_price - po_price)
                allowed_price = abs(po_price) * PRICE_TOLERANCE_PERCENT / Decimal("100")
                if price_difference > allowed_price:
                    unit_price_match = False
                    message = f"Unit-price mismatch for invoice line item {index}: invoice {invoice_price}, PO {po_price}."
                    errors.append(message)
                    _add(discrepancies, "unit_price_mismatch", message, details={
                        "line": index,
                        "actual": str(invoice_price),
                        "expected": str(po_price),
                        "deviation": str(price_difference),
                    })

    elif purchase_order and not invoice_items:
        sku_match = quantity_match = unit_price_match = False
        message = "Invoice has no line items to compare with the purchase order."
        errors.append(message)
        _add(discrepancies, "invoice_line_items_missing", message)

    business_passed = (
        vendor_match and po_match and currency_match and sku_match
        and quantity_match and unit_price_match and not errors
        and not lookup_failed and not missing_erp_records
    )

    all_discrepancies = list(state.get("discrepancies") or []) + discrepancies
    return {
        "erp_vendor": vendor or {},
        "erp_purchase_order": purchase_order or {},
        "erp_line_items": po_items,
        "vendor_match": vendor_match,
        "po_match": po_match,
        "currency_match": currency_match,
        "sku_match": sku_match,
        "quantity_match": quantity_match,
        "unit_price_match": unit_price_match,
        "business_validation_passed": business_passed,
        "business_validation_errors": errors,
        "business_validation_warnings": warnings,
        "missing_erp_records": missing_erp_records,
        "erp_lookup_failed": lookup_failed,
        "discrepancies": all_discrepancies,
        "validation_errors": list(dict.fromkeys(list(state.get("validation_errors") or []) + errors)),
        "validation_warnings": list(dict.fromkeys(list(state.get("validation_warnings") or []) + warnings)),
        "human_review_required": bool(state.get("human_review_required") or not business_passed),
        "processing_status": "business_validation_complete",
    }


def business_validation_agent(state: dict[str, Any]) -> dict[str, Any]:
    return business_validate(state)
