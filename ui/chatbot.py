import base64
import html
import os
from pathlib import Path
import sys

import pandas as pd
import requests
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database import init_db
from agents.humanreviewagent import (
    list_approved_invoices,
    list_review_queue,
    submit_human_review,
)


st.set_page_config(
    page_title="InvoiceIQ | AI Invoice Auditor",
    page_icon="🧾",
    layout="wide",
    initial_sidebar_state="expanded",
)


CUSTOM_CSS = """
<style>
[data-testid="stAppViewContainer"] { background: #f6f8fb; }
[data-testid="stSidebar"] { background: #ffffff; border-right: 1px solid #e8edf4; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] { color: #1f2937; }
[data-testid="stHeader"] { background: rgba(246,248,251,0.85); }
.block-container { max-width: 1180px; padding-top: 2rem; padding-bottom: 3rem; }
.brand-mark { width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
              background: #2457d6; color: white; font-size: 20px; box-shadow: 0 6px 16px rgba(36,87,214,.18); }
.brand-row { display:flex; align-items:center; gap:12px; margin: 4px 0 18px 4px; }
.brand-name { font-size:20px; font-weight:750; color:#172033; line-height:1.1; }
.brand-subtitle { font-size:12px; color:#7b8497; margin-top:3px; }
.page-eyebrow { color:#2457d6; font-size:12px; font-weight:750; text-transform:uppercase; letter-spacing:.08em; }
.page-title { color:#172033; font-size:34px; font-weight:780; margin:2px 0 4px; }
.page-caption { color:#697386; font-size:15px; margin-bottom:20px; }
.soft-card { background:#ffffff; border:1px solid #e8edf4; border-radius:16px; padding:18px;
             box-shadow:0 4px 16px rgba(31,41,55,.035); }
.metric-card { background:#ffffff; border:1px solid #e8edf4; border-radius:14px; padding:16px; min-height:110px; }
.metric-label { color:#7b8497; font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:.06em; }
.metric-value { color:#172033; font-size:28px; font-weight:780; margin-top:8px; }
.status-pill { display:inline-block; border-radius:999px; padding:5px 10px; font-size:12px; font-weight:700; }
.status-review { background:#fff4dc; color:#9a6700; }
.status-approved { background:#dcf5e7; color:#207a48; }
.status-rejected { background:#fde2e2; color:#a83b3b; }
.status-changes { background:#e7efff; color:#315da8; }
.demo-banner { background:#eef4ff; border:1px solid #d6e2fb; color:#3c5688; border-radius:12px;
               padding:12px 14px; margin:10px 0 18px; font-size:13px; }
.review-row { border-bottom:1px solid #edf0f5; padding:12px 4px; }
.review-row:last-child { border-bottom:none; }
.placeholder-chart { height:230px; border:1px dashed #d8dfeb; border-radius:14px; background:#fbfcfe;
                     display:grid; place-items:center; color:#98a1b2; }
[data-testid="stChatMessage"] { background:#ffffff; border:1px solid #edf0f5; border-radius:14px; }
[data-testid="stChatInput"] textarea { border-radius:12px !important; }
</style>
"""

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = [
        {
            "role": "assistant",
            "content": (
                "Hello — welcome to InvoiceIQ. Ask questions about an approved invoice, "
                "its discrepancies, validation findings, or supporting audit report."
            ),
        }
    ]

AGENT_API_BASE_URL = os.getenv("AGENT_API_BASE_URL", "http://localhost:8000").rstrip("/")


def api_post(path: str, **kwargs) -> requests.Response:
    return requests.post(f"{AGENT_API_BASE_URL}{path}", timeout=30, **kwargs)


def api_get(path: str, timeout: int = 30) -> requests.Response:
    return requests.get(f"{AGENT_API_BASE_URL}{path}", timeout=timeout)


