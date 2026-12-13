import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.security.rbac import RoleName


class LoginRequest(BaseModel):
    """User login credentials."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserCreateRequest(BaseModel):
    """Controlled user creation payload (never accepts user_id)."""

    email: EmailStr
    full_name: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: RoleName = RoleName.VIEWER


class UserSummary(BaseModel):
    """Public user representation (never exposes hashed_password)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
    permissions: list[str]
    created_at: datetime


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserSummary
