"""Pure-domain role-based access control and company/site scope enforcement."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    """Supported user roles matching the ``users.role`` database constraint."""

    ADMIN = "admin"
    PRODUCTION_MANAGER = "production_manager"
    PLANNER = "planner"
    WAREHOUSE = "warehouse"
    OPERATOR = "operator"
    MAINTENANCE = "maintenance"
    VIEWER = "viewer"


class Permission(StrEnum):
    """Fine-grained action permissions enforced by domain and service layers."""

    SITES_READ = "sites:read"
    SITES_MANAGE = "sites:manage"
    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"
    AUDIT_READ = "audit:read"
    MACHINES_READ = "machines:read"
    MACHINES_WRITE = "machines:write"
    ORDERS_READ = "orders:read"
    ORDERS_WRITE = "orders:write"
    PLANS_READ = "plans:read"
    PLANS_CREATE = "plans:create"
    PLANS_APPROVE = "plans:approve"
    PLANS_ACTIVATE = "plans:activate"
    IMPORTS_EXECUTE = "imports:execute"
    ACTUALS_WRITE = "actuals:write"
    MAINTENANCE_WRITE = "maintenance:write"
    INVENTORY_READ = "inventory:read"
    INVENTORY_WRITE = "inventory:write"


ROLE_PERMISSIONS: Mapping[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(
        {
            Permission.SITES_READ,
            Permission.SITES_MANAGE,
            Permission.USERS_READ,
            Permission.USERS_MANAGE,
            Permission.AUDIT_READ,
            Permission.MACHINES_READ,
            Permission.MACHINES_WRITE,
            Permission.ORDERS_READ,
            Permission.PLANS_READ,
            Permission.INVENTORY_READ,
        }
    ),
    Role.PRODUCTION_MANAGER: frozenset(
        {
            Permission.SITES_READ,
            Permission.AUDIT_READ,
            Permission.MACHINES_READ,
            Permission.ORDERS_READ,
            Permission.ORDERS_WRITE,
            Permission.PLANS_READ,
            Permission.PLANS_APPROVE,
            Permission.PLANS_ACTIVATE,
            Permission.INVENTORY_READ,
        }
    ),
    Role.PLANNER: frozenset(
        {
            Permission.SITES_READ,
            Permission.MACHINES_READ,
            Permission.MACHINES_WRITE,
            Permission.ORDERS_READ,
            Permission.ORDERS_WRITE,
            Permission.IMPORTS_EXECUTE,
            Permission.PLANS_READ,
            Permission.PLANS_CREATE,
            Permission.INVENTORY_READ,
            Permission.INVENTORY_WRITE,
        }
    ),
    Role.WAREHOUSE: frozenset(
        {
            Permission.SITES_READ,
            Permission.ORDERS_READ,
            Permission.PLANS_READ,
            Permission.INVENTORY_READ,
            Permission.INVENTORY_WRITE,
        }
    ),
    Role.OPERATOR: frozenset(
        {
            Permission.SITES_READ,
            Permission.MACHINES_READ,
            Permission.PLANS_READ,
            Permission.ACTUALS_WRITE,
        }
    ),
    Role.MAINTENANCE: frozenset(
        {
            Permission.SITES_READ,
            Permission.MACHINES_READ,
            Permission.MAINTENANCE_WRITE,
            Permission.PLANS_READ,
        }
    ),
    Role.VIEWER: frozenset(
        {
            Permission.SITES_READ,
            Permission.MACHINES_READ,
            Permission.ORDERS_READ,
            Permission.PLANS_READ,
            Permission.INVENTORY_READ,
        }
    ),
}


@dataclass(frozen=True)
class Principal:
    """Authenticated user identity and server-resolved tenant/site scope."""

    user_id: uuid.UUID
    company_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    allowed_site_ids: frozenset[uuid.UUID]
    session_token_hash: str


class AuthorizationError(Exception):
    """Raised when a principal lacks permission or tenant/site scope."""

    def __init__(self, code: str, message: str = "Forbidden") -> None:
        self.code = code
        super().__init__(message)


def has_permission(role: Role, permission: Permission) -> bool:
    """Return True if the role grants the given permission."""
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def get_role_permissions(role: Role) -> frozenset[Permission]:
    """Return all permissions assigned to a role."""
    return ROLE_PERMISSIONS.get(role, frozenset())


def require_permission(principal: Principal, permission: Permission) -> None:
    """Require that the principal's role includes the given permission."""
    if not has_permission(principal.role, permission):
        raise AuthorizationError("PERMISSION_DENIED")


def require_company_access(principal: Principal, target_company_id: uuid.UUID) -> None:
    """Require that target_company_id matches the principal's own company."""
    if principal.company_id != target_company_id:
        raise AuthorizationError("COMPANY_SCOPE_DENIED")


def require_site_access(
    principal: Principal,
    target_company_id: uuid.UUID,
    target_site_id: uuid.UUID,
) -> None:
    """Require matching company AND explicit user_sites assignment for target_site_id."""
    require_company_access(principal, target_company_id)
    if target_site_id not in principal.allowed_site_ids:
        raise AuthorizationError("SITE_SCOPE_DENIED")


def authorize(
    principal: Principal,
    permission: Permission,
    *,
    company_id: uuid.UUID,
    site_id: uuid.UUID | None = None,
) -> None:
    """Enforce deny-by-default RBAC and company/site scope authorization."""
    require_permission(principal, permission)
    require_company_access(principal, company_id)
    if site_id is not None:
        require_site_access(principal, company_id, site_id)
