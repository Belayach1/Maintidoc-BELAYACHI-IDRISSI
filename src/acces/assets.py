"""Accès contrôlé aux fichiers sources, pages et images.

Ce service constitue le contrôle à appeler AVANT de renvoyer un fichier depuis
une route HTTP ou une interface. Il ne crée pas lui-même un serveur HTTP.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from .permissions import UserContext, require_payload_access


DEFAULT_ASSET_ROOTS = (
    Path("/app/corpus"),
    Path("/app/data/processed"),
)


def _inside(path: Path, roots: Sequence[Path]) -> bool:
    for root in roots:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def resolve_authorized_asset(
    user: UserContext,
    asset_metadata: Mapping[str, Any],
    *,
    allowed_roots: Sequence[str | Path] = DEFAULT_ASSET_ROOTS,
) -> Path:
    """Autorise puis résout un chemin d'image/PDF dans les répertoires permis.

    ``asset_metadata`` doit provenir du référentiel serveur (p.ex. payload
    Qdrant ou métadonnées d'ingestion), jamais d'un chemin libre fourni par
    l'utilisateur. Les champs reconnus sont image_path, asset_path et
    source_file. Les groupes sont vérifiés AVANT la résolution du chemin.
    """
    require_payload_access(user, asset_metadata)

    raw_path = (
        asset_metadata.get("image_path")
        or asset_metadata.get("asset_path")
        or asset_metadata.get("source_file")
    )
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise FileNotFoundError("Aucun chemin de fichier dans les métadonnées")

    roots = tuple(Path(root).expanduser().resolve() for root in allowed_roots)
    candidate = Path(raw_path).expanduser()

    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate.resolve())
    else:
        candidates.extend((root / candidate).resolve() for root in roots)

    for resolved in candidates:
        if not _inside(resolved, roots):
            continue
        if resolved.is_file():
            return resolved

    # Même les chemins existants sont refusés s'ils sortent des racines permises.
    raise FileNotFoundError("Fichier absent ou situé hors des répertoires autorisés")


def read_authorized_asset(
    user: UserContext,
    asset_metadata: Mapping[str, Any],
    *,
    allowed_roots: Sequence[str | Path] = DEFAULT_ASSET_ROOTS,
) -> tuple[bytes, str]:
    """Lit un fichier après contrôle d'accès et retourne (contenu, nom fichier)."""
    path = resolve_authorized_asset(user, asset_metadata, allowed_roots=allowed_roots)
    return path.read_bytes(), path.name
