"""Users, organisations, roles and audit log."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, get_context, paginate, pagination, require
from app.core.audit import audit
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.core.rbac import ROLE_PERMISSIONS
from app.core.security import hash_password
from app.db.session import get_db
from app.models import AuditLog, Organization, OrganizationMember, Role, User

router = APIRouter(tags=["admin"])


class MemberCreate(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(min_length=2)
    role: str
    password: str = Field(min_length=10)


class MemberUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class OrgUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    data_retention_days: int | None = Field(default=None, ge=30, le=36500)


def _member(m: OrganizationMember) -> dict:
    return {"id": str(m.id), "user_id": str(m.user_id), "email": m.user.email, "full_name": m.user.full_name,
            "role": m.role.name, "is_active": m.user.is_active, "joined_at": m.created_at}


@router.get("/organizations")
def my_organizations(ctx: Context = Depends(get_context)):
    return [{"id": str(m.organization_id), "name": m.organization.name, "slug": m.organization.slug, "role": m.role.name}
            for m in ctx.user.memberships]


@router.get("/organizations/current")
def current_org(ctx: Context = Depends(get_context), db: Session = Depends(get_db)):
    org = db.get(Organization, ctx.organization_id)
    return {"id": str(org.id), "name": org.name, "slug": org.slug, "data_retention_days": org.data_retention_days}


@router.patch("/organizations/current")
def update_org(body: OrgUpdate, ctx: Context = Depends(require("admin:settings")), db: Session = Depends(get_db)):
    org = db.get(Organization, ctx.organization_id)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(org, k, v)
    audit(db, action="organization.update", user=ctx.user, organization_id=org.id, entity_type="organization", entity_id=org.id, details=changes)
    db.commit()
    return {"id": str(org.id), "name": org.name, "slug": org.slug, "data_retention_days": org.data_retention_days}


@router.get("/users")
def list_members(ctx: Context = Depends(require("admin:users")), db: Session = Depends(get_db)):
    ms = db.query(OrganizationMember).filter_by(organization_id=ctx.organization_id).all()
    return [_member(m) for m in ms]


@router.post("/users", status_code=201)
def add_member(body: MemberCreate, ctx: Context = Depends(require("admin:users")), db: Session = Depends(get_db)):
    role = db.query(Role).filter_by(name=body.role).one_or_none()
    if role is None:
        raise AppError("invalid_role", f"Unknown role {body.role}")
    email = body.email.lower()
    user = db.query(User).filter_by(email=email).one_or_none()
    if user is None:
        user = User(email=email, full_name=body.full_name, password_hash=hash_password(body.password))
        db.add(user)
        db.flush()
    if db.query(OrganizationMember).filter_by(user_id=user.id, organization_id=ctx.organization_id).first():
        raise AppError("already_member", "User is already a member", 409)
    m = OrganizationMember(user_id=user.id, organization_id=ctx.organization_id, role_id=role.id)
    db.add(m)
    audit(db, action="member.add", user=ctx.user, organization_id=ctx.organization_id, entity_type="user", entity_id=user.id, details={"role": role.name})
    db.commit()
    db.refresh(m)
    return _member(m)


@router.patch("/users/{member_id}")
def update_member(member_id: str, body: MemberUpdate, ctx: Context = Depends(require("admin:users")), db: Session = Depends(get_db)):
    m = db.query(OrganizationMember).filter_by(id=member_id, organization_id=ctx.organization_id).one_or_none()
    if m is None:
        raise NotFound("Member")
    if m.user_id == ctx.user.id and body.role and body.role != "ADMIN":
        raise AppError("self_demotion", "Administrators cannot remove their own admin role")
    if body.role:
        role = db.query(Role).filter_by(name=body.role).one_or_none()
        if role is None:
            raise AppError("invalid_role", f"Unknown role {body.role}")
        m.role_id = role.id
    if body.is_active is not None:
        m.user.is_active = body.is_active
    audit(db, action="member.update", user=ctx.user, organization_id=ctx.organization_id, entity_type="user", entity_id=m.user_id, details=body.model_dump(exclude_none=True))
    db.commit()
    db.refresh(m)
    return _member(m)


@router.get("/admin/roles")
def roles(ctx: Context = Depends(get_context)):
    return [{"name": r, "permissions": p} for r, p in ROLE_PERMISSIONS.items()]


@router.get("/admin/audit")
def audit_log(ctx: Context = Depends(require("audit:read")), page: Page = Depends(pagination),
              action: str | None = Query(None), db: Session = Depends(get_db)):
    q = db.query(AuditLog).filter(AuditLog.organization_id == ctx.organization_id)
    if action:
        q = q.filter(AuditLog.action.ilike(f"{action}%"))
    q = q.order_by(AuditLog.created_at.desc())
    return paginate(q, page, lambda a: {"id": a.id, "created_at": a.created_at, "action": a.action, "user_id": str(a.user_id) if a.user_id else None,
                                       "entity_type": a.entity_type, "entity_id": a.entity_id, "details": a.details})


@router.get("/admin/config")
def runtime_config(ctx: Context = Depends(require("admin:settings"))):
    """Non-secret runtime configuration. Keys are reported as configured or not, never returned."""
    s = get_settings()
    return {"llm_provider": s.llm_provider, "llm_fallback_provider": s.llm_fallback_provider, "llm_model": s.llm_model,
            "gemini_key_configured": bool(s.gemini_api_key), "openrouter_key_configured": bool(s.openrouter_api_key),
            "socrata_token_configured": bool(s.socrata_app_token), "worker_enabled": s.worker_enabled,
            "min_group_size": s.min_group_size, "max_upload_mb": s.max_upload_mb}
