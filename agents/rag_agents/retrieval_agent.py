
"""Retrieve published invoice and audit report chunks from Qdrant."""

from typing import Any
from uuid import UUID
import logging
import time

from qdrant_client import models

from .indexing_agent import IndexingAgent


logger = logging.getLogger(__name__)


class QdrantStore:
    """Embedding-based vector similarity search service."""

    def __init__(self, indexing_agent: IndexingAgent) -> None:
        self.indexing_agent = indexing_agent
        self.qdrant = indexing_agent.qdrant
        self.collection_name = indexing_agent.collection_name

    def search(
        self,
        query: str,
        embedding_model,
        *,
        invoice_id: str | UUID | None = None,
        top_k: int = 5,
        similarity_threshold: float | None = None,
        filter_metadata: dict[str, str | UUID] | None = None,
    ) -> list[dict[str, Any]]:
        """Search active, published invoice evidence using embeddings."""

        query = query.strip()

        if not query:
            raise ValueError("Query must contain text.")

        if top_k < 1:
            raise ValueError("top_k must be at least 1.")

        if invoice_id is not None:
            try:
                invoice_id = str(UUID(str(invoice_id)))
            except (ValueError, TypeError, AttributeError) as error:
                raise ValueError(
                    "invoice_id must be a valid audit UUID."
                ) from error

        # 1. Build metadata filters
        conditions = []

        for key, value in (filter_metadata or {}).items():
            if key == "invoice_id":
                raise ValueError(
                    "Pass invoice_id as a separate argument."
                )

            conditions.append(
                models.FieldCondition(
                    key=key,
                    match=models.MatchValue(value=str(value))
                )
            )

        requested_filter = (
            models.Filter(must=conditions)
            if conditions else None
        )

        # 2. Restrict to active published chunks
        query_filter = self.indexing_agent.active_chunks_filter(
            requested_filter,
            invoice_id=invoice_id
        )

        # 3. Convert question into embedding vector
        start = time.perf_counter()

        query_vector = embedding_model.embed_query(query)

        embedding_time = time.perf_counter() - start

        logger.info(
            "Query embedding completed in %.3f seconds",
            embedding_time
        )

        # 4. Perform Qdrant similarity search
        start = time.perf_counter()

        response = self.qdrant.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=query_filter,
            limit=top_k,
            score_threshold=similarity_threshold,
            with_payload=True,
            with_vectors=False,
        )

        search_time = time.perf_counter() - start

        logger.info(
            "Qdrant search completed in %.3f seconds",
            search_time
        )

        # 5. Prepare retrieved chunks
        results = []

        for rank, point in enumerate(
            response.points,
            start=1
        ):
            payload = dict(point.payload or {})

            text = payload.pop("chunk_text", None)

            if not isinstance(text, str) or not text.strip():
                raise ValueError(
                    f"Indexed point {point.id} is missing chunk_text."
                )

            results.append(
                {
                    "point_id": str(point.id),
                    "text": text,
                    "metadata": payload,
                    "similarity_score": float(point.score),
                    "rank": rank,
                }
            )

        logger.info(
            "Retrieved %d chunks for query: %s",
            len(results),
            query
        )

        return results


class RetrievalAgent:
    """Retrieve invoice evidence using QdrantStore."""

    def __init__(
        self,
        indexing_agent: IndexingAgent,
        top_k: int = 5,
        similarity_threshold: float | None = None,
    ) -> None:

        if top_k < 1:
            raise ValueError("top_k must be at least 1.")

        self.indexing_agent = indexing_agent
        self.embedding_model = indexing_agent.embedding_model

        # Preserve existing attributes for compatibility
        self.qdrant = indexing_agent.qdrant
        self.collection_name = indexing_agent.collection_name

        self.top_k = top_k
        self.similarity_threshold = similarity_threshold

        # Initialize Qdrant search service
        self.qdrant_store = QdrantStore(indexing_agent)

    def search(
        self,
        query: str,
        *,
        top_k: int | None = None,
        filter_metadata: dict[str, str | UUID] | None = None,
        allow_cross_invoice: bool = False,
    ) -> list[dict[str, Any]]:
        """Retrieve relevant invoice chunks using vector search."""

        query = query.strip()

        if not query:
            raise ValueError("Query must contain text.")

        limit = self.top_k if top_k is None else top_k

        if limit < 1:
            raise ValueError("top_k must be at least 1.")

        filters = dict(filter_metadata or {})

        invoice_id = filters.pop("invoice_id", None)

        if invoice_id is None and not allow_cross_invoice:
            raise ValueError(
                "Invoice retrieval requires filters['invoice_id']."
            )

        # Same search interface as their implementation
        chunks = self.qdrant_store.search(
            query,
            self.embedding_model,
            invoice_id=invoice_id,
            top_k=limit,
            similarity_threshold=self.similarity_threshold,
            filter_metadata=filters,
        )

        return chunks

    def search_by_invoice(
        self,
        invoice_id: str | UUID,
        query: str,
        *,
        source_type: str | None = None,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Search one invoice, optionally restricting source type."""

        filters: dict[str, str | UUID] = {
            "invoice_id": invoice_id
        }

        if source_type is not None:
            filters["source_type"] = source_type

        return self.search(
            query=query,
            top_k=top_k,
            filter_metadata=filters
        )

    def run(
        self,
        query: str,
        filters: dict[str, str | UUID] | None = None,
        top_k: int | None = None,
        *,
        allow_cross_invoice: bool = False,
    ) -> dict[str, Any]:
        """Return retrieved evidence for the Augmentation Agent."""

        results = self.search(
            query=query,
            top_k=top_k,
            filter_metadata=filters,
            allow_cross_invoice=allow_cross_invoice,
        )

        return {
            "query": query.strip(),
            "results": results,
            "num_results": len(results),
            "success": True,
        }
