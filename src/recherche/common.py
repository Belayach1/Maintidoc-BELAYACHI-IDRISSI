"""Shared Qdrant retrieval helpers with mandatory access filtering."""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from qdrant_client import models


def build_access_filter(allowed_groups: Sequence[str]) -> models.Filter:
    """Build a Qdrant filter that only returns records visible to these groups.

    An empty group list is rejected deliberately: it must never mean "all documents".
    Qdrant applies this filter during retrieval, before points are returned.
    """
    groups = sorted({str(group).strip() for group in allowed_groups if str(group).strip()})
    if not groups:
        raise ValueError("At least one authorized group is required for retrieval")
    return models.Filter(
        must=[
            models.FieldCondition(
                key="groupes_acces",
                match=models.MatchAny(any=groups),
            )
        ]
    )


def query_qdrant(
    client: Any,
    *,
    collection_name: str,
    vector: Sequence[float],
    allowed_groups: Sequence[str],
    limit: int,
) -> list[dict[str, Any]]:
    """Run a nearest-neighbour query and normalize Qdrant points."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if not vector:
        raise ValueError("Query vector is empty")

    response = client.query_points(
        collection_name=collection_name,
        query=[float(value) for value in vector],
        query_filter=build_access_filter(allowed_groups),
        limit=limit,
        with_payload=True,
        with_vectors=False,
    )

    results: list[dict[str, Any]] = []
    for point in response.points:
        payload = dict(point.payload or {})
        # Defence in depth: fail closed if an indexed point has no permission data.
        payload_groups = payload.get("groupes_acces")
        if not isinstance(payload_groups, list) or not payload_groups:
            continue
        results.append(
            {
                "point_id": str(point.id),
                "collection": collection_name,
                "vector_score": float(point.score),
                "payload": payload,
            }
        )
    return results
