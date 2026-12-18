"""Source synchronisation and synthetic data loading."""
from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.base import utcnow
from app.ingestion.connectors.cdc_nwss import CDCNWSSConnector
from app.ingestion.connectors.synthetic import ScenarioConfig, generate
from app.ingestion.pipelines.ingest import ingest_records
from app.models import DataSource, IngestionRun, SourceConfiguration, SurveillanceObservation, SurveillanceSite


def active_config(db: Session, source: DataSource) -> dict:
    cfg = (db.query(SourceConfiguration).filter_by(data_source_id=source.id, is_active=True)
           .order_by(SourceConfiguration.version.desc()).first())
    return dict(cfg.config) if cfg else {}


def sync_cdc(db: Session, source: DataSource, *, force: bool = False, user_id=None, transport=None) -> IngestionRun:
    if source.status == "DISABLED":
        raise AppError("source_disabled", "This source is disabled", 409)
    cfg = active_config(db, source)
    min_hours = float(cfg.get("min_sync_interval_hours", 24))
    if not force and source.last_success_at and utcnow() - source.last_success_at < timedelta(hours=min_hours):
        run = IngestionRun(organization_id=source.organization_id, data_source_id=source.id, trigger="manual", status="SKIPPED_NOT_DUE",
                           started_at=utcnow(), finished_at=utcnow(), created_by=user_id,
                           error_message=f"Last successful sync was less than {min_hours:g} h ago; CDC publishes weekly. Use force to override.")
        db.add(run)
        db.commit()
        return run
    last = db.execute(select(func.max(SurveillanceObservation.observed_at)).where(SurveillanceObservation.source_id == source.id,
                                                                                    SurveillanceObservation.is_retracted.is_(False))).scalar()
    if last:
        cfg["since_date_end"] = last.date().isoformat()
    connector = CDCNWSSConnector(dataset_id=cfg.get("dataset_id", "2ew6-ywp6"), transport=transport)
    run = IngestionRun(organization_id=source.organization_id, data_source_id=source.id, trigger="manual", created_by=user_id,
                       params={"config": cfg}, status="RUNNING", started_at=utcnow())
    db.add(run)
    db.commit()
    try:
        fetched = asyncio.run(connector.fetch(cfg))
    except Exception as exc:
        from app.models import Alert

        run.status = "FAILED"
        run.error_message = f"Fetch failed: {type(exc).__name__}: {exc}"[:2000]
        run.finished_at = utcnow()
        source.last_attempt_at = utcnow()
        source.last_error = run.error_message
        db.add(Alert(organization_id=source.organization_id, alert_type="source_failure", severity="critical",
                     title=f"Sync failed for {source.name}", body=run.error_message, entity_type="ingestion_run", entity_id=str(run.id)))
        db.commit()
        return run
    records, errors = connector.normalize(fetched)
    run.params = {**run.params, "pages": fetched.pages, "fetch": fetched.params}
    return ingest_records(db, source=source, records=records, pre_errors=errors, run=run, user_id=user_id)


def load_synthetic(db: Session, organization_id: uuid.UUID, config: ScenarioConfig | None = None, user_id=None) -> dict:
    source = db.query(DataSource).filter_by(organization_id=organization_id, key="synthetic").one()
    out = generate(config)
    run = ingest_records(db, source=source, records=out.records, trigger="synthetic", user_id=user_id,
                         params={"scenario": out.config.name, "seed": out.config.seed, "weeks": out.config.weeks,
                                 "pathogen": out.config.pathogen, "ground_truth": out.ground_truth})
    added = 0
    for c in out.candidate_sites:
        if db.query(SurveillanceSite).filter_by(organization_id=organization_id, code=c["code"]).first():
            continue
        db.add(SurveillanceSite(organization_id=organization_id, code=c["code"], name=c["name"], site_type=c["site_type"],
                                geographic_area_id=c["geographic_area_id"], latitude=c["latitude"], longitude=c["longitude"],
                                location=WKTElement(f"POINT({c['longitude']} {c['latitude']})", srid=4326), is_candidate=True,
                                sampling_cost=c["sampling_cost"], capacity_per_week=c["capacity_per_week"],
                                population_served=c["population_served"], is_synthetic=True))
        added += 1
    db.commit()
    return {"ingestion_run_id": str(run.id), "status": run.status, "records_accepted": run.records_accepted,
            "candidate_sites_added": added, "ground_truth": out.ground_truth}


# --- job entry points (called inline or by the RQ worker) ---

def job_sync_source(source_id: str, force: bool = False, user_id: str | None = None) -> dict:
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        source = db.get(DataSource, uuid.UUID(source_id))
        run = sync_cdc(db, source, force=force, user_id=uuid.UUID(user_id) if user_id else None)
        return {"ingestion_run_id": str(run.id), "status": run.status}
