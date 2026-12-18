from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.base import utcnow
from app.db.session import get_db
from app.models import Alert, GeographicArea, SamplingApproval, SamplingPlan, SurveillanceSite, User
from app.sampling.engine import OptimizationRequest, optimize_and_store

router = APIRouter(prefix="/sampling", tags=["sampling"])


class OptimizeBody(BaseModel):
    region_area_ids: list[str] = Field(min_length=1, max_length=200)
    budget: float = Field(6.0, gt=0, le=1000)
    max_sites: int = Field(3, ge=1, le=50)
    method: str = Field("greedy", pattern="^(greedy|ortools)$")
    pathogen_id: str | None = None
    investigation_id: str | None = None
    excluded_site_ids: list[str] = []
    required_area_ids: list[str] = []
    max_per_area: int = Field(2, ge=1, le=10)


class DecisionBody(BaseModel):
    decision: str = Field(pattern="^(APPROVED|REJECTED)$")
    note: str = Field("", max_length=2000)


def plan_dict(p: SamplingPlan, db: Session, detail: bool = False) -> dict:
    d = {"id": str(p.id), "code": p.code, "status": p.status, "method": p.method, "budget": p.budget, "max_sites": p.max_sites,
         "region_id": p.region_id, "pathogen_id": p.pathogen_id, "investigation_id": str(p.investigation_id) if p.investigation_id else None,
         "total_cost": p.total_cost, "total_information_gain": p.total_information_gain, "coverage_before": p.coverage_before,
         "coverage_after": p.coverage_after, "created_at": p.created_at, "is_synthetic": p.is_synthetic,
         "selected_count": sum(1 for c in p.candidates if c.selected)}
    if detail:
        sites = {s.id: s for s in db.query(SurveillanceSite).filter(SurveillanceSite.id.in_([c.site_id for c in p.candidates]))}
        areas = {a.id: a.name for a in db.query(GeographicArea.id, GeographicArea.name)}
        d["constraints"] = p.constraints
        d["diagnostics"] = p.diagnostics
        d["candidates"] = [{"site_id": str(c.site_id), "site_name": sites[c.site_id].name, "site_code": sites[c.site_id].code,
                            "site_type": sites[c.site_id].site_type, "area": sites[c.site_id].geographic_area_id,
                            "area_name": areas.get(sites[c.site_id].geographic_area_id), "latitude": sites[c.site_id].latitude,
                            "longitude": sites[c.site_id].longitude, "rank": c.rank, "selected": c.selected,
                            "expected_information_gain": c.expected_information_gain, "marginal_information_gain": c.marginal_information_gain,
                            "current_uncertainty": c.current_uncertainty, "cost": c.cost, "coverage_gain": c.coverage_gain,
                            "existing_coverage": c.existing_coverage, "reason": c.reason, "limitations": c.limitations,
                            "approval_status": p.status} for c in p.candidates]
        users = {u.id: u.full_name for u in db.query(User.id, User.full_name)}
        d["approvals"] = [{"decision": a.decision, "note": a.note, "reviewer": users.get(a.reviewer_id), "at": a.created_at}
                          for a in db.query(SamplingApproval).filter_by(plan_id=p.id).order_by(SamplingApproval.created_at)]
    return d


@router.post("/optimize")
def optimize(body: OptimizeBody, ctx: Context = Depends(require("sampling:optimize")), db: Session = Depends(get_db)):
    known = {a for (a,) in db.query(GeographicArea.id).filter(GeographicArea.id.in_(body.region_area_ids))}
    if unknown := set(body.region_area_ids) - known:
        raise AppError("unknown_area", f"Unknown area(s): {', '.join(sorted(unknown))}")
    payload = body.model_dump()
    if body.investigation_id:  # accept an investigation code (INV-…) or its id, scoped to this organisation
        import uuid as _uuid

        from app.models import Investigation

        q = db.query(Investigation).filter(Investigation.organization_id == ctx.organization_id)
        try:
            inv = q.filter(Investigation.id == _uuid.UUID(body.investigation_id)).one_or_none()
        except ValueError:
            inv = q.filter(Investigation.code == body.investigation_id).one_or_none()
        if inv is None:
            raise NotFound("Investigation")
        payload["investigation_id"] = str(inv.id)
    plan = optimize_and_store(db, ctx.organization_id, OptimizationRequest(**payload), created_by=ctx.user.id)
    audit(db, action="sampling.optimize", user=ctx.user, organization_id=ctx.organization_id, entity_type="sampling_plan", entity_id=plan.id, details=body.model_dump())
    db.commit()
    return plan_dict(plan, db, detail=True)


