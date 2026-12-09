from typing import TypedDict, Any


class InvoiceState(TypedDict, total=False):

    # File information
    file_path: str
    document_id: str

    # Monitoring Agent
    filename: str
    file_type: str
    file_size: int
    monitor_status: str
    file_checksum: str
    is_duplicate: bool
    duplicate_of: str

    # Extraction Agent
    extracted_text: str
    extraction_method: str
    extraction_status: str

    # Translation Agent
    detected_language: str
    language_confidence: float
    translated_text: str
    translation_confidence: float
    translation_status: str
    translation_error: str

    # Structured Extraction Agent
    invoice_number: str
    vendor_name: str
    po_number: str
    invoice_date: str
    currency: str
    total_amount: float
    extracted_raw: dict[str, Any]
    line_items: list[dict[str, Any]]
    structured_extraction_status: str
    structured_extraction_error: str

    # Workflow / Persistence
    thread_id: str
    persistence_status: str
    processing_status: str
    loop_count:int

    # Data Validation Agent - results
    required_fields_valid: bool
    date_valid: bool
    currency_valid: bool
    total_valid: bool
    line_totals_valid: bool
    data_validation_passed: bool
    data_validation_errors: list[str]
    data_validation_warnings: list[str]
    data_validation_discrepancies: list[dict[str, Any]]
    missing_fields: list[str]

    # Business Validation Agent - ERP data and results
    erp_vendor: dict[str, Any]
    erp_purchase_order: dict[str, Any]
    erp_line_items: list[dict[str, Any]]
    vendor_match: bool
    po_match: bool
    currency_match: bool
    sku_match: bool
    quantity_match: bool
    unit_price_match: bool
    business_validation_passed: bool
    business_validation_errors: list[str]
    business_validation_warnings: list[str]
    missing_erp_records: list[dict[str, Any]]
    erp_lookup_failed: bool

    # Shared validation findings
    discrepancies: list[dict[str, Any]]
    validation_errors: list[str]
    validation_warnings: list[str]

    # Report Generation Agent
    validation_status: str
    recommendation: str
    human_review_required: bool
    audit_score: float
    report: dict[str, Any]
    report_summary: str
    report_path: str
    report_output_dir: str

    # Human Review
    review_status: str
    review_decision: str
    review_notes: str
    reviewed_by: str
    review_iteration: int
    review_corrections: dict[str, Any]
    review_error: str

    # Workflow / Persistence
    thread_id: str
    persistence_status: str
    loop_count:int
