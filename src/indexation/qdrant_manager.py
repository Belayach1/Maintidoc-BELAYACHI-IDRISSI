"""Qdrant collection management and metadata-safe point construction."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import QdrantClient, models


def stable_point_id(collection_name: str, external_id: str) -> str:
    """Generate deterministic Qdrant UUIDs so repeated indexing is idempotent."""
    return str(uuid5(NAMESPACE_URL, f"maintidoc:{collection_name}:{external_id}"))


def derive_document_id(local_path: str | Path) -> str | None:
    """Derive a PDF document ID from .../llamaparse/<document_id>/images/..."""
    parts = list(PurePosixPath(str(local_path)).parts)
    for marker in ("llamaparse",):
        if marker in parts:
            idx = parts.index(marker)
            if idx + 1 < len(parts):
                return parts[idx + 1]
    return None


def infer_page_number(record: Mapping[str, Any]) -> int | None:
    raw = record.get("page_number", record.get("page"))
    if raw not in (None, "", 0):
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    filename = str(record.get("filename", ""))
    match = re.search(r"page[_-](\d+)", filename, flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def metadata_by_document(chunks: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        document_id = str(chunk.get("document_id", "")).strip()
        if not document_id or document_id in result:
            continue
        result[document_id] = {
            key: chunk.get(key)
            for key in (
                "document_id", "titre", "version", "famille", "equipement_id",
                "equipement_ids", "type_document", "groupes_acces", "langue",
                "source_file", "provenance", "usage_test",
            )
        }
    return result


def build_original_image_records(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    for record in records:
        image_path = record.get("image_path")
        if not image_path:
            continue
        payload = dict(record)
        payload.update(
            {
                "record_type": "original_photo",
                "image_path": str(image_path),
                "page": record.get("page"),
                "element_id": record.get("element_id") or record.get("document_id"),
            }
        )
        prepared.append(payload)
    return prepared


def build_parsed_pdf_image_records(
    records: Sequence[Mapping[str, Any]],
    document_metadata: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        image_path = record.get("local_path")
        if not image_path:
            continue
        document_id = derive_document_id(str(image_path))
        if not document_id:
            # Do not index an asset if its originating document cannot be
            # established: its access permissions would be ambiguous.
            continue
        base_metadata = document_metadata.get(document_id)
        if not base_metadata:
            continue
        payload = dict(base_metadata)
        payload.update(
            {
                "record_type": "parsed_pdf_image",
                "document_id": document_id,
                "element_id": f"{document_id}:image:{record.get('index', index)}:{record.get('filename', '')}",
                "type_element": record.get("label") or record.get("category") or "figure",
                "page": infer_page_number(record),
                "image_path": str(image_path),
                "filename": record.get("filename"),
                "category": record.get("category"),
                "content_type": record.get("content_type"),
                "bbox": record.get("bbox"),
                "sublabels": record.get("sublabels"),
            }
        )
        prepared.append(payload)
    return prepared


def _clean_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Remove transient URLs and non-JSON values before sending to Qdrant."""
    cleaned: dict[str, Any] = {}
    for key, value in payload.items():
        if key in {"presigned_url", "original_path"}:
            # Presigned URLs expire; original_path is relative and redundant
            # when image_path already records the container-local asset path.
            continue
        if value is None:
            continue
        if isinstance(value, Path):
            value = str(value)
        cleaned[key] = value
    groups = cleaned.get("groupes_acces")
    if not isinstance(groups, list) or not groups:
        raise ValueError("Refusing to index a record without groupes_acces")
    return cleaned


class QdrantManager:
    def __init__(self, url: str = "http://qdrant:6333", api_key: str | None = None) -> None:
        self.client = QdrantClient(url=url, api_key=api_key)

    def ensure_collection(self, name: str, vector_size: int, recreate: bool = False) -> None:
        exists = self.client.collection_exists(collection_name=name)
        if exists and recreate:
            self.client.delete_collection(collection_name=name)
            exists = False
        if not exists:
            self.client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
            )
            return

        info = self.client.get_collection(collection_name=name)
        vectors_config = info.config.params.vectors
        existing_size = getattr(vectors_config, "size", None)
        if existing_size is None and isinstance(vectors_config, dict):
            existing_size = vectors_config.get("size")
        if existing_size != vector_size:
            raise ValueError(
                f"Collection {name!r} already exists with vector size {existing_size}; "
                f"requested size is {vector_size}. Use a new collection name or --recreate."
            )

    def upsert(
        self,
        collection_name: str,
        external_ids: Sequence[str],
        vectors: Sequence[Sequence[float]],
        payloads: Sequence[Mapping[str, Any]],
        batch_size: int = 64,
    ) -> int:
        if not (len(external_ids) == len(vectors) == len(payloads)):
            raise ValueError("IDs, vectors and payloads must have identical lengths")
        total = 0
        for start in range(0, len(external_ids), batch_size):
            stop = start + batch_size
            points = []
            for external_id, vector, payload in zip(
                external_ids[start:stop], vectors[start:stop], payloads[start:stop]
            ):
                points.append(
                    models.PointStruct(
                        id=stable_point_id(collection_name, str(external_id)),
                        vector=[float(v) for v in vector],
                        payload=_clean_payload(payload),
                    )
                )
            if points:
                self.client.upsert(collection_name=collection_name, points=points, wait=True)
                total += len(points)
        return total
