
import uuid

from workflow import invoice_workflow


initial_state = {
    "file_path": "AIInvoiceAuditor/data/incoming/Actual_invoice.pdf",
    "thread_id": str(uuid.uuid4())
}

try:
    result = invoice_workflow.invoke(initial_state)

    print("\n========== INVOICE AUDITOR ==========")

    print("\n--- Monitoring ---")
    print("Status:", result.get("monitor_status"))
    print("Filename:", result.get("filename"))
    print("Checksum:", result.get("file_checksum"))

    if result.get("is_duplicate"):
        print("Duplicate of:", result.get("duplicate_of"))

    else:
        print("\n--- Extraction ---")
        print("Status:", result.get("extraction_status"))
        print("Method:", result.get("extraction_method"))

        print("\n--- Translation ---")
        print("Status:", result.get("translation_status"))
        print("Language:", result.get("detected_language"))

        print("\n--- Structured Extraction ---")
        print("Status:", result.get("structured_extraction_status"))
        print("Persistence:", result.get("persistence_status"))

        if result.get("structured_extraction_status") == "success":

            print("\nInvoice Details:")

            fields = [
                "invoice_number",
                "vendor_name",
                "po_number",
                "invoice_date",
                "currency",
                "total_amount"
            ]

            for field in fields:
                print(f"{field}: {result.get(field)}")

            print("\nLine Items:")

            for item in result.get("line_items", []):
                print(item)

        else:
            print(
                "Error:",
                result.get("structured_extraction_error")
            )

except Exception as e:
    print(f"\nWorkflow execution failed: {e}")
