from langgraph.graph import StateGraph, START, END

from schemas.invoice_state import InvoiceState

from agents.monitoring_agent import monitor_agent
from agents.extraction_agent import extractor_agent
from agents.translation_agent import translation_agent
from agents.structured_extraction_agent import structured_extraction_agent
from agents.humanreviewagent import human_review_agent
from agents.data_validation_agent import data_validation_agent
from agents.business_validation_agent import business_validation_agent
from agents.reporting_agent import reporting_node

from agents.monitoring_agent import update_processing_status


def route_after_monitor(state: InvoiceState):
    """Stop workflow if the uploaded file is a duplicate."""

    if state.get("is_duplicate"):
        return END

    return "extractor"


def route_after_extraction(state: InvoiceState):
    """Continue only if text extraction succeeds."""

    if state.get("extraction_status") != "success":
        return "failed"

    return "translator"


def route_after_translation(state: InvoiceState):
    """Continue only if translation succeeds or is unnecessary."""

    if state.get("translation_status") not in {
        "success", "not_required"
    }:
        if state.get("translation_status") == "review_required":
            return "reporting"
        return "failed"

    return "structured_extractor"


def route_after_structured_extraction(state: InvoiceState):
    """Run data validation after successful structured extraction."""

    if state.get("structured_extraction_status") != "success":
        return "failed"

    return "data_validation"


def route_after_data_validation(state: InvoiceState):
    """Always run business validation so ERP findings are included."""

    return "business_validation"


def route_after_business_validation(state: InvoiceState):
    """Always generate a report before finalizing or human review."""

    return "reporting"


def route_after_reporting(state: InvoiceState):
    """Send failed validation results to human review, and approved invoices to finalize."""

    if state.get("human_review_required"):
        return "human_review"

    return "finalize"


def mark_failed(state: InvoiceState) -> dict:
    """Mark the registered invoice as failed."""

    checksum = state.get("file_checksum")

    if checksum:
        update_processing_status(checksum, "failed")

    return {
        "persistence_status": "failed"
    }


def finalize_validation(state: InvoiceState) -> dict:
    """Set the final validation status and persistence status."""

    checksum = state.get("file_checksum")

    data_passed = state.get("data_validation_passed") is True
    business_passed = state.get("business_validation_passed") is True
    human_review_required = state.get("human_review_required") is True

    if human_review_required:
        validation_status = "human_review_required"
        persistence_status = "pending_review"
    elif data_passed and business_passed:
        validation_status = "passed"
        persistence_status = "success"
        if checksum:
            update_processing_status(checksum, "completed")
    else:
        validation_status = "human_review_required"
        persistence_status = "pending_review"

    return {
        "validation_status": validation_status,
        "persistence_status": persistence_status,
    }


def build_workflow():

    builder = StateGraph(InvoiceState)

    # Register agents
    builder.add_node("monitor", monitor_agent)
    builder.add_node("extractor", extractor_agent)
    builder.add_node("translator", translation_agent)
    builder.add_node(
        "structured_extractor",
        structured_extraction_agent
    )
    builder.add_node("human_review", human_review_agent)
    builder.add_node("data_validation", data_validation_agent)
    builder.add_node("business_validation", business_validation_agent)
    builder.add_node("reporting", reporting_node)
    builder.add_node("finalize", finalize_validation)
    builder.add_node("failed", mark_failed)

    # Starting point
    builder.add_edge(START, "monitor")

    # Monitoring: stop if duplicate
    builder.add_conditional_edges(
        "monitor",
        route_after_monitor,
        {
            END: END,
            "extractor": "extractor"
        }
    )

    # Extraction routing
    builder.add_conditional_edges(
        "extractor",
        route_after_extraction,
        {
            "translator": "translator",
            "failed": "failed"
        }
    )

    # Translation routing
    builder.add_conditional_edges(
        "translator",
        route_after_translation,
        {
            "structured_extractor": "structured_extractor",
            "reporting": "reporting",
            "failed": "failed"
        }
    )

    # Structured extraction routing
    builder.add_conditional_edges(
        "structured_extractor",
        route_after_structured_extraction,
        {
            "data_validation": "data_validation",
            "failed": "failed"
        }
    )

    # Data validation is always followed by ERP/business validation.
    builder.add_conditional_edges(
        "data_validation",
        route_after_data_validation,
        {
            "business_validation": "business_validation"
        }
    )

    builder.add_edge("business_validation", "reporting")
    builder.add_conditional_edges(
        "reporting",
        route_after_reporting,
        {
            "human_review": "human_review",
            "finalize": "finalize"
        }
    )
    builder.add_edge("human_review", "finalize")
    builder.add_edge("finalize", END)

    # Failure handling
    builder.add_edge("failed", END)

    return builder.compile()


invoice_workflow = build_workflow()
