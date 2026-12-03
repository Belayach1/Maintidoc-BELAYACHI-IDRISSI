from types import SimpleNamespace

import numpy as np
import pytest

from src.recherche.common import build_access_filter
from src.recherche.fusion_rrf import reciprocal_rank_fusion
from src.recherche.text_search import TextSearch


def _result(point_id, element_id, rank_score=0.8, record_type="text_chunk"):
    return {
        "point_id": point_id,
        "collection": "test",
        "vector_score": rank_score,
        "payload": {
            "document_id": "manual_a",
            "element_id": element_id,
            "record_type": record_type,
            "groupes_acces": ["techniciens_impression"],
        },
    }


def test_access_filter_rejects_empty_groups():
    with pytest.raises(ValueError, match="authorized group"):
        build_access_filter([])


def test_access_filter_uses_groupes_acces_match_any():
    query_filter = build_access_filter(["techniciens_impression", "responsables"])
    condition = query_filter.must[0]
    assert condition.key == "groupes_acces"
    assert sorted(condition.match.any) == ["responsables", "techniciens_impression"]


def test_rrf_merges_same_result_and_returns_ranked_items():
    text = [_result("1", "chunk-1"), _result("2", "chunk-2")]
    visual = [_result("3", "image-1", record_type="parsed_pdf_image"), _result("4", "chunk-1")]

    fused = reciprocal_rank_fusion(
        [("text", text), ("visual", visual)], limit=5, k=60
    )

    assert len(fused) == 3
    merged_chunk = next(item for item in fused if item["payload"]["element_id"] == "chunk-1")
    assert set(merged_chunk["sources"]) == {"text", "visual"}
    assert merged_chunk["rrf_score"] > 1 / 61
    assert fused[0]["rank"] == 1


def test_text_search_applies_filter_before_query():
    class FakeEmbedder:
        def encode(self, texts):
            assert texts == ["question technique"]
            return np.asarray([[0.1, 0.2, 0.3]], dtype=np.float32)

    class FakeClient:
        def query_points(self, **kwargs):
            self.kwargs = kwargs
            point = SimpleNamespace(
                id="point-1",
                score=0.91,
                payload={
                    "document_id": "manual_a",
                    "element_id": "chunk-1",
                    "groupes_acces": ["techniciens_impression"],
                },
            )
            return SimpleNamespace(points=[point])

    client = FakeClient()
    service = TextSearch(client=client, embedder=FakeEmbedder())
    results = service.search(
        "question technique",
        allowed_groups=["techniciens_impression"],
        limit=5,
    )

    assert len(results) == 1
    assert client.kwargs["query_filter"].must[0].key == "groupes_acces"
    assert results[0]["payload"]["document_id"] == "manual_a"


def test_text_search_requires_authorized_groups_even_for_valid_query():
    class FakeEmbedder:
        def encode(self, texts):
            return np.asarray([[0.1, 0.2]], dtype=np.float32)

    class FakeClient:
        def query_points(self, **kwargs):
            raise AssertionError("Qdrant must not be queried without access groups")

    service = TextSearch(client=FakeClient(), embedder=FakeEmbedder())
    with pytest.raises(ValueError, match="authorized group"):
        service.search("question", allowed_groups=[])
