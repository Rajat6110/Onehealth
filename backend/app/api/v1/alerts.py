from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.base import utcnow
from app.db.session import get_db
from app.models import Alert, OrganizationMember, User

router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertAction(BaseModel):
    action: str = Field(pattern="^(read|dismiss|assign|note|unread)$")
    assignee_user_id: str | None = None
    note: str | None = Field(None, max_length=2000)


def adict(a: Alert, users: dict) -> dict:
    return {"id": str(a.id), "alert_type": a.alert_type, "severity": a.severity, "title": a.title, "body": a.body, "entity_type": a.entity_type,
            "entity_id": a.entity_id, "status": a.status, "assigned_to": users.get(a.assigned_to), "assigned_to_id": str(a.assigned_to) if a.assigned_to else None,
            "notes": a.notes, "created_at": a.created_at}


@router.get("")
def list_alerts(ctx: Context = Depends(require("alerts:read")), page: Page = Depends(pagination), status: str | None = None,
                alert_type: str | None = None, db: Session = Depends(get_db)):
    q = db.query(Alert).filter(Alert.organization_id == ctx.organization_id)
    if status:
        q = q.filter(Alert.status.in_(status.split(",")))
    if alert_type:
        q = q.filter(Alert.alert_type.in_(alert_type.split(",")))
    users = {u.id: u.full_name for u in db.query(User.id, User.full_name)}
    data = paginate(q.order_by(Alert.created_at.desc()), page, lambda a: adict(a, users))
    from sqlalchemy import func

    data["counts"] = dict(db.query(Alert.alert_type, func.count()).filter(Alert.organization_id == ctx.organization_id, Alert.status == "NEW").group_by(Alert.alert_type))
    return data


@router.post("/read-all")
def read_all(ctx: Context = Depends(require("alerts:read")), db: Session = Depends(get_db)):
    n = db.query(Alert).filter(Alert.organization_id == ctx.organization_id, Alert.status == "NEW").update({"status": "READ"})
    db.commit()
    return {"updated": n}


@router.post("/{alert_id}")
def act(alert_id: str, body: AlertAction, ctx: Context = Depends(require("alerts:read")), db: Session = Depends(get_db)):
    a = db.query(Alert).filter(Alert.organization_id == ctx.organization_id, Alert.id == alert_id).one_or_none()
    if a is None:
        raise NotFound("Alert")
    if body.action in ("dismiss", "assign", "note") and not ctx.can("alerts:manage"):
        raise AppError("forbidden", "Missing permission: alerts:manage", 403)
    if body.action == "read":
        a.status = "READ"
    elif body.action == "unread":
        a.status = "NEW"
    elif body.action == "dismiss":
        a.status = "DISMISSED"
    elif body.action == "assign":
        m = db.query(OrganizationMember).filter_by(organization_id=ctx.organization_id, user_id=body.assignee_user_id).one_or_none()
        if m is None:
            raise AppError("invalid_assignee", "Assignee is not a member of this organisation")
        a.assigned_to = m.user_id
    elif body.action == "note":
        if not body.note:
            raise AppError("note_required", "Note text is required")
        a.notes = (a.notes or []) + [{"by": ctx.user.full_name, "at": utcnow().isoformat(), "text": body.note}]
    audit(db, action=f"alert.{body.action}", user=ctx.user, organization_id=ctx.organization_id, entity_type="alert", entity_id=a.id)
    db.commit()
    users = {u.id: u.full_name for u in db.query(User.id, User.full_name)}
    return adict(a, users)


