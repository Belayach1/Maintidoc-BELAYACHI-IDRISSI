"""Centralisation des autorisations MaintiDoc.

Les groupes sont chargés côté serveur depuis config/utilisateurs.yaml.
L'appelant doit fournir un identifiant d'utilisateur déjà authentifié ; il ne
faut jamais utiliser directement une liste de groupes fournie par le client.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_USERS_CONFIG = PROJECT_ROOT / "config" / "utilisateurs.yaml"


@dataclass(frozen=True)
class UserContext:
    """Identité applicative résolue à partir de la configuration serveur."""

    username: str
    display_name: str
    groups: frozenset[str]


def _clean_groups(values: Any) -> frozenset[str]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(str(value).strip() for value in values if str(value).strip())


def load_users(config_path: str | Path = DEFAULT_USERS_CONFIG) -> dict[str, Any]:
    """Charge et valide la section ``utilisateurs`` du YAML serveur."""
    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"Configuration utilisateurs introuvable : {path}")

    with path.open("r", encoding="utf-8") as stream:
        data = yaml.safe_load(stream) or {}

    if not isinstance(data, Mapping):
        raise ValueError("La racine de utilisateurs.yaml doit être un objet YAML")
    users = data.get("utilisateurs")
    if not isinstance(users, Mapping):
        raise ValueError("La configuration doit contenir une section 'utilisateurs'")
    return dict(users)


def get_user_context(
    username: str,
    config_path: str | Path = DEFAULT_USERS_CONFIG,
) -> UserContext:
    """Résout l'utilisateur et ses groupes depuis la configuration serveur.

    Les utilisateurs inconnus, désactivés ou sans groupe sont refusés.
    """
    normalized = str(username or "").strip()
    if not normalized:
        raise PermissionError("Utilisateur non authentifié")

    users = load_users(config_path)
    record = users.get(normalized)
    if not isinstance(record, Mapping):
        raise PermissionError("Utilisateur inconnu")
    if record.get("actif", True) is not True:
        raise PermissionError("Utilisateur désactivé")

    groups = _clean_groups(record.get("groupes"))
    if not groups:
        raise PermissionError("Aucun groupe autorisé pour cet utilisateur")

    display_name = str(record.get("nom") or normalized).strip()
    return UserContext(username=normalized, display_name=display_name, groups=groups)


def can_access_groups(user: UserContext, resource_groups: Any) -> bool:
    """Indique si au moins un groupe utilisateur est autorisé sur la ressource."""
    groups = _clean_groups(resource_groups)
    return bool(user.groups and groups and user.groups.intersection(groups))


def require_group_access(user: UserContext, resource_groups: Any) -> None:
    """Lève PermissionError si les métadonnées de la ressource ne l'autorisent pas."""
    if not can_access_groups(user, resource_groups):
        raise PermissionError("Accès refusé à cette ressource")


def require_payload_access(user: UserContext, payload: Mapping[str, Any]) -> None:
    """Vérifie les droits à partir du payload d'un document ou d'une image Qdrant."""
    if not isinstance(payload, Mapping):
        raise PermissionError("Métadonnées de ressource absentes")
    require_group_access(user, payload.get("groupes_acces"))
