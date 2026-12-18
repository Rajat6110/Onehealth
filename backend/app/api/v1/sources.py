from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, get_context, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.session import get_db
from app.ingestion.connectors.cdc_nwss import NWSS_METRIC_COLUMNS
from app.ingestion.connectors.file_import import COMMON_FIELDS, KIND_FIELDS
from app.models import DataSource, IngestionRun, QualityAssessment, SourceConfiguration, SurveillanceObservation
from app.services import serializers as ser
from app.services.sources import active_config, job_sync_source
from app.tasks.queue import enqueue

router = APIRouter(prefix="/sources", tags=["sources"])


def _get(db: Session, ctx: Context, source_id: str) -> DataSource:
    s = db.query(DataSource).filter_by(id=source_id, organization_id=ctx.organization_id).one_or_none()
    if s is None:
        raise NotFound("Data source")
    return s


@router.get("")
def list_sources(ctx: Context = Depends(require("sources:read")), db: Session = Depends(get_db)):
    counts = dict(db.query(SurveillanceObservation.source_id, func.count()).filter(
        SurveillanceObservation.organization_id == ctx.organization_id, SurveillanceObservation.is_retracted.is_(False))
        .group_by(SurveillanceObservation.source_id).all())
    sources = db.query(DataSource).filter_by(organization_id=ctx.organization_id).order_by(DataSource.name).all()
    return [ser.source_dict(s, counts.get(s.id, 0)) for s in sources]


@router.get("/{source_id}")
def get_source(source_id: str, ctx: Context = Depends(require("sources:read")), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    count = db.query(func.count()).select_from(SurveillanceObservation).filter(SurveillanceObservation.source_id == s.id,
                                                                               SurveillanceObservation.is_retracted.is_(False)).scalar()
    data = ser.source_dict(s, count)
    data["config"] = active_config(db, s)
    data["schema"] = _schema_for(s)
    return data


def _schema_for(s: DataSource) -> dict:
    if s.connector_type in ("cdc_nwss", "cdc_nwss_file"):
        return {"source_columns": NWSS_METRIC_COLUMNS, "canonical_value": "percentile (percentile_of_site_history)"}
    kind = {"wahis_file": "animal", "glass_file": "amr", "ncbi_file": "genomic", "idsp_register": "report"}.get(s.connector_type)
    if kind:
        return {"canonical_fields": COMMON_FIELDS + KIND_FIELDS[kind], "kind": kind}
    return {"canonical_fields": COMMON_FIELDS, "kinds": {k: v for k, v in KIND_FIELDS.items()}}


class ConfigUpdate(BaseModel):
    config: dict


@router.put("/{source_id}/config")
def update_config(source_id: str, body: ConfigUpdate, ctx: Context = Depends(require("sources:manage")), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    allowed = {"dataset_id", "page_size", "max_pages", "min_sync_interval_hours", "jurisdictions"}
    unknown = set(body.config) - allowed
    if s.connector_type == "cdc_nwss" and unknown:
        raise AppError("invalid_config", f"Unknown config keys: {', '.join(sorted(unknown))}")
    if s.connector_type == "cdc_nwss" and int(body.config.get("page_size", 50000)) > 50000:
        raise AppError("invalid_config", "page_size must be at most 50000")
    prev = db.query(SourceConfiguration).filter_by(data_source_id=s.id, is_active=True).all()
    version = max([p.version for p in prev], default=0) + 1
    for p in prev:
        p.is_active = False
    db.add(SourceConfiguration(data_source_id=s.id, config=body.config, version=version, created_by=ctx.user.id))
    if s.status == "UNCONFIGURED" and s.connector_type == "cdc_nwss":
        s.status = "CONFIGURED"
    audit(db, action="source.configure", user=ctx.user, organization_id=ctx.organization_id, entity_type="data_source", entity_id=s.id, details=body.config)
    db.commit()
    return {"version": version, "config": body.config}


@router.post("/{source_id}/sync")
def sync(source_id: str, force: bool = Query(False), ctx: Context = Depends(require("sources:manage")), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    if s.connector_type != "cdc_nwss":
        raise AppError("not_syncable", "Only API connectors can be synced; use file import for this source", 409)
    if s.status == "DISABLED":
        raise AppError("source_disabled", "This source is disabled", 409)
    audit(db, action="source.sync", user=ctx.user, organization_id=ctx.organization_id, entity_type="data_source", entity_id=s.id, details={"force": force})
    db.commit()
    return enqueue(job_sync_source, str(s.id), force, str(ctx.user.id))


@router.post("/{source_id}/disable")
def disable(source_id: str, ctx: Context = Depends(require("sources:manage")), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    s.status = "DISABLED"
    audit(db, action="source.disable", user=ctx.user, organization_id=ctx.organization_id, entity_type="data_source", entity_id=s.id)
    db.commit()
    return ser.source_dict(s)


@router.post("/{source_id}/enable")
def enable(source_id: str, ctx: Context = Depends(require("sources:manage")), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    if s.key == "cdc_nwss_wval":
        raise AppError("unverified_schema", "This dataset's columns have not been verified; it stays disabled until a connector mapping is added", 409)
    has_cfg = bool(active_config(db, s)) or s.connector_type in ("upload", "synthetic")
    has_runs = db.query(IngestionRun).filter_by(data_source_id=s.id, status="SUCCEEDED").first() is not None
    s.status = "CONFIGURED" if (has_cfg or has_runs) else "UNCONFIGURED"
    audit(db, action="source.enable", user=ctx.user, organization_id=ctx.organization_id, entity_type="data_source", entity_id=s.id)
    db.commit()
    return ser.source_dict(s)


@router.get("/{source_id}/runs")
def source_runs(source_id: str, ctx: Context = Depends(require("sources:read")), page: Page = Depends(pagination), db: Session = Depends(get_db)):
    s = _get(db, ctx, source_id)
    q = db.query(IngestionRun).filter_by(data_source_id=s.id).order_by(IngestionRun.created_at.desc())
    qa = {q.ingestion_run_id: q for q in db.query(QualityAssessment).join(IngestionRun).filter(IngestionRun.data_source_id == s.id).all()}
    return paginate(q, page, lambda r: ser.run_dict(r, s.name, qa.get(r.id)))


_ = get_context
