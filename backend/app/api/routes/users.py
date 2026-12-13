from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import _to_user_summary
from app.core.errors import AppError
from app.database.models import AuditLog, Role, User
from app.database.session import get_db_session
from app.observability.logging import get_correlation_id
from app.schemas.auth import UserCreateRequest, UserSummary
from app.security.dependencies import require_permission
from app.security.passwords import hash_password
from app.security.rbac import ROLE_PERMISSIONS, Permission

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserSummary], summary="List users (Admin only)")
async def list_users(
    _admin: Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[UserSummary]:
    """List platform users. Requires 'users:manage' permission."""
    result = await session.execute(
        select(User).order_by(User.created_at).offset(offset).limit(limit)
    )
    return [_to_user_summary(user) for user in result.scalars().all()]


@router.post(
    "",
    response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create user (Admin only)",
)
async def create_user(
    payload: UserCreateRequest,
    admin_user: Annotated[User, Depends(require_permission(Permission.USERS_MANAGE))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> UserSummary:
    """Create a new user account. Requires 'users:manage' permission."""
    existing = await session.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise AppError(
            code="EMAIL_ALREADY_EXISTS",
            message="A user with this email already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )

    role = await session.scalar(select(Role).where(Role.name == payload.role.value))
    if role is None:
        role = Role(
            name=payload.role.value,
            description=f"{payload.role.value} role",
            permissions=[p.value for p in ROLE_PERMISSIONS[payload.role]],
        )
        session.add(role)
        await session.flush()

    new_user = User(
        email=payload.email.lower(),
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role_id=role.id,
        is_active=True,
    )
    session.add(new_user)
    await session.flush()

    session.add(
        AuditLog(
            actor_user_id=admin_user.id,
            actor_type="user",
            event_type="user_created",
            resource_type="user",
            resource_id=str(new_user.id),
            details={"role": role.name},
            correlation_id=get_correlation_id(),
        )
    )
    await session.commit()
    await session.refresh(new_user)
    return _to_user_summary(new_user)
