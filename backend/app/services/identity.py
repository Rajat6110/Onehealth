import re
import uuid

from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict
from app.core.rbac import PERMISSIONS, ROLE_DESCRIPTIONS, ROLE_PERMISSIONS
from app.core.security import hash_password, verify_password
from app.models import Organization, OrganizationMember, Permission, Role, User


def ensure_roles(db: Session) -> None:
    """Idempotently create permission and role rows from the RBAC table."""
    perms = {p.code: p for p in db.query(Permission).all()}
    for code, desc in PERMISSIONS.items():
        if code not in perms:
            perms[code] = Permission(code=code, description=desc)
            db.add(perms[code])
    db.flush()
    for name, codes in ROLE_PERMISSIONS.items():
        role = db.query(Role).filter_by(name=name).one_or_none()
        if role is None:
            role = Role(name=name, description=ROLE_DESCRIPTIONS[name])
            db.add(role)
        role.permissions = [perms[c] for c in codes]
    db.flush()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:70] or "org"


def membership_out(m: OrganizationMember) -> dict:
    return {"organization_id": m.organization_id, "organization_name": m.organization.name,
            "organization_slug": m.organization.slug, "role": m.role.name}


def authenticate(db: Session, email: str, password: str, org_slug: str | None) -> tuple[User, OrganizationMember]:
    user = db.query(User).filter(User.email == email.lower().strip()).one_or_none()
    if not user or not verify_password(password, user.password_hash) or not user.is_active:
        raise AppError("invalid_credentials", "Incorrect email or password", 401)
    members = user.memberships
    if not members:
        raise AppError("no_membership", "This account is not a member of any organisation", 403)
    if org_slug:
        chosen = next((m for m in members if m.organization.slug == org_slug), None)
        if not chosen:
            raise AppError("no_membership", "Not a member of that organisation", 403)
        return user, chosen
    return user, members[0]


def register(db: Session, email: str, full_name: str, password: str, org_name: str | None) -> tuple[User, OrganizationMember]:
    email = email.lower().strip()
    if db.query(User).filter_by(email=email).first():
        raise Conflict("An account with this email already exists")
    user = User(email=email, full_name=full_name, password_hash=hash_password(password))
    db.add(user)
    db.flush()
    # A self-registered user creates their own workspace and administers it; joining an existing
    # organisation requires an administrator to add them.
    name = org_name or f"{full_name}'s workspace"
    slug = slugify(name)
    if db.query(Organization).filter_by(slug=slug).first():
        slug = f"{slug}-{uuid.uuid4().hex[:6]}"
    org = Organization(name=name, slug=slug)
    db.add(org)
    db.flush()
    admin = db.query(Role).filter_by(name="ADMIN").one()
    m = OrganizationMember(organization_id=org.id, user_id=user.id, role_id=admin.id)
    db.add(m)
    db.flush()
    db.refresh(m)
    return user, m
