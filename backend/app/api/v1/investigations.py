from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.core.ratelimit import rate_limit
from app.db.session import get_db
from app.investigations import service
from app.models import AgentFinding, AgentRun, EvidenceItem, GeographicArea, Investigation, Pathogen, SamplingPlan, SignalDetection, User
from app.tasks.queue import enqueue

router = APIRouter(prefix="/investigations", tags=["investigations"])


class CreateBody(BaseModel):
    signal_id: str | None = None
    title: str | None = Field(None, max_length=300)
    objective: str | None = Field(None, max_length=4000)
    geographic_area_id: str | None = None
    pathogen_id: str | None = None
    run_agents: bool = False


class ReviewBody(BaseModel):
    action: str
    note: str = Field("", max_length=4000)


def _get(db: Session, ctx: Context, inv_id: str) -> Investigation:
    q = db.query(Investigation).filter(Investigation.organization_id == ctx.organization_id)
    inv = q.filter(Investigation.code == inv_id).one_or_none()
    if inv is None:
        try:
            inv = q.filter(Investigation.id == inv_id).one_or_none()
        except Exception:
            inv = None
    if inv is None:
        raise NotFound("Investigation")
    return inv


def inv_summary(i: Investigation, nm: dict, counts: dict) -> dict:
    return {"id": str(i.id), "code": i.code, "title": i.title, "status": i.status, "verification_status": i.verification_status,
            "pathogen_id": i.pathogen_id, "pathogen_name": nm.get(("p", i.pathogen_id)), "geographic_area_id": i.geographic_area_id,
            "geographic_area_name": nm.get(("a", i.geographic_area_id)), "created_at": i.created_at, "updated_at": i.updated_at,
            "triggering_signal_id": str(i.triggering_signal_id) if i.triggering_signal_id else None,
            "triggering_signal_code": nm.get(("sig", i.triggering_signal_id)), "trigger_type": nm.get(("sigtype", i.triggering_signal_id)),
            "evidence_count": counts.get(("ev", i.id), 0), "agent_count": counts.get(("ag", i.id), 0),
            "reviewer": nm.get(("u", i.reviewer_id)), "is_synthetic": i.is_synthetic, "headline": (i.summary or {}).get("headline")}


def _names(db, org_id):
    nm = {("p", p.id): p.name for p in db.query(Pathogen)}
    nm.update({("a", a.id): a.name for a in db.query(GeographicArea.id, GeographicArea.name)})
    for s in db.query(SignalDetection.id, SignalDetection.code, SignalDetection.observation_type).filter_by(organization_id=org_id):
        nm[("sig", s.id)] = s.code
        nm[("sigtype", s.id)] = s.observation_type
    nm.update({("u", u.id): u.full_name for u in db.query(User.id, User.full_name)})
    return nm


@router.get("")
def list_investigations(ctx: Context = Depends(require("investigations:read")), page: Page = Depends(pagination), status: str | None = None,
                        q: str | None = None, db: Session = Depends(get_db)):
    query = db.query(Investigation).filter(Investigation.organization_id == ctx.organization_id)
    if status:
        query = query.filter(Investigation.status.in_(status.split(",")))
    if q:
        query = query.filter(Investigation.title.ilike(f"%{q}%") | Investigation.code.ilike(f"%{q}%"))
    query = query.order_by(Investigation.created_at.desc())
    nm = _names(db, ctx.organization_id)
    counts = {("ev", k): v for k, v in db.query(EvidenceItem.investigation_id, func.count()).group_by(EvidenceItem.investigation_id)}
    counts.update({("ag", k): v for k, v in db.query(AgentRun.investigation_id, func.count(func.distinct(AgentRun.agent_name))).group_by(AgentRun.investigation_id)})
    return paginate(query, page, lambda i: inv_summary(i, nm, counts))


@router.post("", status_code=201)
def create(body: CreateBody, ctx: Context = Depends(require("investigations:create")), db: Session = Depends(get_db)):
    if body.signal_id:
        inv = service.create_from_signal(db, ctx.organization_id, body.signal_id, ctx.user, body.title, body.objective)
    else:
        if not body.title or not body.objective:
            raise AppError("missing_fields", "title and objective are required without a signal")
        inv = service.create_manual(db, ctx.organization_id, title=body.title, objective=body.objective, area_id=body.geographic_area_id,
                                    pathogen_id=body.pathogen_id, user=ctx.user)
    audit(db, action="investigation.create", user=ctx.user, organization_id=ctx.organization_id, entity_type="investigation", entity_id=inv.id)
    db.commit()
    result = {"id": str(inv.id), "code": inv.code, "status": inv.status}
    if body.run_agents and ctx.can("investigations:run_agents"):
        result["run"] = enqueue(service.job_run_investigation, str(inv.id), str(ctx.user.id))
    return result


@router.post("/{inv_id}/run", dependencies=[Depends(rate_limit("agents", 20))])
def run(inv_id: str, ctx: Context = Depends(require("investigations:run_agents")), db: Session = Depends(get_db)):
    inv = _get(db, ctx, inv_id)
    if inv.status not in service.RUNNABLE:
        raise AppError("not_runnable", f"Investigations in status {inv.status} cannot be run", 409)
    audit(db, action="investigation.run_agents", user=ctx.user, organization_id=ctx.organization_id, entity_type="investigation", entity_id=inv.id)
    db.commit()
    return enqueue(service.job_run_investigation, str(inv.id), str(ctx.user.id), job_timeout=900)


