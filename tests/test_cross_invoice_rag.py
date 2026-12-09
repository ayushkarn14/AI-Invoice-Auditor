from agents.rag_agents.retrieval_agent import RetrievalAgent


class StubQdrantStore:
    def __init__(self):
        self.calls = []

    def search(self, query, embedding_model, *, invoice_id=None, top_k=5, similarity_threshold=None, filter_metadata=None):
        self.calls.append({
            "invoice_id": invoice_id,
            "top_k": top_k,
            "filter_metadata": filter_metadata,
        })
        return [{"point_id": "cross-invoice-result", "text": "Duplicate invoice evidence", "metadata": {}}]


class StubEmbedding:
    pass


def test_retrieval_allows_cross_invoice_search():
    retrieval = RetrievalAgent.__new__(RetrievalAgent)
    retrieval.top_k = 5
    retrieval.embedding_model = StubEmbedding()
    retrieval.similarity_threshold = None
    retrieval.qdrant_store = StubQdrantStore()

    result = retrieval.run(
        "Show duplicate invoice patterns",
        filters={},
        top_k=20,
        allow_cross_invoice=True,
    )

    assert result["success"] is True
    assert result["results"]
    assert retrieval.qdrant_store.calls[0]["invoice_id"] is None
    assert retrieval.qdrant_store.calls[0]["top_k"] == 20
