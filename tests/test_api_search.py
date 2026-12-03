from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from src.api import main


class FakeSearchEngine:
    def __init__(self):
        self.call = None
        self.temp_image_path = None

    def search_text_only(self, query, *, allowed_groups, limit):
        self.call = ("text-only", query, list(allowed_groups), limit)
        return [
            {
                "result_id": "text_chunk:manual:page-2",
                "point_id": "text-point",
                "collection": "maintidoc_text_bge_m3",
                "rank": 1,
                "rrf_score": 0.016,
                "sources": ["text"],
                "vector_scores": {"text": 0.8},
                "payload": {
                    "record_type": "text_chunk",
                    "document_id": "manual",
                    "titre": "Manuel MarkJet",
                    "page": 2,
                    "groupes_acces": ["techniciens_impression"],
                    "contenu": "Extrait de test",
                    "image_path": "/private/internal/path.png",
                },
            }
        ]

    def search_multimodal(self, query=None, *, image_path=None, allowed_groups, limit):
        self.call = ("multimodal", query, list(allowed_groups), limit)
        self.temp_image_path = str(image_path) if image_path else None
        return [
            {
                "result_id": "original_photo:photo:1",
                "point_id": "image-point",
                "collection": "maintidoc_images_clip_multilingual_v1",
                "rank": 1,
                "rrf_score": 0.03,
                "sources": ["visual_image"],
                "vector_scores": {"visual_image": 0.9},
                "payload": {
                    "record_type": "original_photo",
                    "document_id": "photo",
                    "titre": "Photo autorisée",
                    "groupes_acces": ["techniciens_impression"],
                    "image_path": "/private/internal/photo.png",
                },
            }
        ]


@pytest.fixture()
def search_api(tmp_path, monkeypatch):
    config = tmp_path / "utilisateurs.yaml"
    config.write_text(
        "utilisateurs:\n"
        "  impression:\n"
        "    nom: Technicien impression\n"
        "    groupes: [techniciens_impression]\n"
        "    token_env: TEST_SEARCH_TOKEN\n"
        "    actif: true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAINTIDOC_USERS_CONFIG", str(config))
    monkeypatch.setenv("TEST_SEARCH_TOKEN", "search-secret")
    engine = FakeSearchEngine()
    main.app.dependency_overrides[main.get_search_engine] = lambda: engine
    with TestClient(main.app) as client:
        yield client, engine
    main.app.dependency_overrides.clear()


def _auth():
    return {"Authorization": "Bearer search-secret"}


def _png_bytes():
    buffer = BytesIO()
    Image.new("RGB", (8, 8), "orange").save(buffer, format="PNG")
    return buffer.getvalue()


def test_search_requires_authentication(search_api):
    client, _ = search_api
    response = client.post("/api/search", data={"query": "voyant", "mode": "text-only"})
    assert response.status_code == 401


def test_text_search_uses_server_side_groups_and_hides_internal_paths(search_api):
    client, engine = search_api
    response = client.post(
        "/api/search",
        headers={**_auth(), "X-Groups": "responsables,techniciens_etiquetage"},
        data={"query": "voyant orange", "mode": "text-only", "limit": "5", "groups": "responsables"},
    )
    assert response.status_code == 200
    assert engine.call == ("text-only", "voyant orange", ["techniciens_impression"], 5)
    item = response.json()["results"][0]
    assert item["preview_kind"] == "page"
    assert item["excerpt"] == "Extrait de test"
    assert "image_path" not in item["payload"]
    assert "/private/internal" not in response.text


def test_multimodal_search_accepts_valid_image_and_deletes_temp_file(search_api):
    client, engine = search_api
    response = client.post(
        "/api/search",
        headers=_auth(),
        data={"query": "quel voyant", "mode": "multimodal", "limit": "5"},
        files={"image": ("query.png", _png_bytes(), "image/png")},
    )
    assert response.status_code == 200
    assert engine.call == ("multimodal", "quel voyant", ["techniciens_impression"], 5)
    assert engine.temp_image_path is not None
    assert not Path(engine.temp_image_path).exists()
    assert response.json()["results"][0]["preview_kind"] == "asset"


def test_multimodal_search_rejects_invalid_image(search_api):
    client, _ = search_api
    response = client.post(
        "/api/search",
        headers=_auth(),
        data={"mode": "multimodal"},
        files={"image": ("not-image.png", b"not an image", "image/png")},
    )
    assert response.status_code == 415


def test_search_requires_query_or_image(search_api):
    client, _ = search_api
    response = client.post(
        "/api/search",
        headers=_auth(),
        data={"mode": "multimodal"},
    )
    assert response.status_code == 422
