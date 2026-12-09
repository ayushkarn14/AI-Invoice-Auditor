from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
import re

from app_config import load_validation_rules


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        cleaned = re.sub(r"^[^\d+\-.]+", "", str(value).strip().replace(",", ""))
        cleaned = re.sub(r"[^\d.\-+]+$", "", cleaned)
        return Decimal(cleaned) if cleaned else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not value:
        return None
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _add(discrepancies: list[dict[str, Any]], kind: str, message: str,
         severity: str = "high", details: dict[str, Any] | None = None) -> None:
    discrepancies.append({"type": kind, "severity": severity, "message": message,
                         "details": details or {}, "status": "open"})


def data_validate(state: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    discrepancies: list[dict[str, Any]] = []
    missing_fields: list[str] = []

    rules = load_validation_rules()
    header_rules = rules.get("required_fields", {}).get("header", [])
    required_fields = {
        "invoice_no": "invoice_number", "invoice_date": "invoice_date",
        "vendor_id": "vendor_name", "currency": "currency",
        "total_amount": "total_amount",
    }
    required = [required_fields.get(name, name) for name in header_rules] or [
        "invoice_number", "vendor_name", "invoice_date", "currency", "total_amount"
    ]

    for field in required:
        value = state.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing_fields.append(field)
            message = f"Required field '{field}' is missing."
            errors.append(message)
            _add(discrepancies, "missing_required_field", message, details={"field": field})

    invoice_date = _parse_date(state.get("invoice_date"))
    date_valid = invoice_date is not None
    if state.get("invoice_date") and not date_valid:
        message = f"Invoice date '{state.get('invoice_date')}' is not in a supported date format."
        errors.append(message)
        _add(discrepancies, "invalid_invoice_date", message, details={"value": state.get("invoice_date")})

    accepted = {str(code).upper() for code in rules.get("accepted_currencies", ["USD", "EUR", "INR", "GBP"])}
    raw_currency = str(state.get("currency") or "").strip().upper()
    symbol_map = rules.get("currency_symbol_map", {})
    currency = symbol_map.get(str(state.get("currency") or "").strip(), raw_currency)
    currency_valid = bool(currency) and currency in accepted
    if state.get("currency") and not currency_valid:
        message = f"Currency '{state.get('currency')}' is not accepted."
        errors.append(message)
        _add(discrepancies, "invalid_currency", message, details={"value": state.get("currency")})

    total = _decimal(state.get("total_amount"))
    total_valid = total is not None and total >= 0
    if state.get("total_amount") is not None and not total_valid:
        message = "Invoice total_amount must be a valid non-negative number."
        errors.append(message)
        _add(discrepancies, "invalid_total_amount", message, details={"value": state.get("total_amount")})

    line_items = state.get("line_items")
    if line_items is None:
        line_items = []
    if not isinstance(line_items, list):
        message = "line_items must be a list."
        errors.append(message)
        _add(discrepancies, "invalid_line_items", message)
        line_items = []

    valid_line_items = [item for item in line_items if isinstance(item, dict)]
    if len(valid_line_items) != len(line_items):
        message = "Every line_items entry must be an object."
        errors.append(message)
        _add(discrepancies, "invalid_line_item", message)

    computed_lines = Decimal("0")
    all_lines_calculable = bool(valid_line_items)
    line_totals_valid = True
    for index, item in enumerate(valid_line_items, start=1):
        quantity = _decimal(item.get("quantity", item.get("qty")))
        unit_price = _decimal(item.get("unit_price", item.get("price")))
        line_total = _decimal(item.get("line_total", item.get("amount", item.get("total"))))
        if quantity is None or unit_price is None:
            all_lines_calculable = False
            continue
        expected = quantity * unit_price
        computed_lines += expected
        if line_total is not None and abs(expected - line_total) > Decimal("0.01"):
            line_totals_valid = False
            message = f"Line item {index}: line total does not equal quantity multiplied by unit price."
            errors.append(message)
            _add(discrepancies, "line_total_mismatch", message, details={
                "line": index,
                "actual": str(line_total),
                "expected": str(expected),
                "deviation": str(abs(expected - line_total)),
            })

    if all_lines_calculable and total is not None and abs(computed_lines - total) > Decimal("0.01"):
        warnings.append("The sum of line-item extensions differs from total_amount; tax, freight, discounts, or charges may apply.")

    data_passed = not errors
    return {
        "required_fields_valid": not missing_fields,
        "date_valid": date_valid,
        "currency_valid": currency_valid,
        "total_valid": total_valid,
        "line_totals_valid": line_totals_valid,
        "data_validation_passed": data_passed,
        "data_validation_errors": errors,
        "data_validation_warnings": warnings,
        "missing_fields": missing_fields,
        "data_validation_discrepancies": discrepancies,
        "discrepancies": list(state.get("discrepancies") or []) + discrepancies,
        "validation_errors": list(dict.fromkeys(list(state.get("validation_errors") or []) + errors)),
        "validation_warnings": list(dict.fromkeys(list(state.get("validation_warnings") or []) + warnings)),
        "processing_status": "data_validation_complete",
    }


def data_validation_agent(state: dict[str, Any]) -> dict[str, Any]:
    return data_validate(state)
