from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import AuditLog, Role, User
from app.database.session import get_db_session
from app.observability.logging import get_correlation_id, get_logger
from app.schemas.auth import LoginRequest, TokenResponse, UserCreateRequest, UserSummary
from app.security.dependencies import get_current_user
from app.security.jwt import create_access_token
from app.security.passwords import hash_password, verify_password
from app.security.rbac import ROLE_PERMISSIONS, Permission, RoleName, get_permissions_for_role

logger = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])
_optional_bearer = HTTPBearer(auto_error=False)


def _to_user_summary(user: User) -> UserSummary:
    role_name = user.role.name if user.role else ""
    stored_perms = user.role.permissions if user.role else []
    perms = sorted(get_permissions_for_role(role_name, stored_perms))
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=role_name,
        is_active=user.is_active,
        permissions=perms,
        created_at=user.created_at,
    )


@router.post("/login", response_model=TokenResponse, summary="Authenticate and obtain JWT")
async def login(
    payload: LoginRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    """Validate user credentials and issue a signed JWT access token."""
    result = await session.execute(select(User).where(User.email == payload.email.lower()))
    user = result.scalar_one_or_none()

    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.hashed_password)
    ):
        logger.warning("login_failed", email=payload.email.lower())
        session.add(
            AuditLog(
                actor_user_id=user.id if user else None,
                actor_type="user",
                event_type="login_failed",
                resource_type="auth",
                resource_id=payload.email.lower(),
                details={"reason": "invalid_credentials_or_inactive"},
                correlation_id=get_correlation_id(),
            )
        )
        await session.commit()
        raise AppError(
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    role_name = user.role.name if user.role else RoleName.VIEWER.value
    token = create_access_token(user.id, role_name, settings)

    session.add(
        AuditLog(
            actor_user_id=user.id,
            actor_type="user",
            event_type="login_succeeded",
            resource_type="auth",
            resource_id=str(user.id),
            details={"role": role_name},
            correlation_id=get_correlation_id(),
        )
    )
    await session.commit()

    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=_to_user_summary(user),
    )


@router.post(
    "/register",
    response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Controlled user registration",
)
async def register_user(
    payload: UserCreateRequest,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_optional_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> UserSummary:
    """Provision a new user.

    Allows bootstrapping the very first Admin account when no users exist;
    all subsequent registrations require an authenticated Admin with 'users:manage'.
    """
    user_count = await session.scalar(select(func.count(User.id)))
    actor_user: User | None = None

    if user_count and user_count > 0:
        actor_user = await get_current_user(credentials, settings, session)
        actor_perms = get_permissions_for_role(
            actor_user.role.name if actor_user.role else "",
            actor_user.role.permissions if actor_user.role else [],
        )
        if Permission.USERS_MANAGE.value not in actor_perms:
            session.add(
                AuditLog(
                    actor_user_id=actor_user.id,
                    actor_type="user",
                    event_type="access_denied",
                    resource_type="endpoint",
                    resource_id="/api/v1/auth/register",
                    details={"required_permission": Permission.USERS_MANAGE.value},
                    correlation_id=get_correlation_id(),
                )
            )
            await session.commit()
            raise AppError(
                code="PERMISSION_DENIED",
                message="Only an Admin can provision additional users.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
    elif payload.role != RoleName.ADMIN:
        raise AppError(
            code="BOOTSTRAP_REQUIRES_ADMIN",
            message="The initial bootstrap user must have the Admin role.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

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
            actor_user_id=actor_user.id if actor_user else new_user.id,
            actor_type="user",
            event_type="user_provisioned",
            resource_type="user",
            resource_id=str(new_user.id),
            details={"role": role.name, "bootstrap": not bool(user_count)},
            correlation_id=get_correlation_id(),
        )
    )
    await session.commit()
    await session.refresh(new_user)

    return _to_user_summary(new_user)


@router.get("/me", response_model=UserSummary, summary="Get current authenticated user")
async def get_me(current_user: Annotated[User, Depends(get_current_user)]) -> UserSummary:
    """Return the authenticated user's profile and permissions."""
    return _to_user_summary(current_user)
