"""Assemble retrieved invoice evidence without an augmentation LLM call.

Compatibility adapter for the existing RAG graph and GenerationAgent.
`coverage.complete` here means that some evidence was included, NOT that
all requested facts are semantically supported. Generation and reflection
must still assess answer sufficiency and grounding.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)


class AugmentationAgent:
    def __init__(
        self,
        llm: Any = None,
        top_k: int | None = None,
        *,
        max_context_chars: int = 6000,
    ) -> None:
        # `llm` retained to avoid breaking existing initialization code.
        self.llm = llm
        if top_k is not None and top_k < 1:
            raise ValueError("top_k must be at least 1.")
        if max_context_chars < 1:
            raise ValueError("max_context_chars must be positive.")
        self.top_k = top_k
        self.max_context_chars = max_context_chars

    def rerank(
        self,
        query: str,
        results: list[dict[str, Any]],
        *,
        requirements: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Keep Qdrant ranking, deduplicate, and enforce the context budget."""
        return self._select(query, results, requirements)

    def _select(
        self,
        query: str,
        results: list[dict[str, Any]],
        requirements: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Query must contain text.")
        if requirements is not None:
            if (
                not isinstance(requirements, list)
                or not requirements
                or any(not isinstance(item, str) or not item.strip() for item in requirements)
            ):
                raise ValueError("requirements must contain nonempty strings.")

        selected: list[dict[str, Any]] = []
        seen: set[str] = set()
        used_chars = 0

        for hit in results:
            point_id = str(hit["point_id"])
            if point_id in seen:
                continue
            seen.add(point_id)

            text = hit.get("text")
            if not isinstance(text, str) or not text.strip():
                continue

            label = f"S{len(selected) + 1}"
            block = f"[{label}]\n{text.strip()}"
            additional = len(block) + (2 if selected else 0)
            if used_chars + additional > self.max_context_chars:
                # Skip oversized chunks rather than splitting evidence mid-sentence.
                continue

            selected.append(hit)
            used_chars += additional
            if self.top_k is not None and len(selected) >= self.top_k:
                break

        return selected

    def run(
        self,
        query: str,
        retrieval_result: dict[str, Any],
        *,
        requirements: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return citation-ready context using Qdrant-ranked chunks, no LLM calls."""
        query = query.strip()
        if not query:
            raise ValueError("Query must contain text.")

        selected = self._select(query, retrieval_result["results"], requirements)
        sources: list[dict[str, Any]] = []
        blocks: list[str] = []

        for position, hit in enumerate(selected, start=1):
            label = f"S{position}"
            metadata = hit["metadata"]
            sources.append(
                {
                    "label": label,
                    "point_id": str(hit["point_id"]),
                    "invoice_id": metadata["invoice_id"],
                    "source_type": metadata["source_type"],
                    "chunk_index": metadata["chunk_index"],
                }
            )
            blocks.append(f"[{label}]\n{hit['text'].strip()}")

        # This is only a structural compatibility indicator: it does not
        # independently establish whether any requirement is actually supported.
        requested = [item.strip() for item in requirements] if requirements else [query]
        labels = [source["label"] for source in sources]
        coverage = {
            "complete": bool(selected),
            "supported": {requirement: list(labels) for requirement in requested} if selected else {},
            "missing": [] if selected else requested,
        }

        logger.info("Augmentation assembled %d chunks without LLM reranking", len(selected))
        return {
            **retrieval_result,
            "query": query,
            "results": selected,
            "num_results": len(selected),
            "context": "\n\n".join(blocks),
            "sources": sources,
            "coverage": coverage,
        }
