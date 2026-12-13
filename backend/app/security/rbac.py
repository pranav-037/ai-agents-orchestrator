from enum import StrEnum


class RoleName(StrEnum):
    """Canonical platform RBAC roles."""

    ADMIN = "Admin"
    MANAGER = "Manager"
    EMPLOYEE = "Employee"
    VIEWER = "Viewer"


class Permission(StrEnum):
    """Granular authorization permissions."""

    RECORDS_READ = "records:read"
    INVOICES_READ = "invoices:read"
    WORKFLOWS_RUN = "workflows:run"
    AUDIT_READ = "audit:read"
    ACTIONS_APPROVE = "actions:approve"
    ACTIONS_EXECUTE = "actions:execute"
    USERS_MANAGE = "users:manage"


ROLE_PERMISSIONS: dict[RoleName, list[Permission]] = {
    RoleName.VIEWER: [
        Permission.RECORDS_READ,
        Permission.INVOICES_READ,
    ],
    RoleName.EMPLOYEE: [
        Permission.RECORDS_READ,
        Permission.INVOICES_READ,
        Permission.WORKFLOWS_RUN,
    ],
    RoleName.MANAGER: [
        Permission.RECORDS_READ,
        Permission.INVOICES_READ,
        Permission.WORKFLOWS_RUN,
        Permission.AUDIT_READ,
        Permission.ACTIONS_APPROVE,
        Permission.ACTIONS_EXECUTE,
    ],
    RoleName.ADMIN: [
        Permission.RECORDS_READ,
        Permission.INVOICES_READ,
        Permission.WORKFLOWS_RUN,
        Permission.AUDIT_READ,
        Permission.ACTIONS_APPROVE,
        Permission.ACTIONS_EXECUTE,
        Permission.USERS_MANAGE,
    ],
}


def get_permissions_for_role(
    role_name: str, stored_permissions: list[str] | None = None
) -> set[str]:
    """Return effective permissions for a role."""
    if stored_permissions:
        return set(stored_permissions)
    try:
        canonical = RoleName(role_name)
        return {p.value for p in ROLE_PERMISSIONS[canonical]}
    except ValueError:
        return set()