def evidence_dict(e: EvidenceItem) -> dict:
    return {"id": str(e.id), "code": e.code, "evidence_type": e.evidence_type, "claim": e.claim, "source_label": e.source_label,
            "source_url": e.source_url, "observation_ids": [str(x) for x in e.observation_ids or []], "signal_id": str(e.signal_id) if e.signal_id else None,
            "observed_at": e.observed_at, "geographic_area_id": e.geographic_area_id, "quality_status": e.quality_status,
            "classification": e.classification, "dependency_group": e.dependency_group, "is_synthetic": e.is_synthetic,
            "produced_by": e.produced_by, "payload": e.payload, "created_at": e.created_at}


def hypothesis_dict(h) -> dict:
    return {"id": str(h.id), "code": h.code, "title": h.title, "description": h.description, "category": h.category, "status": h.status,
            "supporting_evidence_codes": h.supporting_evidence_codes, "contradicting_evidence_codes": h.contradicting_evidence_codes,
            "missing_evidence": h.missing_evidence, "assessment": h.assessment, "support_score": h.support_score,
            "verification_status": h.verification_status, "proposed_by": h.proposed_by}


def run_dict(r: AgentRun, with_detail: bool = False) -> dict:
    d = {"id": str(r.id), "investigation_id": str(r.investigation_id), "run_group": str(r.run_group), "agent_name": r.agent_name, "status": r.status,
         "started_at": r.started_at, "finished_at": r.finished_at,
         "duration_ms": int((r.finished_at - r.started_at).total_seconds() * 1000) if r.finished_at else None,
         "provider": r.provider, "model": r.model, "validation_status": r.validation_status, "tool_call_count": len(r.tool_calls or []),
         "llm_calls": r.llm_calls, "tokens": r.tokens, "cost_usd": r.cost_usd, "error_count": len(r.errors or []), "reasoning_summary": r.reasoning_summary}
    if with_detail:
        d.update({"input_summary": r.input_summary, "input_evidence_codes": r.input_evidence_codes, "tool_calls": r.tool_calls, "output": r.output, "errors": r.errors})
    return d


@router.get("/{inv_id}")
def detail(inv_id: str, ctx: Context = Depends(require("investigations:read")), db: Session = Depends(get_db)):
    inv = _get(db, ctx, inv_id)
    nm = _names(db, ctx.organization_id)
    data = inv_summary(inv, nm, {})
    sig = db.get(SignalDetection, inv.triggering_signal_id) if inv.triggering_signal_id else None
    data.update({"objective": inv.objective, "time_start": inv.time_start, "time_end": inv.time_end, "summary": inv.summary,
                 "model_versions": inv.model_versions, "history": inv.history, "final_decision": inv.final_decision,
                 "requires_human_review": inv.requires_human_review,
                 "geographic_context": (inv.state_snapshot or {}).get("geographic_context"),
                 "triggering_signal": {"id": str(sig.id), "code": sig.code, "observation_type": sig.observation_type, "score": sig.score,
                                       "window_start": sig.window_start, "window_end": sig.window_end} if sig else None,
                 "evidence": [evidence_dict(e) for e in inv.evidence], "hypotheses": [hypothesis_dict(h) for h in inv.hypotheses]})
    latest = db.query(AgentRun.run_group, func.max(AgentRun.started_at)).filter_by(investigation_id=inv.id).group_by(AgentRun.run_group).order_by(func.max(AgentRun.started_at).desc()).first()
    runs = db.query(AgentRun).filter_by(investigation_id=inv.id, run_group=latest[0]).order_by(AgentRun.started_at).all() if latest else []
    data["agent_runs"] = [run_dict(r) for r in runs]
    data["findings"] = [{"agent": f.agent_name, "finding_type": f.finding_type, "statement": f.statement, "evidence_codes": f.evidence_codes,
                         "verification_status": f.verification_status, "llm_summary": f.llm_summary, "metrics": f.metrics}
                        for f in db.query(AgentFinding).filter(AgentFinding.agent_run_id.in_([r.id for r in runs])).order_by(AgentFinding.created_at)]
    data["sampling_plans"] = [{"id": str(p.id), "code": p.code, "status": p.status, "total_information_gain": p.total_information_gain, "total_cost": p.total_cost}
                              for p in db.query(SamplingPlan).filter_by(investigation_id=inv.id).order_by(SamplingPlan.created_at.desc())]
    return data


@router.get("/{inv_id}/evidence")
def evidence(inv_id: str, ctx: Context = Depends(require("investigations:read")), db: Session = Depends(get_db)):
    return [evidence_dict(e) for e in _get(db, ctx, inv_id).evidence]


@router.get("/{inv_id}/hypotheses")
def hypotheses(inv_id: str, ctx: Context = Depends(require("investigations:read")), db: Session = Depends(get_db)):
    return [hypothesis_dict(h) for h in _get(db, ctx, inv_id).hypotheses]


@router.post("/{inv_id}/review")
def review(inv_id: str, body: ReviewBody, ctx: Context = Depends(require("investigations:review")), db: Session = Depends(get_db)):
    inv = _get(db, ctx, inv_id)
    service.review(db, inv, body.action, body.note, ctx.user)
    audit(db, action=f"investigation.review.{body.action}", user=ctx.user, organization_id=ctx.organization_id, entity_type="investigation",
          entity_id=inv.id, details={"note": body.note})
    db.commit()
    return {"id": str(inv.id), "code": inv.code, "status": inv.status, "final_decision": inv.final_decision}


_ = Query
