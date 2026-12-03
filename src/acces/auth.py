"""Authentification par jeton Bearer pour les démonstrations MaintiDoc."""
from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Mapping

from .permissions import DEFAULT_USERS_CONFIG, UserContext, get_user_context, load_users


def get_user_context_from_token(
    token: str | None,
    config_path: str | Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> UserContext:
    """Résout un Bearer token vers un utilisateur défini côté serveur.

    Les valeurs secrètes sont lues depuis l'environnement (jamais depuis YAML
    ni depuis le navigateur). Un jeton absent, inconnu ou ambigu est refusé.
    """
    candidate = str(token or "").strip()
    if not candidate:
        raise PermissionError("Jeton d'authentification absent")

    env = os.environ if environ is None else environ
    resolved_config = Path(config_path) if config_path is not None else Path(
        env.get("MAINTIDOC_USERS_CONFIG", str(DEFAULT_USERS_CONFIG))
    )
    users = load_users(resolved_config)
    matches: list[str] = []
    for username, record in users.items():
        if not isinstance(record, Mapping):
            continue
        env_name = record.get("token_env")
        if not isinstance(env_name, str) or not env_name.strip():
            continue
        expected = env.get(env_name.strip())
        if isinstance(expected, str) and expected and hmac.compare_digest(candidate, expected):
            matches.append(str(username))

    if len(matches) != 1:
        raise PermissionError("Jeton invalide ou utilisateur non configuré")
    return get_user_context(matches[0], resolved_config)
