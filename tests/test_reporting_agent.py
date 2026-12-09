from langgraph.graph import END
from agents.reporting_agent import generate_report
from workflow import route_after_monitor, route_after_reporting, route_after_extraction


def base_state(**overrides):
    state = {
        "document_id": "doc-1",
        "filename": "invoice.pdf",
        "invoice_number": "INV-001",
        "vendor_name": "Acme Ltd",
        "po_number": "PO-001",
        "currency": "USD",
        "total_amount": "100.00",
        "line_items": [{"sku": "SKU-1", "quantity": 1, "unit_price": 100, "line_total": 100}],
        "data_validation_passed": True,
        "business_validation_passed": True,
        "discrepancies": [],
        "required_fields_valid": True,
        "date_valid": True,
        "currency_valid": True,
        "total_valid": True,
        "line_totals_valid": True,
        "vendor_match": True,
        "po_match": True,
        "currency_match": True,
        "sku_match": True,
        "quantity_match": True,
        "unit_price_match": True,
    }
    state.update(overrides)
    return state


def test_generate_approved_report():
    result = generate_report(base_state())

    assert result["validation_status"] == "approved"
    assert result["recommendation"] == "approve"
    assert result["human_review_required"] is True
    assert result["audit_score"] == 100.0
    assert result["report"]["validation_status"] == "approved"


def test_generate_manual_review_report():
    result = generate_report(base_state(
        data_validation_passed=False,
        discrepancies=[{"type": "missing_field", "status": "open", "message": "Missing date"}],
    ))

    assert result["validation_status"] == "manual_review"
    assert result["recommendation"] == "manual_review"
    assert result["human_review_required"] is True
    assert len(result["report"]["unresolved_discrepancies"]) == 1


def test_generate_duplicate_report():
    result = generate_report(base_state(is_duplicate=True))

    assert result["validation_status"] == "duplicate"
    assert result["recommendation"] == "reject"
    assert result["human_review_required"] is False


def test_routing_helpers():
    assert route_after_monitor(base_state(is_duplicate=True)) == END
    assert route_after_monitor(base_state(is_duplicate=False)) == "extractor"
    assert route_after_extraction(base_state(extraction_status="success")) == "translator"
    assert route_after_extraction(base_state(extraction_status="failed")) == "failed"


def test_reporting_routes_manual_review_and_approval():
    assert route_after_reporting(base_state(human_review_required=True)) == "human_review"
    assert route_after_reporting(base_state(human_review_required=False)) == "finalize"


def test_complete_approved_validation_chain():
    from agents.data_validation_agent import data_validate
    from agents.business_validation_agent import business_validate
    from workflow import finalize_validation

    state = base_state(invoice_date="2026-11-23", is_duplicate=False)
    state.update(data_validate(state))
    state.update(business_validate({
        **state,
        "erp_vendor": {"vendor_id": "V-1", "vendor_name": "Acme Ltd", "currency": "USD"},
        "erp_purchase_order": {
            "po_number": "PO-001",
            "vendor_id": "V-1",
            "line_items": [{"sku": "SKU-1", "quantity": 1, "unit_price": 100}],
        },
    }))

    state.update(generate_report(state))
    state.update(finalize_validation(state))

    assert state["validation_status"] == "human_review_required"
    assert state["persistence_status"] == "pending_review"
    assert state["recommendation"] == "approve"


def test_complete_manual_review_validation_chain():
    from agents.data_validation_agent import data_validate
    from agents.business_validation_agent import business_validate
    from workflow import finalize_validation

    state = base_state(invoice_date="2026-11-23", currency="XYZ", is_duplicate=False)
    state.update(data_validate(state))
    state.update(business_validate(state))

    state.update(generate_report(state))
    assert route_after_reporting(state) == "human_review"
    state.update(finalize_validation(state))

    assert state["validation_status"] == "human_review_required"
    assert state["persistence_status"] == "pending_review"
    assert state["recommendation"] == "manual_review"


def test_report_normalizes_discrepancy_actual_expected_values():
    result = generate_report(base_state(
        data_validation_passed=False,
        discrepancies=[
            {
                "type": "line_total_mismatch",
                "severity": "high",
                "message": "Line item 1: line total mismatch.",
                "details": {"actual": "99.00", "expected": "100.00"},
                "status": "open",
            },
            {
                "type": "vendor_not_found",
                "severity": "high",
                "message": "Vendor was not found in ERP.",
                "details": {"actual": "BLUE LOGISTIC VIETNAM", "expected": "Matching ERP vendor record"},
                "status": "open",
            },
        ],
    ))

    discrepancies = result["report"]["discrepancies"]
    assert discrepancies[0]["details"]["actual"] == "99.00"
    assert discrepancies[0]["details"]["expected"] == "100.00"
    assert discrepancies[1]["details"]["actual"] == "BLUE LOGISTIC VIETNAM"
    assert discrepancies[1]["details"]["expected"] == "Matching ERP vendor record"
