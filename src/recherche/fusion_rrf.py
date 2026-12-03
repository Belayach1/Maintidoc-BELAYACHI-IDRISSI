"""Reciprocal Rank Fusion for combining ranked MaintiDoc result lists."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence


def _result_key(result: Mapping[str, Any]) -> str:
    payload = result.get("payload") or {}
    document_id = payload.get("document_id")
    element_id = payload.get("element_id")
    record_type = payload.get("record_type", "unknown")
    if document_id and element_id:
        return f"{record_type}:{document_id}:{element_id}"
    return str(result.get("point_id") or result.get("id") or repr(result))


def reciprocal_rank_fusion(
    ranked_lists: Sequence[tuple[str, Sequence[Mapping[str, Any]]]],
    *,
    limit: int = 5,
    k: int = 60,
    weights: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Fuse ranked lists using score += weight / (k + 1-based rank).

    Results referring to the same Qdrant point are merged. Different record types
    (text chunks, original photos, parsed PDF images) remain distinct.
    """
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if k < 0:
        raise ValueError("k must be >= 0")

    fused: dict[str, dict[str, Any]] = {}
    totals: defaultdict[str, float] = defaultdict(float)
    sources: defaultdict[str, list[str]] = defaultdict(list)
    source_ranks: defaultdict[str, dict[str, int]] = defaultdict(dict)
    source_scores: defaultdict[str, dict[str, float]] = defaultdict(dict)

    for source_name, results in ranked_lists:
        weight = float((weights or {}).get(source_name, 1.0))
        if weight <= 0:
            continue
        for rank, result in enumerate(results, start=1):
            key = _result_key(result)
            totals[key] += weight / (k + rank)
            if key not in fused:
                fused[key] = {
                    "result_id": key,
                    "payload": dict(result.get("payload") or {}),
                    "point_id": result.get("point_id"),
                    "collection": result.get("collection"),
                }
            if source_name not in sources[key]:
                sources[key].append(source_name)
            source_ranks[key][source_name] = rank
            if result.get("vector_score") is not None:
                source_scores[key][source_name] = float(result["vector_score"])

    ordered = sorted(totals, key=lambda key: (-totals[key], key))[:limit]
    output: list[dict[str, Any]] = []
    for final_rank, key in enumerate(ordered, start=1):
        item = dict(fused[key])
        item.update(
            {
                "rank": final_rank,
                "rrf_score": totals[key],
                "sources": sources[key],
                "source_ranks": source_ranks[key],
                "vector_scores": source_scores[key],
            }
        )
        output.append(item)
    return output
