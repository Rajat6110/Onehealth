from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import Context, get_context
from app.core.audit import audit
from app.core.ratelimit import rate_limit
from app.core.security import create_access_token
from app.db.session import get_db
from app.schemas.auth import LoginRequest, MeResponse, RegisterRequest, TokenResponse, UserOut
from app.services import identity

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(user, member) -> dict:
    token = create_access_token(str(user.id), str(member.organization_id))
    return {"access_token": token, "user": UserOut.model_validate(user), "organization": identity.membership_out(member),
            "permissions": sorted(p.code for p in member.role.permissions)}


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(rate_limit("login", 20))])
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user, member = identity.authenticate(db, body.email, body.password, body.organization_slug)
    audit(db, action="auth.login", user=user, organization_id=member.organization_id, ip=request.client.host if request.client else None)
    db.commit()
    return _token_response(user, member)


@router.post("/register", response_model=TokenResponse, status_code=201, dependencies=[Depends(rate_limit("register", 10))])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    user, member = identity.register(db, body.email, body.full_name, body.password, body.organization_name)
    from app.services.seed import ensure_sources

    ensure_sources(db, member.organization)
    audit(db, action="auth.register", user=user, organization_id=member.organization_id)
    db.commit()
    return _token_response(user, member)


@router.get("/me", response_model=MeResponse)
def me(ctx: Context = Depends(get_context)):
    current = next(m for m in ctx.user.memberships if m.organization_id == ctx.organization_id)
    return {"user": UserOut.model_validate(ctx.user), "organization": identity.membership_out(current),
            "permissions": sorted(ctx.permissions), "memberships": [identity.membership_out(m) for m in ctx.user.memberships]}


@router.post("/switch/{organization_slug}", response_model=TokenResponse)
def switch(organization_slug: str, ctx: Context = Depends(get_context)):
    member = next((m for m in ctx.user.memberships if m.organization.slug == organization_slug), None)
    if member is None:
        from app.core.errors import AppError

        raise AppError("no_membership", "Not a member of that organisation", 403)
    return _token_response(ctx.user, member)
