from __future__ import annotations

from pathlib import Path

import pytest

from src.acces import (
    get_user_context,
    read_authorized_asset,
    require_payload_access,
    resolve_authorized_asset,
)


@pytest.fixture()
def users_config(tmp_path: Path) -> Path:
    path = tmp_path / "utilisateurs.yaml"
    path.write_text(
        """utilisateurs:
  tech_impression:
    nom: Technicien impression
    groupes: [techniciens_impression]
    actif: true
  tech_etiquetage:
    nom: Technicien etiquetage
    groupes: [techniciens_etiquetage]
    actif: true
  disabled_user:
    groupes: [responsables]
    actif: false
""",
        encoding="utf-8",
    )
    return path


def test_users_receive_only_server_configured_groups(users_config: Path) -> None:
    impression = get_user_context("tech_impression", users_config)
    etiquetage = get_user_context("tech_etiquetage", users_config)

    assert impression.groups == frozenset({"techniciens_impression"})
    assert etiquetage.groups == frozenset({"techniciens_etiquetage"})
    assert impression.groups.isdisjoint(etiquetage.groups)


def test_authorized_user_can_access_matching_payload(users_config: Path) -> None:
    user = get_user_context("tech_etiquetage", users_config)
    require_payload_access(
        user,
        {"document_id": "manuel_labelline_r800", "groupes_acces": ["techniciens_etiquetage", "responsables"]},
    )


def test_other_group_is_denied(users_config: Path) -> None:
    user = get_user_context("tech_impression", users_config)
    with pytest.raises(PermissionError, match="Accès refusé"):
        require_payload_access(
            user,
            {"document_id": "manuel_labelline_r800", "groupes_acces": ["techniciens_etiquetage"]},
        )


def test_unknown_disabled_and_empty_group_users_fail_closed(users_config: Path) -> None:
    with pytest.raises(PermissionError):
        get_user_context("intrus", users_config)
    with pytest.raises(PermissionError):
        get_user_context("disabled_user", users_config)

    user = get_user_context("tech_impression", users_config)
    with pytest.raises(PermissionError):
        require_payload_access(user, {"document_id": "missing-groups"})


def test_direct_asset_read_checks_permission_before_returning_bytes(
    users_config: Path, tmp_path: Path
) -> None:
    asset_root = tmp_path / "assets"
    asset_root.mkdir()
    asset = asset_root / "page_22.png"
    asset.write_bytes(b"fake-image-content")
    metadata = {
        "document_id": "manuel_labelline_r800",
        "groupes_acces": ["techniciens_etiquetage"],
        "image_path": str(asset),
    }

    authorized = get_user_context("tech_etiquetage", users_config)
    content, filename = read_authorized_asset(
        authorized, metadata, allowed_roots=[asset_root]
    )
    assert content == b"fake-image-content"
    assert filename == "page_22.png"

    denied = get_user_context("tech_impression", users_config)
    with pytest.raises(PermissionError):
        read_authorized_asset(denied, metadata, allowed_roots=[asset_root])


def test_direct_asset_path_cannot_escape_allowed_root(
    users_config: Path, tmp_path: Path
) -> None:
    allowed_root = tmp_path / "assets"
    allowed_root.mkdir()
    outside_file = tmp_path / "secret.pdf"
    outside_file.write_bytes(b"private")
    user = get_user_context("tech_impression", users_config)
    metadata = {
        "groupes_acces": ["techniciens_impression"],
        "image_path": str(outside_file),
    }

    with pytest.raises(FileNotFoundError, match="hors des répertoires autorisés"):
        resolve_authorized_asset(user, metadata, allowed_roots=[allowed_root])
