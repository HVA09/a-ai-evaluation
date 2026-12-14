"""Role definitions for local dashboard API credentials.

Roles only grant capabilities represented by explicit scopes. Administrative
key/session operations remain local CLI operations; the HTTP API is read-only.
"""
from __future__ import annotations

READ_SCOPES = frozenset({
    "overview:read", "datasets:read", "experiments:read",
    "compare:read", "rank:read", "regression:read",
})
ADMIN_SCOPES = frozenset({"keys:manage", "sessions:manage"})
SCOPES = READ_SCOPES | ADMIN_SCOPES

ROLE_SCOPES = {
    "viewer": frozenset({"overview:read", "datasets:read", "experiments:read"}),
    "evaluator": READ_SCOPES,
    "admin": READ_SCOPES | ADMIN_SCOPES,
}
ROLES = frozenset(ROLE_SCOPES)


def role_scopes(role: str) -> list[str]:
    """Return the exact sorted scope set granted by a built-in role."""
    if role not in ROLE_SCOPES:
        raise ValueError("role must be one of: admin, evaluator, viewer")
    return sorted(ROLE_SCOPES[role])


def role_for_scopes(scopes) -> str:
    """Infer a built-in role only for an exact match; otherwise use custom."""
    selected = frozenset(scopes)
    for role, granted in ROLE_SCOPES.items():
        if selected == granted:
            return role
    return "custom"


def validate_role_scopes(role: str, scopes) -> None:
    """Reject role records whose stored scopes do not match the role."""
    if role == "custom":
        if not scopes or any(scope not in SCOPES for scope in scopes):
            raise ValueError("custom role requires non-empty supported scopes")
        return
    if role not in ROLE_SCOPES or frozenset(scopes) != ROLE_SCOPES[role]:
        raise ValueError("stored scopes do not match the assigned role")
