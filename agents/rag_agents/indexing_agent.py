"""Index invoice and report chunks and publish complete versions in Qdrant."""

import hashlib
import json
import math
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from qdrant_client import models


class IndexingAgent:
    def __init__(
        self, splitter, embedding_model, qdrant_client,
        collection_name="invoice_audit", *, embedding_model_key=None,
        embedding_dimension=None, create_payload_indexes: bool = True,
    ):
        self.splitter = splitter
        self.embedding_model = embedding_model
        self.qdrant = qdrant_client
        self.collection_name = collection_name
        self.manifest_collection = f"{collection_name}_manifests"
        self.model_key = embedding_model_key or getattr(embedding_model, "model_id", None)
        if not self.model_key:
            raise ValueError("Provide embedding_model_key for this embedding model.")
        if embedding_dimension is not None and embedding_dimension < 1:
            raise ValueError("embedding_dimension must be positive.")
        self.embedding_dimension = embedding_dimension
        self.create_payload_indexes = create_payload_indexes

    @staticmethod
    def _match(key, value):
        return models.FieldCondition(key=key, match=models.MatchValue(value=value))

    def chunk_text(self, text: str, metadata: dict) -> list[dict]:
        parts = self.splitter.split_text(text.strip())
        return [
            {
                "text": part,
                "metadata": {**metadata, "chunk_index": i, "total_chunks": len(parts)},
            }
            for i, part in enumerate(parts)
        ]

    def embed_chunks(self, chunks: list[dict]) -> list[list[float]]:
        texts = []
        for chunk in chunks:
            number = chunk["metadata"].get("invoice_number")
            text = chunk["text"]
            if number:
                text = f"Invoice number: {number}\n{text}"
            texts.append(text)
        return self.embedding_model.embed_documents(texts)

    def _ensure_collection(self, name, size, distance):
        if not self.qdrant.collection_exists(name):
            try:
                self.qdrant.create_collection(
                    collection_name=name,
                    vectors_config=models.VectorParams(size=size, distance=distance),
                )
            except Exception:
                # Another worker may have created it after the existence check.
                if not self.qdrant.collection_exists(name):
                    raise

        info = self.qdrant.get_collection(name)
        config = info.config.params.vectors
        if (
            not isinstance(config, models.VectorParams)
            or config.size != size
            or config.distance != distance
        ):
            raise ValueError(
                f"{name!r} requires an unnamed {size}-dimension {distance} vector."
            )
        return info

    def _active_manifest(self, invoice_id):
        if not self.qdrant.collection_exists(self.manifest_collection):
            return None
        points = self.qdrant.retrieve(
            collection_name=self.manifest_collection,
            ids=[invoice_id],
            with_payload=True,
            with_vectors=False,
            consistency="all",
        )
        return points[0].payload if points else None

    def active_chunks_filter(self, requested_filter=None, *, invoice_id=None):
        """Combine caller filters with the published-version visibility rules."""
        legacy = models.IsEmptyCondition(
            is_empty=models.PayloadField(key="document_version")
        )
        requested = [requested_filter] if requested_filter is not None else []

        if invoice_id is not None:
            invoice_id = str(UUID(str(invoice_id)))
            manifest = self._active_manifest(invoice_id)
            visible = self._match("document_version", manifest["version"]) if manifest else legacy
            return models.Filter(must=[*requested, self._match("invoice_id", invoice_id), visible])

        manifests = []
        if self.qdrant.collection_exists(self.manifest_collection):
            offset = None
            while True:
                points, offset = self.qdrant.scroll(
                    collection_name=self.manifest_collection,
                    offset=offset,
                    limit=256,
                    with_payload=True,
                    with_vectors=False,
                    consistency="all",
                )
                manifests.extend(point.payload for point in points)
                if offset is None:
                    break

        if not manifests:
            return models.Filter(must=[*requested, legacy])

        published = models.FieldCondition(
            key="document_version",
            match=models.MatchAny(any=[manifest["version"] for manifest in manifests]),
        )
        managed = models.FieldCondition(
            key="invoice_id",
            match=models.MatchAny(any=[manifest["invoice_id"] for manifest in manifests]),
        )
        unmanaged_legacy = models.Filter(must=[legacy], must_not=[managed])
        return models.Filter(
            must=[*requested, models.Filter(should=[published, unmanaged_legacy])]
        )

    def _upsert(self, collection, points):
        result = self.qdrant.upsert(
            collection_name=collection,
            points=points,
            wait=True,
            ordering=models.WriteOrdering.STRONG,
        )
        if result.status != models.UpdateStatus.COMPLETED:
            raise RuntimeError(f"Qdrant did not confirm the write to {collection!r}.")

    def run(
        self, *, invoice_id: str | UUID, invoice_text: str,
        audit_report_text: str, vendor: str, language: str,
        invoice_number: str | None = None,
    ) -> dict[str, int]:
        invoice_id = str(UUID(str(invoice_id)))
        invoice_number = invoice_number.strip() if invoice_number is not None else None
        if not invoice_text.strip() or not audit_report_text.strip():
            raise ValueError("Invoice text and audit report text are required.")
        if invoice_number == "":
            raise ValueError("invoice_number must contain text when supplied.")

        metadata = {
            "invoice_id": invoice_id,
            "vendor": vendor,
            "language": language,
        }
        if invoice_number is not None:
            metadata["invoice_number"] = invoice_number

        invoice_chunks = self.chunk_text(invoice_text, {**metadata, "source_type": "invoice"})
        report_chunks = self.chunk_text(audit_report_text, {**metadata, "source_type": "report"})
        if not invoice_chunks or not report_chunks:
            raise ValueError("The splitter must produce chunks for both documents.")

        chunks = invoice_chunks + report_chunks
        counts = {
            "invoice_chunks": len(invoice_chunks),
            "report_chunks": len(report_chunks),
            "total_chunks": len(chunks),
        }
        content = {
            "format_version": 1,
            "model": self.model_key,
            "configured_dimension": self.embedding_dimension,
            "chunks": chunks,
        }
        encoded = json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")
        content_hash = hashlib.sha256(encoded).hexdigest()

        active = self._active_manifest(invoice_id)
        if (
            active
            and active.get("content_hash", active["version"]) == content_hash
            and self.qdrant.collection_exists(self.collection_name)
        ):
            size = self.embedding_dimension or active["dimension"]
            self._ensure_collection(self.collection_name, size, models.Distance.COSINE)
            for source_type, expected in (
                ("invoice", counts["invoice_chunks"]),
                ("report", counts["report_chunks"]),
            ):
                stored = self.qdrant.count(
                    collection_name=self.collection_name,
                    count_filter=models.Filter(
                        must=[
                            self._match("invoice_id", invoice_id),
                            self._match("document_version", active["version"]),
                            self._match("source_type", source_type),
                        ]
                    ),
                    exact=True,
                )
                if stored.count != expected:
                    break
            else:
                return {"success": True, **counts}

        # Each write attempt owns its points even if another writer is indexing
        # the same input or an earlier attempt published the same content.
        version = str(uuid4())

        vectors = self.embed_chunks(chunks)
        if len(vectors) != len(chunks):
            raise ValueError("Expected exactly one embedding per chunk.")
        dimension = len(vectors[0])
        if dimension == 0 or any(len(vector) != dimension for vector in vectors):
            raise ValueError("Embeddings must have a consistent, nonzero dimension.")
        if self.embedding_dimension is not None and self.embedding_dimension != dimension:
            raise ValueError("Embedding size does not match embedding_dimension.")

        if any(
            not all(math.isfinite(value) for value in vector) or not any(vector)
            for vector in vectors
        ):
            raise ValueError("Cosine embeddings must be finite and nonzero.")

        info = self._ensure_collection(self.collection_name, dimension, models.Distance.COSINE)
        if self.create_payload_indexes:
            self._ensure_payload_indexes(info)

        self._ensure_collection(self.manifest_collection, 1, models.Distance.DOT)
        points = []
        for chunk, vector in zip(chunks, vectors, strict=True):
            meta = chunk["metadata"]
            point_key = f"{version}/{meta['source_type']}/{meta['chunk_index']}"
            points.append(
                models.PointStruct(
                    id=str(uuid5(NAMESPACE_URL, point_key)),
                    vector=vector,
                    payload={**meta, "document_version": version, "chunk_text": chunk["text"]},
                )
            )

        for start in range(0, len(points), 128):
            self._upsert(self.collection_name, points[start:start + 128])

        # Publish only after every batch has been acknowledged as completed.
        self._upsert(
            self.manifest_collection,
            [
                models.PointStruct(
                    id=invoice_id,
                    vector=[1.0],
                    payload={
                        "invoice_id": invoice_id,
                        "version": version,
                        "content_hash": content_hash,
                        "dimension": dimension,
                    },
                )
            ],
        )
        return {"success": True, **counts}

    def _ensure_payload_indexes(self, info):
        for field in ("invoice_id", "invoice_number", "source_type", "document_version"):
            existing = (info.payload_schema or {}).get(field)
            if existing is None:
                self.qdrant.create_payload_index(
                    collection_name=self.collection_name,
                    field_name=field,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                    wait=True,
                )
            elif existing.data_type != models.PayloadSchemaType.KEYWORD:
                raise ValueError(f"Qdrant payload field {field!r} must have a keyword index.")
