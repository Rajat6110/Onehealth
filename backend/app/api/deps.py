import uuid
from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.db.session import get_db
from app.models import OrganizationMember, User

bearer = HTTPBearer(auto_error=False)


@dataclass
class Context:
    user: User
    organization_id: uuid.UUID
    role: str
    permissions: set[str] = field(default_factory=set)

    def can(self, perm: str) -> bool:
        return perm in self.permissions


def get_context(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> Context:
    if creds is None:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
        org_id = uuid.UUID(payload["org"])
    except Exception:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}) from None
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(401, "User inactive or missing")
    member = db.query(OrganizationMember).filter_by(user_id=user_id, organization_id=org_id).one_or_none()
    if member is None:
        raise HTTPException(403, "Not a member of this organisation")
    return Context(user=user, organization_id=org_id, role=member.role.name, permissions={p.code for p in member.role.permissions})


def require(permission: str):
    def checker(ctx: Context = Depends(get_context)) -> Context:
        if not ctx.can(permission):
            raise HTTPException(403, f"Missing permission: {permission}")
        return ctx

    return checker


@dataclass
class Page:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def pagination(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200)) -> Page:
    return Page(page, page_size)


def paginate(query, page: Page, serialize) -> dict:
    total = query.order_by(None).count()
    items = query.offset(page.offset).limit(page.page_size).all()
    return {"items": [serialize(i) for i in items], "total": total, "page": page.page, "page_size": page.page_size}
