"""Role-based authorization and request identity helpers."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, Header, HTTPException, status

from backend.config import get_settings

UserRole = Literal["viewer", "operator", "manager", "admin"]

ROLE_LEVEL: dict[str, int] = {
    "viewer": 1,
    "operator": 2,
    "manager": 3,
    "admin": 4,
}


@dataclass(frozen=True)
class Actor:
    name: str
    role: UserRole


def get_current_actor(
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_operator_name: str | None = Header(default=None, alias="X-Operator-Name"),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> Actor:
    """Extract and validate caller identity & optional API key."""
    settings = get_settings()

    if settings.api_access_token:
        provided = (x_api_key or "").strip()
        if not provided or not hmac.compare_digest(provided, settings.api_access_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing X-API-Key header.",
            )

    raw_role = (x_user_role or settings.default_user_role).strip().lower()
    if raw_role not in ROLE_LEVEL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{raw_role}'. Allowed roles: {', '.join(ROLE_LEVEL.keys())}.",
        )

    actor_name = (x_operator_name or f"{raw_role}_user").strip()[:100]
    if not actor_name:
        actor_name = f"{raw_role}_user"

    return Actor(name=actor_name, role=raw_role)  # type: ignore[arg-type]


def require_role(min_role: UserRole):
    """FastAPI dependency factory enforcing minimum RBAC role level."""

    def _checker(actor: Actor = Depends(get_current_actor)) -> Actor:
        if ROLE_LEVEL[actor.role] < ROLE_LEVEL[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role '{actor.role}' is not authorized for this action. "
                    f"Minimum required role: '{min_role}'."
                ),
            )
        return actor

    return _checker