@router.get("/recommendations")
def recommendations(ctx: Context = Depends(require("sampling:read")), page: Page = Depends(pagination), status: str | None = None, db: Session = Depends(get_db)):
    q = db.query(SamplingPlan).filter(SamplingPlan.organization_id == ctx.organization_id)
    if status:
        q = q.filter(SamplingPlan.status == status)
    return paginate(q.order_by(SamplingPlan.created_at.desc()), page, lambda p: plan_dict(p, db))


@router.get("/coverage")
def coverage(ctx: Context = Depends(require("sampling:read")), db: Session = Depends(get_db)):
    from sqlalchemy import func

    from app.models import SurveillanceObservation as Obs

    last = dict(db.query(Obs.site_id, func.max(Obs.observed_at)).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False)).group_by(Obs.site_id))
    counts = dict(db.query(Obs.site_id, func.count()).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False)).group_by(Obs.site_id))
    sites = db.query(SurveillanceSite).filter_by(organization_id=ctx.organization_id).all()
    latest = max(last.values()) if last else None
    out = []
    for s in sites:
        lo = last.get(s.id)
        out.append({"id": str(s.id), "code": s.code, "name": s.name, "site_type": s.site_type, "area": s.geographic_area_id, "latitude": s.latitude,
                    "longitude": s.longitude, "is_candidate": s.is_candidate, "sampling_cost": s.sampling_cost, "is_synthetic": s.is_synthetic,
                    "coordinate_precision": s.coordinate_precision, "last_observed_at": lo, "observations": counts.get(s.id, 0),
                    "days_since_last": (latest - lo).days if latest and lo else None})
    return {"sites": out, "reference_date": latest}


@router.get("/{plan_id}")
def get_plan(plan_id: str, ctx: Context = Depends(require("sampling:read")), db: Session = Depends(get_db)):
    p = db.query(SamplingPlan).filter(SamplingPlan.organization_id == ctx.organization_id, (SamplingPlan.code == plan_id)).one_or_none()
    if p is None:
        try:
            p = db.query(SamplingPlan).filter(SamplingPlan.organization_id == ctx.organization_id, SamplingPlan.id == plan_id).one_or_none()
        except Exception:
            p = None
    if p is None:
        raise NotFound("Sampling plan")
    return plan_dict(p, db, detail=True)


@router.post("/{plan_id}/decision")
def decide(plan_id: str, body: DecisionBody, ctx: Context = Depends(require("sampling:approve")), db: Session = Depends(get_db)):
    q = db.query(SamplingPlan).filter(SamplingPlan.organization_id == ctx.organization_id)
    p = q.filter(SamplingPlan.code == plan_id).one_or_none()
    if p is None:
        import uuid as _uuid

        try:
            p = q.filter(SamplingPlan.id == _uuid.UUID(plan_id)).one_or_none()
        except ValueError:
            p = None
    if p is None:
        raise NotFound("Sampling plan")
    if p.status != "PENDING_APPROVAL":
        raise AppError("already_decided", f"Plan is {p.status}", 409)
    if body.decision == "REJECTED" and not body.note.strip():
        raise AppError("note_required", "A note is required to reject a plan")
    p.status = body.decision
    db.add(SamplingApproval(plan_id=p.id, reviewer_id=ctx.user.id, decision=body.decision, note=body.note))
    db.add(Alert(organization_id=ctx.organization_id, alert_type="sampling_recommendation", severity="info",
                 title=f"Sampling plan {p.code} {body.decision.lower()}", body=body.note, entity_type="sampling_plan", entity_id=str(p.id)))
    audit(db, action=f"sampling.{body.decision.lower()}", user=ctx.user, organization_id=ctx.organization_id, entity_type="sampling_plan", entity_id=p.id,
          details={"note": body.note, "at": utcnow().isoformat()})
    db.commit()
    return plan_dict(p, db, detail=True)
