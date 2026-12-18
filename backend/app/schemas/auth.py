from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import ORM


class LoginRequest(BaseModel):
    email: str
    password: str
    organization_slug: str | None = None


class RegisterRequest(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=10, max_length=128)
    organization_name: str | None = Field(default=None, max_length=200)


class MembershipOut(BaseModel):
    organization_id: UUID
    organization_name: str
    organization_slug: str
    role: str


class UserOut(ORM):
    id: UUID
    email: str
    full_name: str
    is_active: bool


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    organization: MembershipOut
    permissions: list[str]


class MeResponse(BaseModel):
    user: UserOut
    organization: MembershipOut
    permissions: list[str]
    memberships: list[MembershipOut]