def build_audit_report_html(report: dict) -> str:
    invoice = report.get("invoice") or {}
    discrepancies = report.get("discrepancies") or []

    def esc(value) -> str:
        return html.escape("—" if value is None or value == "" else str(value))

    unresolved = [item for item in discrepancies if str(item.get("status") or "open").lower() not in {"resolved", "closed", "dismissed"}]
    details = (("Invoice number", invoice.get("invoice_number")), ("Vendor", invoice.get("vendor_name")), ("PO number", invoice.get("po_number")), ("Invoice date", invoice.get("invoice_date")), ("Currency", invoice.get("currency")), ("Total amount", invoice.get("total_amount")))
    detail_html = "".join(f'<div class="detail"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>' for label, value in details)

    if unresolved:
        cards = []
        for index, item in enumerate(unresolved, 1):
            cards.append(
                f'<div class="discrepancy"><strong>Discrepancy {index}</strong>'
                f'<p>{esc(item.get("message") or "This item requires review.")}</p></div>'
            )
        discrepancy_html = "".join(cards)
    else:
        discrepancy_html = '<div class="clear"><strong>No unresolved discrepancies</strong></div>'

    validation = report.get("validation") or {}
    checks = (("Data validation", validation.get("data_validation_passed")), ("Business validation", validation.get("business_validation_passed")), ("Required fields", validation.get("required_fields_valid")), ("Invoice date", validation.get("date_valid")), ("Currency", validation.get("currency_valid")), ("Invoice total", validation.get("total_valid")), ("Vendor match", validation.get("vendor_match")), ("PO match", validation.get("po_match")))
    check_html = "".join(f'<div class="check"><span>{esc(label)}</span><b>{"Passed" if value is True else "Failed" if value is False else "Not checked"}</b></div>' for label, value in checks)

    status = str(report.get("validation_status") or "manual_review").replace("_", " ").title()
    recommendation = str(report.get("recommendation") or "manual_review").replace("_", " ").title()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
      body{{font-family:Arial,sans-serif;color:#172033;margin:0;padding:16px;background:#fff}}h1{{font-size:24px;margin:0}}h2{{font-size:17px;margin:20px 0 10px}}.header{{display:flex;justify-content:space-between;border-bottom:1px solid #e7edf5;padding-bottom:12px}}.muted{{color:#697386;font-size:12px}}
      .summary,.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.metric,.detail,.check{{border:1px solid #edf0f5;background:#f9fafc;border-radius:8px;padding:10px}}.metric span,.detail span,.check span{{display:block;color:#697386;font-size:11px;text-transform:uppercase;margin-bottom:3px}}.metric strong,.detail strong{{font-size:17px}}
      .discrepancy{{border-left:4px solid #d97706;background:#fff8e8;border-radius:8px;padding:12px;margin:8px 0}}.discrepancy.high{{border-left-color:#c94a4a;background:#fff2f2}}.discrepancy.low{{border-left-color:#4e72b8;background:#eff4ff}}.discrepancy p{{margin:6px 0}}.clear{{border:1px solid #cce8d6;background:#edf8f1;border-radius:8px;padding:12px}}
    </style></head><body><div class="header"><div><h1>Audit report</h1><div class="muted">{esc(invoice.get("filename") or report.get("filename") or "Invoice")}</div></div><div class="muted">Generated {esc(report.get("generated_at"))}</div></div>
      <div class="summary" style="margin-top:10px"><div class="metric"><span>Audit score</span><strong>{esc(report.get("audit_score"))}</strong></div><div class="metric"><span>Validation</span><strong>{esc(status)}</strong></div><div class="metric"><span>Recommendation</span><strong>{esc(recommendation)}</strong></div><div class="metric"><span>Unresolved issues</span><strong>{len(unresolved)}</strong></div></div>
      <h2>Invoice details</h2><div class="grid">{detail_html}</div><h2>Validation checks</h2><div class="grid">{check_html}</div><h2>Discrepancies</h2>{discrepancy_html}</body></html>'''


init_db()

if "review_items" not in st.session_state:
    st.session_state.review_items = {}


with st.sidebar:
    st.markdown(
        '<div class="brand-row"><div class="brand-mark">I</div>'
        '<div><div class="brand-name">InvoiceIQ</div>'
        '<div class="brand-subtitle">AI Invoice Auditor</div></div></div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### Workspace")
    selected_page = st.radio(
        "Navigation",
        ["Chatbot", "Human Review", "Statistics"],
        label_visibility="collapsed",
    )

    st.divider()
    st.markdown("#### System status")
    st.success("Application ready")
    st.caption("RAG agent · connected")
    st.caption("Review agent · connected")

    st.divider()
    with st.expander("Upload invoice", expanded=False):
        uploaded_files = st.file_uploader(
            "Choose invoice files",
            type=["pdf", "docx", "png", "jpg", "jpeg"],
            accept_multiple_files=True,
            key="invoice_uploader",
        )
        if st.button("Upload to worker", use_container_width=True, disabled=not uploaded_files):
            multipart_files = [
                ("files", (file.name, file.getvalue(), file.type or "application/octet-stream"))
                for file in uploaded_files
            ]
            try:
                response = api_post("/uploads", files=multipart_files)
                if response.status_code == 200:
                    payload = response.json()
                    st.success(
                        f"{payload['uploaded']} uploaded · "
                        f"{payload.get('duplicate', 0)} duplicate · "
                        f"{payload['rejected']} rejected"
                    )
                    for result in payload["files"]:
                        if result["status"] == "uploaded":
                            st.caption(f"Uploaded: {result['saved_as']}")
                        elif result["status"] == "duplicate":
                            checksum = result.get("file_checksum", "")
                            st.warning(
                                f"Duplicate detected: {result['filename']} "
                                f"matches {result.get('duplicate_of', 'an existing invoice')}\n\n"
                                f"SHA-256: `{checksum}`"
                            )
                        else:
                            st.caption(f"Rejected {result['filename']}: {result['reason']}")
                else:
                    st.error(response.text)
            except Exception as error:
                st.error(f"Upload failed: {error}")

    with st.expander("Demo reset", expanded=False):
        st.caption("Each reset is separate and requires confirmation.")

        database_confirm = st.checkbox("Confirm clear database", key="reset_database_confirm")
        if st.button("Clear database", use_container_width=True, disabled=not database_confirm):
            try:
                response = api_post("/reset/database")
                response.raise_for_status()
                st.success("Database records cleared. ERP seed data preserved.")
                st.session_state.review_items = {}
                st.session_state.chat_messages = [st.session_state.chat_messages[0]]
                st.session_state.pop("selected_review_id", None)
                st.rerun()
            except Exception as error:
                st.error(f"Database reset failed: {error}")

        cache_confirm = st.checkbox("Confirm clear cache", key="reset_cache_confirm")
        if st.button("Clear cache", use_container_width=True, disabled=not cache_confirm):
            try:
                response = api_post("/reset/cache")
                response.raise_for_status()
                st.success("Redis and RAG cache cleared.")
            except Exception as error:
                st.error(f"Cache reset failed: {error}")

        files_confirm = st.checkbox("Confirm clear files", key="reset_files_confirm")
        if st.button("Clear files", use_container_width=True, disabled=not files_confirm):
            try:
                response = api_post("/reset/files")
                response.raise_for_status()
                payload = response.json()
                st.success(
                    f"{payload['incoming_removed']} incoming, "
                    f"{payload['processed_removed']} processed, "
                    f"{payload['reports_removed']} report files removed."
                )
            except Exception as error:
                st.error(f"File reset failed: {error}")

    st.divider()
    st.caption("Version 1.1")


def page_heading(title, caption, eyebrow="InvoiceIQ"):
    st.markdown(f'<div class="page-eyebrow">{eyebrow}</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="page-title">{title}</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="page-caption">{caption}</div>', unsafe_allow_html=True)


if selected_page == "Chatbot":
    page_heading(
        "AI Invoice Assistant",
        "Ask questions about validation, discrepancies, duplicates, and financial documentation.",
        "Knowledge assistant",
    )

    col1, col2 = st.columns([4, 1])
    with col1:
        st.caption("RAG assistant · not connected")
    with col2:
        if st.button("Clear chat", use_container_width=True):
            st.session_state.chat_messages = [st.session_state.chat_messages[0]]
            st.rerun()

    for message in st.session_state.chat_messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    st.markdown("##### Suggested questions")
    suggestion_cols = st.columns(3)
    suggestions = [
        "Explain a PO discrepancy",
        "How should an invoice be validated?",
    ]
    selected_suggestion = None
    for index, (column, suggestion) in enumerate(zip(suggestion_cols, suggestions)):
        with column:
            if st.button(suggestion, key=f"suggestion_{index}", use_container_width=True):
                selected_suggestion = suggestion

    approved = list_approved_invoices()
    if approved:
        selected_label = st.selectbox(
            "Invoice context",
            options=["__all__", *[item["invoice_id"] for item in approved]],
            format_func=lambda invoice_id: (
                "All approved invoices"
                if invoice_id == "__all__"
                else next(
                    (
                        f'{item["invoice_number"] or "No invoice number"} · '
                        f'{item["vendor_name"]} · {item["invoice_date"]}'
                        for item in approved if item["invoice_id"] == invoice_id
                    ),
                    invoice_id,
                )
            ),
        )
        if selected_label == "__all__":
            st.caption("Context: all approved, indexed invoices")
        else:
            st.caption("Context: selected approved invoice")
    else:
        selected_label = None
        st.info("No approved invoices are available for retrieval yet.")

    prompt = st.chat_input("Ask a question about invoices...") or selected_suggestion

    if prompt:
        st.session_state.chat_messages.append({"role": "user", "content": prompt})
        if not selected_label:
            answer = "Please approve and index an invoice before asking document-specific questions."
        else:
            try:
                from rag_factory import create_rag_graph
                graph, qdrant = create_rag_graph()
                try:
                    filters = (
                        {}
                        if selected_label == "__all__"
                        else {"invoice_id": selected_label}
                    )
                    result = graph.invoke({
                        "mode": "ask",
                        "query": prompt,
                        "filters": filters,
                        "top_k": 20 if selected_label == "__all__" else 5,
                    })["output"]
                finally:
                    qdrant.close()

                answer = result.get("answer") or result.get("reason") or "No grounded answer was produced."
                # if result.get("sources"):
                #     answer += "\n\n**Sources:** " + ", ".join(
                #         str(source.get("label") or source.get("source_type") or "evidence")
                #         for source in result["sources"]
                #     )
            except Exception as error:
                answer = f"RAG retrieval failed: {error}"

        st.session_state.chat_messages.append({"role": "assistant", "content": answer})
        st.rerun()


elif selected_page == "Human Review":
    page_heading(
        "Human Review",
        "Review, edit, approve, reject, or return every extracted invoice.",
        "Human in the loop",
    )

    queue = list_review_queue()
    review_items = {item["invoice_id"]: item for item in queue}
    st.session_state.review_items = review_items

    status_labels = {
        "pending_review": "Needs review",
        "approved": "Approved",
        "rejected": "Rejected",
        "changes_requested": "Changes requested",
    }

    metrics = st.columns(4)
    pending = sum(item["review_status"] == "pending_review" for item in review_items.values())
    approved = sum(item["review_status"] == "approved" for item in review_items.values())
    rejected = sum(item["review_status"] == "rejected" for item in review_items.values())
    changes = sum(item["review_status"] == "changes_requested" for item in review_items.values())
    for column, (label, value) in zip(metrics, [
        ("Pending", pending), ("Approved", approved),
        ("Rejected", rejected), ("Changes requested", changes)
    ]):
        with column:
            st.markdown(
                f'<div class="metric-card"><div class="metric-label">{label}</div>'
                f'<div class="metric-value">{value}</div></div>',
                unsafe_allow_html=True,
            )

    st.write("")
    queue_col, detail_col = st.columns([1.05, 2.15], gap="large")

    with queue_col:
        st.markdown('<div class="soft-card">', unsafe_allow_html=True)
        st.markdown("### Review queue")
        status_filter = st.selectbox(
            "Filter",
            ["All", "Needs review", "Approved", "Rejected", "Changes requested"],
        )

        visible_ids = []
        for invoice_id, item in review_items.items():
            label = status_labels.get(item["review_status"], "Needs review")
            if status_filter == "All" or status_filter == label:
                visible_ids.append(invoice_id)

        if not visible_ids:
            st.info("No invoices match this filter.")

        if (
            "selected_review_id" not in st.session_state
            or st.session_state.selected_review_id not in visible_ids
        ):
            st.session_state.selected_review_id = visible_ids[0] if visible_ids else None

        for invoice_id in visible_ids:
            item = review_items[invoice_id]
            status_label = status_labels.get(item["review_status"], "Needs review")
            status_class = {
                "Needs review": "status-review",
                "Approved": "status-approved",
                "Rejected": "status-rejected",
                "Changes requested": "status-changes",
            }[status_label]
            st.markdown(
                f'<div class="review-row"><strong>{item["vendor_name"] or "Unknown vendor"}</strong><br>'
                f'<span style="color:#697386;font-size:12px">{item["invoice_number"] or "No invoice number"}</span><br>'
                f'<span class="status-pill {status_class}">{status_label}</span></div>',
                unsafe_allow_html=True,
            )
            if st.button("Open invoice", key=f"open_{invoice_id}", use_container_width=True):
                st.session_state.selected_review_id = invoice_id
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    with detail_col:
        selected_id = st.session_state.selected_review_id
        if selected_id:
            item = review_items[selected_id]
            st.markdown('<div class="soft-card">', unsafe_allow_html=True)
            st.markdown(f"### {item['vendor_name'] or 'Unknown vendor'}")
            st.caption(f"{item['invoice_number'] or 'No invoice number'} · Change cycle {item['review_iteration']} of 3")

            with st.expander("Original invoice", expanded=True):
                try:
                    response = api_get(f"/invoices/{selected_id}/original")
                    if response.status_code == 404:
                        st.warning("The original invoice file is missing.")
                    elif not response.ok:
                        st.error(f"Could not load the original: {response.text}")
                    else:
                        content = response.content
                        filename = Path(item.get("file_path") or "invoice").name
                        if filename == "invoice":
                            filename = f"invoice-{selected_id}"
                        content_type = response.headers.get("content-type", "")
                        if "image/" in content_type:
                            st.image(content, use_container_width=True)
                        elif "pdf" in content_type:
                            encoded = base64.b64encode(content).decode("ascii")
                            st.components.v1.html(
                                f'<iframe src="data:application/pdf;base64,{encoded}" '
                                'width="100%" height="650" style="border:none"></iframe>',
                                height=670,
                            )
                        else:
                            st.info("This format cannot be previewed directly in the browser.")
                        st.download_button(
                            "Download original",
                            data=content,
                            file_name=filename,
                            mime=content_type or "application/octet-stream",
                            use_container_width=True,
                        )
                except Exception as error:
                    st.error(f"Could not load the original invoice: {error}")

            report = item.get("report") or {}
            report_cols = st.columns(3)
            report_cols[0].metric("Audit score", f"{item.get('audit_score') or 0}/100")
            report_cols[1].metric("Translation confidence", "N/A" if item.get("confidence") is None else f"{float(item['confidence']):.2f}")
            report_cols[2].metric("Open issues", len(item.get("issues") or []))
            with st.expander("Audit report", expanded=True):
                if report:
                    st.components.v1.html(build_audit_report_html(report), height=720, scrolling=True)
                else:
                    st.info("No report has been persisted for this invoice yet.")

            st.divider()
            c1, c2, c3, c4 = st.columns(4)
            with c1:
                invoice_number = st.text_input(
                    "Invoice number", value=item["invoice_number"],
                    key=f"invoice_number_{selected_id}",
                )
                vendor_name = st.text_input(
                    "Vendor", value=item["vendor_name"],
                    key=f"vendor_{selected_id}",
                )
            with c2:
                po_number = st.text_input(
                    "PO number", value=item["po_number"],
                    key=f"po_{selected_id}",
                )
                invoice_date = st.text_input(
                    "Invoice date (YYYY-MM-DD)", value=item["invoice_date"],
                    key=f"date_{selected_id}",
                )
            with c3:
                currency = st.text_input(
                    "Currency", value=item["currency"],
                    key=f"currency_{selected_id}",
                )
            with c4:
                total_amount = st.number_input(
                    "Total amount", value=float(item["total_amount"]),
                    format="%.2f", key=f"amount_{selected_id}",
                )

            st.markdown("#### Line items")
            line_df = pd.DataFrame(item["lines"])
            if line_df.empty:
                line_df = pd.DataFrame(columns=[
                    "line_number", "item_code", "description", "quantity",
                    "unit_price", "line_total",
                ])
            edited_lines = st.data_editor(
                line_df,
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic",
                key=f"lines_{selected_id}",
            )

            notes = st.text_area(
                "Reviewer notes",
                value=item["review_notes"],
                placeholder="Explain edits or the final review decision...",
                key=f"notes_{selected_id}",
            )

            corrections = {
                "invoice_number": invoice_number,
                "vendor_name": vendor_name,
                "po_number": po_number,
                "invoice_date": invoice_date,
                "currency": currency,
                "total_amount": total_amount,
            }
            corrected_lines = edited_lines.to_dict("records")

            terminal_status = item["review_status"] in {"approved", "rejected"}
            if terminal_status:
                if item["review_status"] == "approved":
                    st.success("This invoice has been approved and is available in the assistant.")
                else:
                    st.error("This invoice has been rejected.")

                pending_ids = [
                    invoice_id for invoice_id, queue_item in review_items.items()
                    if queue_item["review_status"] == "pending_review"
                ]
                if pending_ids:
                    if st.button("Next pending invoice", use_container_width=True):
                        st.session_state.selected_review_id = pending_ids[0]
                        st.rerun()
            else:
                action_cols = st.columns(3)
                if action_cols[0].button("Approve", use_container_width=True, type="primary"):
                    st.session_state.review_confirmation_decision = "approved"
                    st.rerun()

                can_request_changes = item["review_iteration"] < 3
                if action_cols[1].button(
                    "Request changes",
                    use_container_width=True,
                    disabled=not can_request_changes,
                ):
                    st.session_state.review_confirmation_decision = "changes_requested"
                    st.rerun()

                if action_cols[2].button("Reject", use_container_width=True):
                    st.session_state.review_confirmation_decision = "rejected"
                    st.rerun()

                pending_decision = st.session_state.get("review_confirmation_decision")
                if pending_decision:
                    labels = {
                        "approved": "Approve this invoice",
                        "rejected": "Reject this invoice",
                        "changes_requested": "Request another review cycle",
                    }
                    st.warning(f"Confirm: {labels[pending_decision]}?")
                    confirm_cols = st.columns(2)
                    if confirm_cols[0].button("Confirm", use_container_width=True, type="primary"):
                        try:
                            submit_human_review(
                                selected_id, pending_decision, corrections,
                                corrected_lines, notes,
                            )
                            st.session_state.pop("review_confirmation_decision", None)
                            if pending_decision == "approved":
                                st.success("Invoice approved and completed.")
                            elif pending_decision == "rejected":
                                st.error("Invoice rejected.")
                            else:
                                st.info("Edits saved. Validation and review cycle restarted.")
                            st.rerun()
                        except Exception as error:
                            st.error(str(error))
                    if confirm_cols[1].button("Cancel", use_container_width=True):
                        st.session_state.pop("review_confirmation_decision", None)
                        st.rerun()

                if not can_request_changes:
                    st.warning("Maximum of 3 change cycles reached. This invoice can only be approved or rejected.")

            st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.markdown('<div class="soft-card">', unsafe_allow_html=True)
            st.info("Select an invoice from the review queue.")
            st.markdown("</div>", unsafe_allow_html=True)


elif selected_page == "Statistics":
    page_heading(
        "Statistics",
        "A shared view of invoice operations and auditing performance.",
        "Analytics",
    )

    queue_stats = list_review_queue()
    total = len(queue_stats)
    pending_count = sum(item["review_status"] == "pending_review" for item in queue_stats)
    approved_count = sum(item["review_status"] == "approved" for item in queue_stats)
    rejected_count = sum(item["review_status"] == "rejected" for item in queue_stats)

    preview_metrics = st.columns(4)
    for column, (label, value) in zip(preview_metrics, [
        ("Invoices processed", total),
        ("Pending review", pending_count),
        ("Approved", approved_count),
        ("Rejected", rejected_count),
    ]):
        with column:
            st.markdown(
                f'<div class="metric-card"><div class="metric-label">{label}</div><div class="metric-value">{value}</div></div>',
                unsafe_allow_html=True,
            )

    st.write("")
    chart_left, chart_right = st.columns(2, gap="large")
    with chart_left:
        st.markdown('<div class="soft-card"><strong>Review queue</strong></div>', unsafe_allow_html=True)
        status_rows = pd.DataFrame([{
            "Status": status,
            "Count": sum(item["review_status"] == status for item in queue_stats),
        } for status in ("pending_review", "approved", "rejected", "changes_requested")])
        st.dataframe(status_rows, use_container_width=True, hide_index=True)
    with chart_right:
        st.markdown('<div class="soft-card"><strong>Recent invoices</strong></div>', unsafe_allow_html=True)
        recent_rows = pd.DataFrame([{
            "Invoice": item["invoice_number"] or "—",
            "Vendor": item["vendor_name"] or "—",
            "Status": item["review_status"],
        } for item in queue_stats[:20]])
        st.dataframe(recent_rows, use_container_width=True, hide_index=True)

    st.write("")

def render_audit_report_html(report: dict) -> str:
    invoice = report.get("invoice") or {}
    validation = report.get("validation") or {}
    discrepancies = report.get("discrepancies") or []

    def esc(value) -> str:
        return html.escape("—" if value is None or value == "" else str(value))

    unresolved = [
        item for item in discrepancies
        if str(item.get("status") or "open").lower() not in {"resolved", "closed", "dismissed"}
    ]

    check_labels = (
        ("data_validation_passed", "Data validation"),
        ("business_validation_passed", "Business validation"),
        ("required_fields_valid", "Required fields"),
        ("date_valid", "Invoice date"),
        ("currency_valid", "Currency"),
        ("total_valid", "Invoice total"),
        ("line_totals_valid", "Line totals"),
        ("vendor_match", "Vendor match"),
        ("po_match", "PO match"),
        ("currency_match", "Currency match"),
        ("sku_match", "SKU match"),
        ("quantity_match", "Quantity match"),
        ("unit_price_match", "Unit price match"),
    )

    checks = "".join(
        f'<div class="check"><span>{esc(label)}</span>'
        f'<b class="{"pass" if validation.get(key) is True else "fail" if validation.get(key) is False else "neutral"}">'
        f'{"Passed" if validation.get(key) is True else "Failed" if validation.get(key) is False else "Not checked"}</b></div>'
        for key, label in check_labels
    )

    invoice_fields = (
        ("Invoice number", invoice.get("invoice_number")),
        ("Vendor", invoice.get("vendor_name")),
        ("PO number", invoice.get("po_number")),
        ("Invoice date", invoice.get("invoice_date")),
        ("Currency", invoice.get("currency")),
        ("Total amount", invoice.get("total_amount")),
    )
    details = "".join(
        f'<div class="detail"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>'
        for label, value in invoice_fields
    )

    if unresolved:
        cards = []
        for index, item in enumerate(unresolved, 1):
            cards.append(
                f'<div class="discrepancy"><strong>Discrepancy {index}</strong>'
                f'<p>{esc(item.get("message") or "This item requires review.")}</p></div>'
            )
        discrepancy_html = "".join(cards)
    else:
        discrepancy_html = '<div class="clear"><strong>No unresolved discrepancies</strong><p>All recorded checks are clear.</p></div>'

    status = str(report.get("validation_status") or "manual_review").replace("_", " ").title()
    recommendation = str(report.get("recommendation") or "manual_review").replace("_", " ").title()
    return f'''<html><head><meta charset="utf-8"><style>
      body{{font-family:Inter,Arial,sans-serif;color:#172033;margin:0;padding:16px;background:#fff}}
      h1{{font-size:24px;margin:0 0 4px}}h2{{font-size:17px;margin:22px 0 10px}}
      .muted{{color:#697386;font-size:12px}}.header{{display:flex;justify-content:space-between;border-bottom:1px solid #e7edf5;padding-bottom:14px}}
      .summary,.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}
      .metric,.detail,.check{{background:#f9fafc;border:1px solid #edf0f5;border-radius:8px;padding:10px}}
      .metric span,.detail span,.check span{{display:block;color:#697386;font-size:11px;text-transform:uppercase;margin-bottom:3px}}
      .metric strong,.detail strong{{font-size:18px}}
      .discrepancy{{border-left:4px solid #d97706;background:#fff8e8;border-radius:8px;padding:12px;margin-bottom:8px}}.discrepancy.high{{border-left-color:#c94a4a;background:#fff2f2}}.discrepancy.low{{border-left-color:#4e72b8;background:#eff4ff}}
      .disc-heading{{display:flex;justify-content:space-between}}.disc-heading span{{color:#697386;font-size:11px}}.discrepancy p{{margin:8px 0}}.values{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.values div{{background:#fff;border-radius:7px;padding:8px}}.values span{{display:block;color:#697386;font-size:11px}}
      .clear{{background:#edf8f1;border:1px solid #cce8d6;border-radius:8px;padding:12px}}.clear p{{margin:5px 0 0;color:#697386}}
    </style></head><body>
      <div class="header"><div><h1>Audit report</h1><div class="muted">{esc(report.get("filename") or invoice.get("filename") or "Invoice")}</div></div><div class="muted">Generated {esc(report.get("generated_at"))}</div></div>
      <div class="summary" style="margin-top:10px"><div class="metric"><span>Audit score</span><strong>{esc(report.get("audit_score"))}</strong></div><div class="metric"><span>Validation</span><strong>{esc(status)}</strong></div><div class="metric"><span>Recommendation</span><strong>{esc(recommendation)}</strong></div><div class="metric"><span>Unresolved issues</span><strong>{len(unresolved)}</strong></div></div>
      <h2>Invoice details</h2><div class="grid">{details}</div><h2>Validation checks</h2><div class="grid">{checks}</div><h2>Discrepancies</h2>{discrepancy_html}
    </body></html>'''

def build_audit_report_html(report: dict) -> str:
    inv = report.get("invoice") or {}
    val = report.get("validation") or {}

    def esc(value) -> str:
        return html.escape("—" if value is None or value == "" else str(value))

    discrepancies = report.get("discrepancies") or []
    unresolved = [
        item for item in discrepancies
        if str(item.get("status") or "open").lower() not in {"resolved", "closed", "dismissed"}
    ]

    details = (
        ("Invoice number", inv.get("invoice_number")), ("Vendor", inv.get("vendor_name")),
        ("PO number", inv.get("po_number")), ("Invoice date", inv.get("invoice_date")),
        ("Currency", inv.get("currency")), ("Total amount", inv.get("total_amount")),
    )
    detail_html = "".join(
        f'<div class="detail"><span>{esc(label)}</span><strong>{esc(value)}</strong></div>'
        for label, value in details
    )

    checks = (
        ("Data validation", val.get("data_validation_passed")),
        ("Business validation", val.get("business_validation_passed")),
        ("Required fields", val.get("required_fields_valid")),
        ("Invoice date", val.get("date_valid")),
        ("Currency", val.get("currency_valid")),
        ("Invoice total", val.get("total_valid")),
        ("Line totals", val.get("line_totals_valid")),
        ("Vendor match", val.get("vendor_match")),
        ("PO match", val.get("po_match")),
        ("SKU match", val.get("sku_match")),
        ("Quantity match", val.get("quantity_match")),
        ("Unit price match", val.get("unit_price_match")),
    )
    check_html = "".join(
        f'<div class="check"><span>{esc(label)}</span><b class="{("pass" if value is True else "fail" if value is False else "neutral")}">'
        f'{"Passed" if value is True else "Failed" if value is False else "Not checked"}</b></div>'
        for label, value in checks
    )

    if unresolved:
        cards = []
        for index, item in enumerate(unresolved, 1):
            cards.append(
                f'<div class="discrepancy"><strong>Discrepancy {index}</strong>'
                f'<p>{esc(item.get("message") or "This item requires review.")}</p></div>'
            )
        discrepancy_html = "".join(cards)
    else:
        discrepancy_html = '<div class="clear"><strong>No unresolved discrepancies</strong><p>All recorded checks are clear.</p></div>'

    status = str(report.get("validation_status") or "manual_review").replace("_", " ").title()
    recommendation = str(report.get("recommendation") or "manual_review").replace("_", " ").title()
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>
      body{{font-family:Inter,Arial,sans-serif;color:#172033;background:#fff;margin:0;padding:16px}}
      h1{{font-size:24px;margin:0 0 5px}}h2{{font-size:17px;margin:20px 0 10px}}.muted{{color:#697386;font-size:12px}}
      .header{{display:flex;justify-content:space-between;border-bottom:1px solid #e7edf5;padding-bottom:14px}}
      .summary,.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}
      .metric,.detail,.check{{background:#f9fafc;border:1px solid #edf0f5;border-radius:8px;padding:10px}}
      .metric span,.detail span,.check span{{display:block;color:#697386;font-size:11px;text-transform:uppercase;margin-bottom:3px}}
      .metric strong,.detail strong{{font-size:17px}}.check{{display:flex;justify-content:space-between;align-items:center}}
      .pass,.fail,.neutral{{border-radius:999px;padding:4px 8px;font-size:11px}}.pass{{background:#dcf5e7;color:#207a48}}.fail{{background:#fde2e2;color:#a83b3b}}.neutral{{background:#edf0f5;color:#697386}}
      .discrepancy{{border-left:4px solid #d97706;background:#fff8e8;border-radius:8px;padding:12px;margin-bottom:8px}}.discrepancy.high{{border-left-color:#c94a4a;background:#fff2f2}}.discrepancy.low{{border-left-color:#4e72b8;background:#eff4ff}}
      .disc-heading{{display:flex;justify-content:space-between}}.disc-heading span{{color:#697386;font-size:11px}}.discrepancy p{{margin:8px 0}}.values{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.values div{{background:#fff;border-radius:7px;padding:8px}}.values span{{display:block;color:#697386;font-size:11px}}
      .clear{{background:#edf8f1;border:1px solid #cce8d6;border-radius:8px;padding:12px}}.clear p{{margin:5px 0 0;color:#697386}}
    </style></head><body>
      <div class="header"><div><h1>Audit report</h1><div class="muted">{esc(report.get("filename") or inv.get("filename") or "Invoice")}</div></div><div class="muted">Generated {esc(report.get("generated_at"))}</div></div>
      <div class="summary" style="margin-top:10px"><div class="metric"><span>Audit score</span><strong>{esc(report.get("audit_score"))}</strong></div><div class="metric"><span>Validation</span><strong>{esc(status)}</strong></div><div class="metric"><span>Recommendation</span><strong>{esc(recommendation)}</strong></div><div class="metric"><span>Unresolved issues</span><strong>{len(unresolved)}</strong></div></div>
      <h2>Invoice details</h2><div class="grid">{detail_html}</div><h2>Validation checks</h2><div class="grid">{check_html}</div><h2>Discrepancies</h2>{discrepancy_html}
    </body></html>'''
