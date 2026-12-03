"""Contrôle d'accès MaintiDoc."""

from .assets import read_authorized_asset, resolve_authorized_asset
from .permissions import (
    UserContext,
    can_access_groups,
    get_user_context,
    load_users,
    require_group_access,
    require_payload_access,
)

__all__ = [
    "UserContext",
    "can_access_groups",
    "get_user_context",
    "load_users",
    "read_authorized_asset",
    "require_group_access",
    "require_payload_access",
    "resolve_authorized_asset",
]
