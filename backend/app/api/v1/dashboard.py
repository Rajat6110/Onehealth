from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.api.deps import Context, require
from app.db.session import get_db
from app.models import (
    AgentRun,
    Alert,
    AuditLog,
    DataSource,
    IngestionRun,
    Investigation,
    QualityAssessment,
    Report,
    SamplingPlan,
    SignalDetection,
    SurveillanceSite,
)
from app.models import SurveillanceObservation as Obs

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def summary(ctx: Context = Depends(require("observations:read")), pathogen_id: str | None = None, geography_id: str | None = None,
            date_from: datetime | None = None, date_to: datetime | None = None, db: Session = Depends(get_db)):
    org = ctx.organization_id
    obs = db.query(Obs).filter(Obs.organization_id == org, Obs.is_retracted.is_(False))
    if pathogen_id:
        obs = obs.filter(Obs.pathogen_id == pathogen_id)
    if geography_id:
        obs = obs.filter(Obs.geographic_area_id.like(f"{geography_id}%"))
    if date_from:
        obs = obs.filter(Obs.observed_at >= date_from)
    if date_to:
        obs = obs.filter(Obs.observed_at <= date_to)
    latest = obs.with_entities(func.max(Obs.observed_at)).scalar()
    ref = date_to or latest or datetime.now(UTC)
    reporting = obs.filter(Obs.observed_at >= ref - timedelta(days=14), Obs.site_id.isnot(None)).with_entities(func.count(func.distinct(Obs.site_id))).scalar()
    total_sites = db.query(func.count()).select_from(SurveillanceSite).filter(SurveillanceSite.organization_id == org, SurveillanceSite.is_candidate.is_(False)).scalar()
    sig = db.query(SignalDetection).filter(SignalDetection.organization_id == org)
    if pathogen_id:
        sig = sig.filter(SignalDetection.pathogen_id == pathogen_id)
    if geography_id:
        sig = sig.filter(SignalDetection.geographic_area_id.like(f"{geography_id}%"))
    by_type = dict(obs.with_entities(Obs.observation_type, func.count()).group_by(Obs.observation_type).all())
    synthetic_obs = obs.filter(Obs.is_synthetic.is_(True)).count()
    total_obs = sum(by_type.values())
    qa_warn = db.query(func.count()).select_from(QualityAssessment).join(IngestionRun).filter(
        IngestionRun.organization_id == org, QualityAssessment.quality_status != "PASSED", IngestionRun.status != "ROLLED_BACK").scalar()
    return {
        "reference_date": ref, "latest_observation": latest,
        "metrics": {
            "sites_reporting": {"value": reporting, "of": total_sites, "window_days": 14},
            "observations_ingested": {"value": total_obs, "synthetic": synthetic_obs, "by_type": by_type},
            "signals_requiring_review": {"value": sig.filter(SignalDetection.status.in_(["NEW", "REQUIRES_ATTENTION", "UNDER_REVIEW"])).count(),
                                         "requires_attention": sig.filter(SignalDetection.status == "REQUIRES_ATTENTION").count()},
            "active_investigations": {"value": db.query(Investigation).filter(Investigation.organization_id == org, Investigation.status != "CLOSED").count(),
                                      "awaiting_review": db.query(Investigation).filter(Investigation.organization_id == org, Investigation.status == "AWAITING_REVIEW").count()},
            "pending_sampling_recommendations": {"value": db.query(SamplingPlan).filter(SamplingPlan.organization_id == org, SamplingPlan.status == "PENDING_APPROVAL").count()},
            "data_quality_warnings": {"value": qa_warn,
                                      "failed_sources": db.query(DataSource).filter(DataSource.organization_id == org, DataSource.last_error.isnot(None)).count()},
        },
        "unread_alerts": db.query(Alert).filter(Alert.organization_id == org, Alert.status == "NEW").count(),
        "has_synthetic_data": synthetic_obs > 0, "has_real_data": total_obs - synthetic_obs > 0,
    }


@router.get("/activity")
def activity(ctx: Context = Depends(require("observations:read")), limit: int = 40, db: Session = Depends(get_db)):
    org = ctx.organization_id
    items = []
    srcs = dict(db.query(DataSource.id, DataSource.name).filter_by(organization_id=org))
    for r in db.query(IngestionRun).filter(IngestionRun.organization_id == org, IngestionRun.status != "PREVIEW").order_by(IngestionRun.created_at.desc()).limit(limit):
        items.append({"at": r.finished_at or r.created_at, "kind": "ingestion", "status": r.status, "entity_id": str(r.id),
                      "title": f"{srcs.get(r.data_source_id, 'Source')}: {r.records_accepted} accepted, {r.records_rejected} rejected" if r.status != "FAILED"
                      else f"{srcs.get(r.data_source_id, 'Source')}: ingestion failed"})
    for s in db.query(SignalDetection).filter_by(organization_id=org).order_by(SignalDetection.created_at.desc()).limit(limit):
        items.append({"at": s.created_at, "kind": "signal", "status": s.status, "entity_id": s.code,
                      "title": f"Signal {s.code}: {s.observation_type} anomaly (z {s.score:.1f})" + (" — synthetic" if s.is_synthetic else "")})
    for i in db.query(Investigation).filter_by(organization_id=org).order_by(Investigation.created_at.desc()).limit(limit):
        items.append({"at": i.created_at, "kind": "investigation", "status": i.status, "entity_id": i.code, "title": f"{i.code} created: {i.title}"})
    groups = (db.query(AgentRun.run_group, AgentRun.investigation_id, func.max(AgentRun.finished_at), func.count(), func.sum(case((AgentRun.status == "FAILED", 1), else_=0)))
              .join(Investigation, Investigation.id == AgentRun.investigation_id).filter(Investigation.organization_id == org)
              .group_by(AgentRun.run_group, AgentRun.investigation_id).order_by(func.max(AgentRun.finished_at).desc()).limit(limit).all())
    codes = dict(db.query(Investigation.id, Investigation.code).filter_by(organization_id=org))
    for _g, inv_id, at, n, failed in groups:
        items.append({"at": at, "kind": "agents", "status": "FAILED" if failed else "SUCCEEDED", "entity_id": codes.get(inv_id),
                      "title": f"{n} agent run(s) completed for {codes.get(inv_id)}" + (f", {failed} failed" if failed else "")})
    for rep in db.query(Report).filter_by(organization_id=org).order_by(Report.created_at.desc()).limit(limit):
        items.append({"at": rep.approved_at or rep.created_at, "kind": "report", "status": rep.status, "entity_id": rep.code, "title": f"Report {rep.code}: {rep.title}"})
    for a in db.query(AuditLog).filter(AuditLog.organization_id == org, AuditLog.action.like("%review%") | AuditLog.action.like("sampling.approved") | AuditLog.action.like("sampling.rejected")).order_by(AuditLog.created_at.desc()).limit(limit):
        items.append({"at": a.created_at, "kind": "review", "status": a.action.split(".")[-1].upper(), "entity_id": a.entity_id, "title": a.action.replace(".", " ").replace("_", " ")})
    items = [i for i in items if i["at"]]
    items.sort(key=lambda x: x["at"], reverse=True)
    return items[:limit]
