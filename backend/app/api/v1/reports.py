from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.base import utcnow
from app.db.session import get_db
from app.models import Report, User
from app.reports.builder import create_report, to_csv, to_pdf

router = APIRouter(prefix="/reports", tags=["reports"])


class ReportBody(BaseModel):
    report_type: str
    entity_id: str | None = None
    params: dict = Field(default_factory=dict)


def rdict(r: Report, users: dict, detail=False) -> dict:
    d = {"id": str(r.id), "code": r.code, "report_type": r.report_type, "title": r.title, "entity_id": r.entity_id, "status": r.status,
         "contains_ai_text": r.contains_ai_text, "is_synthetic": (r.content or {}).get("is_synthetic"), "created_at": r.created_at,
         "created_by": users.get(r.created_by), "approved_by": users.get(r.approved_by), "approved_at": r.approved_at}
    if detail:
        d["content"] = r.content
    return d


def _users(db):
    return {u.id: u.full_name for u in db.query(User.id, User.full_name)}


def _get(db, ctx, code) -> Report:
    r = db.query(Report).filter(Report.organization_id == ctx.organization_id, Report.code == code).one_or_none()
    if r is None:
        raise NotFound("Report")
    return r


@router.get("")
def list_reports(ctx: Context = Depends(require("reports:read")), page: Page = Depends(pagination), report_type: str | None = None, db: Session = Depends(get_db)):
    q = db.query(Report).filter(Report.organization_id == ctx.organization_id)
    if report_type:
        q = q.filter(Report.report_type == report_type)
    users = _users(db)
    return paginate(q.order_by(Report.created_at.desc()), page, lambda r: rdict(r, users))


@router.post("", status_code=201)
def generate(body: ReportBody, ctx: Context = Depends(require("reports:create")), db: Session = Depends(get_db)):
    r = create_report(db, ctx.organization_id, body.report_type, body.entity_id, body.params, ctx.user.id)
    audit(db, action="report.create", user=ctx.user, organization_id=ctx.organization_id, entity_type="report", entity_id=r.code)
    db.commit()
    return rdict(r, _users(db), detail=True)


@router.get("/{code}")
def get_report(code: str, ctx: Context = Depends(require("reports:read")), db: Session = Depends(get_db)):
    return rdict(_get(db, ctx, code), _users(db), detail=True)


@router.post("/{code}/approve")
def approve(code: str, ctx: Context = Depends(require("reports:approve")), db: Session = Depends(get_db)):
    r = _get(db, ctx, code)
    if r.status == "APPROVED":
        raise AppError("already_approved", "Report already approved", 409)
    r.status, r.approved_by, r.approved_at = "APPROVED", ctx.user.id, utcnow()
    audit(db, action="report.approve", user=ctx.user, organization_id=ctx.organization_id, entity_type="report", entity_id=r.code)
    db.commit()
    return rdict(r, _users(db), detail=True)


@router.get("/{code}/export")
def export(code: str, format: str = "json", ctx: Context = Depends(require("reports:read")), db: Session = Depends(get_db)):
    r = _get(db, ctx, code)
    name = f"{r.code}-{'approved' if r.status == 'APPROVED' else 'draft'}"
    if format == "pdf":
        return Response(to_pdf(r), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
    if format == "csv":
        return Response(to_csv(r), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    import json

    body = json.dumps({"code": r.code, "status": r.status, "contains_ai_text": r.contains_ai_text, **r.content}, default=str, indent=2)
    return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
