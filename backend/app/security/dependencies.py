import uuid
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import AuditLog, User
from app.database.session import get_db_session
from app.observability.logging import get_correlation_id, get_logger
from app.security.jwt import decode_access_token
from app.security.rbac import Permission, get_permissions_for_role

logger = get_logger(__name__)
_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Authenticate Bearer JWT and return the active User from the database."""
    if credentials is None or not credentials.credentials:
        raise AppError(
            code="AUTHENTICATION_REQUIRED",
            message="Authentication credentials were not provided.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    payload = decode_access_token(credentials.credentials, settings)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppError(
            code="INVALID_TOKEN",
            message="Token subject is malformed.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(
            code="USER_INACTIVE_OR_NOT_FOUND",
            message="Authenticated user account is missing or inactive.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    return user


def require_permission(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """Return a FastAPI dependency that enforces a specific RBAC permission."""

    async def _permission_checker(
        request: Request,
        current_user: Annotated[User, Depends(get_current_user)],
        session: Annotated[AsyncSession, Depends(get_db_session)],
    ) -> User:
        role_name = current_user.role.name if current_user.role else ""
        stored_perms = current_user.role.permissions if current_user.role else []
        effective = get_permissions_for_role(role_name, stored_perms)

        if permission.value not in effective:
            logger.warning(
                "access_denied",
                user_id=str(current_user.id),
                role=role_name,
                required_permission=permission.value,
                path=request.url.path,
            )
            audit_entry = AuditLog(
                actor_user_id=current_user.id,
                actor_type="user",
                event_type="access_denied",
                resource_type="endpoint",
                resource_id=request.url.path,
                details={
                    "role": role_name,
                    "required_permission": permission.value,
                    "method": request.method,
                },
                correlation_id=get_correlation_id(),
            )
            session.add(audit_entry)
            await session.commit()

            raise AppError(
                code="PERMISSION_DENIED",
                message=f"Role '{role_name}' lacks required permission '{permission.value}'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        return current_user

    return _permission_checker
