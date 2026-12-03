from __future__ import annotations

from types import SimpleNamespace

import fitz
import pytest
from fastapi.testclient import TestClient

from src.api import main


class FakeQdrant:
    def __init__(self, payloads):
        self.payloads = payloads

    def retrieve(self, *, collection_name, ids, with_payload, with_vectors):
        payload = self.payloads.get(ids[0])
        return [] if payload is None else [SimpleNamespace(payload=payload)]


@pytest.fixture()
def api_setup(tmp_path, monkeypatch):
    config = tmp_path / "utilisateurs.yaml"
    config.write_text(
        "utilisateurs:\n"
        "  impression:\n"
        "    nom: Technicien impression\n"
        "    groupes: [techniciens_impression]\n"
        "    token_env: TEST_TOKEN_IMPRESSION\n"
        "    actif: true\n"
        "  etiquetage:\n"
        "    nom: Technicien etiquetage\n"
        "    groupes: [techniciens_etiquetage]\n"
        "    token_env: TEST_TOKEN_ETIQUETAGE\n"
        "    actif: true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("MAINTIDOC_USERS_CONFIG", str(config))
    monkeypatch.setenv("TEST_TOKEN_IMPRESSION", "impression-secret")
    monkeypatch.setenv("TEST_TOKEN_ETIQUETAGE", "etiquetage-secret")

    pdf_path = tmp_path / "manual.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "MaintiDoc page sécurisée")
    document.save(pdf_path)
    document.close()

    image_path = tmp_path / "photo.png"
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 0)
    pix.clear_with(255)
    pix.save(image_path)

    fake_qdrant = FakeQdrant(
        {
            "pdf-point": {
                "groupes_acces": ["techniciens_impression"],
                "source_file": str(pdf_path),
                "page": 1,
            },
            "image-point": {
                "groupes_acces": ["techniciens_etiquetage"],
                "image_path": str(image_path),
            },
            "bad-path-point": {
                "groupes_acces": ["techniciens_impression"],
                "image_path": "/etc/passwd",
            },
        }
    )
    monkeypatch.setattr(main, "ASSET_ROOTS", (tmp_path,))
    main.app.dependency_overrides[main.get_qdrant_client] = lambda: fake_qdrant
    with TestClient(main.app) as client:
        yield client
    main.app.dependency_overrides.clear()


def test_api_requires_bearer_token(api_setup):
    response = api_setup.get("/api/me")
    assert response.status_code == 401


def test_api_uses_server_side_groups_not_client_header(api_setup):
    response = api_setup.get(
        "/api/me",
        headers={
            "Authorization": "Bearer impression-secret",
            "X-Groups": "responsables,techniciens_etiquetage",
        },
    )
    assert response.status_code == 200
    assert response.json()["groups"] == ["techniciens_impression"]


def test_asset_route_denies_other_group(api_setup):
    response = api_setup.get(
        "/api/assets/maintidoc_images_clip_multilingual_v1/image-point",
        headers={"Authorization": "Bearer impression-secret"},
    )
    assert response.status_code == 403


def test_asset_route_serves_authorized_image(api_setup):
    response = api_setup.get(
        "/api/assets/maintidoc_images_clip_multilingual_v1/image-point",
        headers={"Authorization": "Bearer etiquetage-secret"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["cache-control"] == "private, no-store"


def test_page_route_renders_only_authorized_pdf_page(api_setup):
    response = api_setup.get(
        "/api/pages/maintidoc_text_bge_m3/pdf-point",
        headers={"Authorization": "Bearer impression-secret"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_asset_route_rejects_path_outside_allowed_roots(api_setup):
    response = api_setup.get(
        "/api/assets/maintidoc_images_clip_multilingual_v1/bad-path-point",
        headers={"Authorization": "Bearer impression-secret"},
    )
    assert response.status_code == 404
