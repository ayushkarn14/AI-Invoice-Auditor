import json
from uuid import uuid4

from langchain_aws import BedrockEmbeddings, ChatBedrockConverse
from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client import QdrantClient

from agents.rag_agents.augmentation_agent import AugmentationAgent
from agents.rag_agents.generation_agent import GenerationAgent
from agents.rag_agents.indexing_agent import IndexingAgent
from agents.rag_agents.rag_graph import build_rag_graph
from agents.rag_agents.reflection_agent import ReflectionAgent
from agents.rag_agents.retrieval_agent import RetrievalAgent


REGION = "us-east-1"
CHAT_MODEL = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
EMBEDDING_MODEL = "cohere.embed-english-v3"

audit_report_text = """
INVOICE VALIDATION REPORT

Invoice Number: INV-1006-001
Purchase Order: PO-1006
Vendor: OceanFreight Pvt Ltd (VEND-006)
Item: SKU-501 — Container Transport

FINDING: UNIT PRICE MISMATCH
The invoice bills INR 8,200.00 per unit. PO-1006 authorizes INR 8,000.00
per unit. The billed quantity of 5 matches the PO quantity.

The unit price is INR 200.00 above the PO price, producing a discrepancy
of INR 1,000.00 before GST.

FINANCIAL IMPACT
Invoice subtotal: INR 41,000.00
Expected subtotal from PO: INR 40,000.00
GST rate: 10%
Invoice total including GST: INR 45,100.00
Expected total including GST: INR 44,000.00
Discrepancy including GST: INR 1,100.00
"""

invoice_text = """
INVOICE

Invoice Number: INV-1006-001
Invoice Date: 2026-11-19
Vendor ID: VEND-006
Vendor Name: OceanFreight Pvt Ltd
Purchase Order: PO-1006
Currency: INR

LINE ITEM
Item Code: SKU-501
Description: Container Transport
Unit of Measure: service
Quantity: 5
Billed Unit Price: INR 8,200.00
Line Amount: INR 41,000.00

TOTALS
Subtotal: INR 41,000.00
GST (10%): INR 4,100.00
Invoice Total: INR 45,100.00
"""


def run_audit_test(
    *,
    invoice_text: str,
    audit_report_text: str,
    invoice_number: str,
    vendor: str,
    language: str,
    query: str,
    requirements: list[str] | None = None,
    invoice_id: str | None = None,
    qdrant_path: str = "./qdrant_storage",
) -> dict:
    """Index the invoice and report once, then ask and evaluate a question."""
    invoice = {
        "invoice_id": invoice_id if invoice_id is not None else str(uuid4()),
        "invoice_number": invoice_number.strip(),
        "invoice_text": invoice_text.strip(),
        "audit_report_text": audit_report_text.strip(),
        "vendor": vendor.strip(),
        "language": language.strip(),
    }

    query = query.strip()
    if not query:
        raise ValueError("The query must contain text.")

    for field in (
        "invoice_number", "invoice_text", "audit_report_text", "vendor", "language"
    ):
        if not invoice[field]:
            raise ValueError(f"{field} must contain text.")

    llm = ChatBedrockConverse(model_id=CHAT_MODEL, region_name=REGION)
    embeddings = BedrockEmbeddings(
        model_id=EMBEDDING_MODEL,
        region_name=REGION,
    )
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    qdrant = QdrantClient(path=qdrant_path)
    try:
        indexer = IndexingAgent(
            splitter=splitter,
            embedding_model=embeddings,
            qdrant_client=qdrant,
            create_payload_indexes=False,
        )

        graph = build_rag_graph(
            indexer=indexer,
            retriever=RetrievalAgent(indexing_agent=indexer),
            augmenter=AugmentationAgent(llm=llm),
            generator=GenerationAgent(
                model=f"bedrock/converse/{CHAT_MODEL}",
                region=REGION,
            ),
            reflector=ReflectionAgent(llm=llm, embedding_model=embeddings),
        )

        request = {
            "mode": "index_and_ask",
            "invoice": invoice,
            "query": query,
        }
        if requirements is not None:
            request["requirements"] = requirements

        return graph.invoke(request)["output"]
    finally:
        qdrant.close()

# if __name__ == "__main__":
#     output = run_audit_test(
#         invoice_number="INV-1001",
#         vendor="Global Logistics Ltd",
#         language="en",
#         invoice_text="""INVOICE
# Invoice number: INV-1001
# Vendor: Global Logistics Ltd (VEND-001)
# Purchase order: PO-1001
# Currency: USD

# SKU-001 | Pallet Wrapping Film | Quantity: 50 rolls | Unit price: 12.00 | Line total: 600.00
# SKU-002 | Industrial Gloves | Quantity: 120 pairs | Unit price: 3.00 | Line total: 360.00
# SKU-003 | Safety Helmets | Quantity: 30 pieces | Unit price: 15.00 | Line total: 450.00
# Subtotal before tax: USD 1,410.00
# """,
#         audit_report_text="""INVOICE AUDIT REPORT
# Invoice: INV-1001
# Purchase order: PO-1001
# All three invoice lines matched the PO quantities and unit prices.
# No quantity or unit-price discrepancies were found.
# """,
#         query="What items were purchased on invoice INV-1001, and in what quantities?",
#         requirements=[
#             "List all purchased item descriptions and their quantities.",
#         ],
#     )
#     print(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    output = run_audit_test(
    invoice_text=invoice_text,
    audit_report_text=audit_report_text,
    invoice_number="INV-1006-001",
    vendor="OceanFreight Pvt Ltd",
    language="en",
    query="What is the total purchase value of invoice INV-1006-001?",
    
)
    print(json.dumps(output, indent=2, ensure_ascii=False))
    # output = run_audit_test(
    # invoice_text=invoice_text,
    # audit_report_text=audit_report_text,
    # invoice_number="INV-1006-001",
    # vendor="OceanFreight Pvt Ltd",
    # language="en",
    # query="What are MS Dhoni's career cricket stats?",
    # requirements=["Find evidence of MS Dhoni's career cricket statistics."],
    # )

    # print(json.dumps(output, indent=2, ensure_ascii=False))

    # assert output["status"] == "no_evidence", output
    # assert output["attempts"] == 3, output
    # assert output["sources"] == [], output