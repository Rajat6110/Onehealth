"""Run a batch of canonical records through validation and persist them inside an ingestion run."""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime

from geoalchemy2.elements import WKTElement
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import utcnow
from app.ingestion.connectors.cdc_nwss import county_area_for
from app.ingestion.validators.records import ValidationResult, quality_status, validate_records
from app.models import (
    Alert,
    AnimalHealthEvent,
    ClinicalAggregate,
    DatasetVersion,
    DataSource,
    EnvironmentalSample,
    GenomicObservation,
    GeographicArea,
    IngestionError,
    IngestionRun,
    Pathogen,
    QualityAssessment,
    SurveillanceObservation,
    SurveillanceSite,
    WastewaterSample,
)
from app.schemas.observation import CanonicalRecord, RecordError

log = logging.getLogger("sentinel.ingest")


def point(lat, lon):
    return WKTElement(f"POINT({lon} {lat})", srid=4326) if lat is not None and lon is not None else None


def area_lookup(db: Session) -> dict[str, str]:
    out: dict[str, str] = {}
    for a in db.query(GeographicArea.id, GeographicArea.name).all():
        out[a.id] = a.id
        out[a.id.lower()] = a.id
        out[a.name.lower()] = a.id
        out[a.name.split(" (")[0].lower()] = a.id
    return out


def existing_keys(db: Session, source_id: uuid.UUID, keys: list[str]) -> set[str]:
    found: set[str] = set()
    for i in range(0, len(keys), 5000):
        chunk = keys[i:i + 5000]
        rows = db.execute(select(SurveillanceObservation.source_record_id).where(
            SurveillanceObservation.source_id == source_id, SurveillanceObservation.source_record_id.in_(chunk))).scalars()
        found.update(rows)
    return found


def _ensure_county_areas(db: Session, records: list[CanonicalRecord]) -> None:
    needed = {r.geography_id: r for r in records if r.geography_id and r.geography_id.startswith("US-") and len(r.geography_id) == 8}
    if not needed:
        return
    have = set(db.execute(select(GeographicArea.id).where(GeographicArea.id.in_(list(needed)))).scalars())
    for gid, rec in needed.items():
        if gid in have:
            continue
        aid, name, parent = county_area_for(gid[3:], rec.metadata.get("county_names"))
        db.add(GeographicArea(id=aid, name=name, level="county", parent_id=parent, country_code="USA",
                              latitude=rec.latitude, longitude=rec.longitude, centroid=point(rec.latitude, rec.longitude)))
    db.flush()


def _upsert_sites(db: Session, org_id: uuid.UUID, records: list[CanonicalRecord], is_synthetic: bool) -> dict[str, uuid.UUID]:
    refs = {r.site.code: r.site for r in records if r.site}
    if not refs:
        return {}
    existing = {s.code: s for s in db.query(SurveillanceSite).filter(SurveillanceSite.organization_id == org_id,
                                                                     SurveillanceSite.code.in_(list(refs))).all()}
    for code, ref in refs.items():
        site = existing.get(code)
        if site is None:
            site = SurveillanceSite(organization_id=org_id, code=code, name=ref.name, site_type=ref.site_type,
                                    geographic_area_id=ref.geographic_area_id, latitude=ref.latitude, longitude=ref.longitude,
                                    location=point(ref.latitude, ref.longitude), coordinate_precision=ref.coordinate_precision,
                                    population_served=ref.population_served, is_synthetic=is_synthetic)
            db.add(site)
            existing[code] = site
        elif site.is_candidate:
            site.is_candidate = False  # a candidate that now reports data becomes an active site
    db.flush()
    return {c: s.id for c, s in existing.items()}


def _detail_model(obs_type: str, obs_id: uuid.UUID, d: dict):
    if obs_type == "wastewater":
        return WastewaterSample(observation_id=obs_id, sample_type=d.get("sample_type"), metric_name=d.get("metric_name"),
                                normalization_method=d.get("normalization_method"), concentration=d.get("concentration"),
                                reporting_jurisdiction=d.get("reporting_jurisdiction"))
    if obs_type == "clinical":
        return ClinicalAggregate(observation_id=obs_id, case_count=d.get("case_count"), test_count=d.get("test_count"),
                                 positivity=d.get("positivity"), facility_type=d.get("facility_type"), suppressed=bool(d.get("suppressed")))
    if obs_type == "environmental":
        return EnvironmentalSample(observation_id=obs_id, matrix=d.get("matrix"), method=d.get("method"))
    if obs_type == "animal":
        return AnimalHealthEvent(observation_id=obs_id, species_id=d.get("species_id"), official_report_id=d.get("official_report_id"),
                                 outbreak_status=d.get("outbreak_status"), cases=d.get("cases"), deaths=d.get("deaths"))
    if obs_type == "genomic":
        return GenomicObservation(observation_id=obs_id, accession=d.get("accession"), lineage=d.get("lineage"),
                                  snp_cluster=d.get("snp_cluster"), amr_genotypes=d.get("amr_genotypes") or [],
                                  isolation_source=d.get("isolation_source"))
    return None


def validate_batch(db: Session, source: DataSource, records: list[CanonicalRecord]) -> ValidationResult:
    keys = [r.source_record_id for r in records if r.source_record_id]
    known_pathogens = set(db.execute(select(Pathogen.id)).scalars())
    return validate_records(records, existing_keys=existing_keys(db, source.id, keys), min_group_size=get_settings().min_group_size,
                            known_pathogens=known_pathogens)


def ingest_records(db: Session, *, source: DataSource, records: list[CanonicalRecord], pre_errors: list[RecordError] | None = None,
                   trigger: str = "manual", user_id: uuid.UUID | None = None, file_name: str | None = None,
                   file_sha256: str | None = None, params: dict | None = None, run: IngestionRun | None = None) -> IngestionRun:
    """Validate and persist; a failure rolls back every row of the batch and marks the run FAILED."""
    pre_errors = pre_errors or []
    if run is None:
        run = IngestionRun(organization_id=source.organization_id, data_source_id=source.id, trigger=trigger, created_by=user_id,
                           file_name=file_name, file_sha256=file_sha256, params=params or {})
        db.add(run)
    run.status = "RUNNING"
    run.started_at = utcnow()
    source.last_attempt_at = run.started_at
    db.commit()
    run_id = run.id
    try:
        result = validate_batch(db, source, records)
        _ensure_county_areas(db, result.accepted)
        site_ids = _upsert_sites(db, source.organization_id, result.accepted, source.is_synthetic)
        received = len(records) + len(pre_errors)
        objs = []
        for rec in result.accepted:
            sid = site_ids.get(rec.site.code) if rec.site else None
            lat, lon = rec.latitude, rec.longitude
            if lat is None and rec.site and rec.site.latitude is not None:
                lat, lon = rec.site.latitude, rec.site.longitude
            geo = rec.geography_id or (rec.site.geographic_area_id if rec.site else None)
            obs = SurveillanceObservation(
                id=uuid.uuid4(), organization_id=source.organization_id, observation_type=rec.observation_type, pathogen_id=rec.pathogen_id,
                source_id=source.id, source_record_id=rec.source_record_id, ingestion_run_id=run_id, site_id=sid, geographic_area_id=geo,
                observed_at=rec.observed_at, reported_at=rec.reported_at, latitude=lat, longitude=lon, location=point(lat, lon),
                value=rec.value, unit=rec.unit, population_denominator=rec.population_denominator, attributes=rec.metadata,
                quality_flags=rec.quality_flags, is_synthetic=rec.is_synthetic or source.is_synthetic, data_origin=rec.data_origin,
                provenance_url=rec.provenance_url,
            )
            objs.append(obs)
            detail = _detail_model(rec.observation_type, obs.id, rec.detail)
            if detail is not None:
                objs.append(detail)
        # Observations first, then sector details (FK order).
        db.add_all([o for o in objs if isinstance(o, SurveillanceObservation)])
        db.flush()
        db.add_all([o for o in objs if not isinstance(o, SurveillanceObservation)])
        all_errors = pre_errors + result.errors
        for e in all_errors[:5000]:
            db.add(IngestionError(ingestion_run_id=run_id, row_number=e.row_number, field=e.field, error_code=e.code,
                                  message=e.message[:2000], raw_record=_jsonable(e.raw)))
        counts = dict(result.counts)
        counts["schema_errors"] = sum(1 for e in pre_errors if e.code == "SCHEMA_ERROR")
        accepted = len(result.accepted)
        status = quality_status(received, accepted, counts)
        db.add(QualityAssessment(ingestion_run_id=run_id, records_received=received, records_accepted=accepted,
                                 records_rejected=received - accepted, counts=counts, quality_status=status))
        content_hash = file_sha256 or hashlib.sha256(json.dumps(sorted(r.source_record_id or "" for r in result.accepted)).encode()).hexdigest()
        version = DatasetVersion(data_source_id=source.id, version_label=f"{source.key}@{utcnow():%Y-%m-%dT%H:%M}",
                                 content_hash=content_hash, record_count=accepted)
        db.add(version)
        db.flush()
        run.dataset_version_id = version.id
        run.records_received, run.records_accepted, run.records_rejected = received, accepted, received - accepted
        run.status = "SUCCEEDED" if status != "FAILED" or accepted > 0 else "FAILED"
        if accepted == 0 and received > 0:
            run.status = "FAILED"
            run.error_message = "No records passed validation"
        run.finished_at = utcnow()
        if run.status == "SUCCEEDED":
            source.last_success_at = run.finished_at
            source.last_error = None
            if source.status == "UNCONFIGURED":
                source.status = "CONFIGURED"
        else:
            source.last_error = run.error_message
        if status != "PASSED":
            db.add(Alert(organization_id=source.organization_id, alert_type="quality_warning",
                         severity="warning" if status == "REVIEW_REQUIRED" else "critical",
                         title=f"Data quality {status.replace('_', ' ').lower()} for {source.name}",
                         body=f"{received - accepted} of {received} records rejected; checks: "
                              + ", ".join(f"{k}={v}" for k, v in counts.items() if v),
                         entity_type="ingestion_run", entity_id=str(run_id)))
        db.commit()
        return run
    except Exception as exc:
        db.rollback()
        log.exception("ingestion failed")
        run = db.get(IngestionRun, run_id)
        src = db.get(DataSource, source.id)
        run.status = "FAILED"
        run.error_message = f"{type(exc).__name__}: {exc}"[:2000]
        run.finished_at = utcnow()
        src.last_error = run.error_message
        db.add(Alert(organization_id=src.organization_id, alert_type="source_failure", severity="critical",
                     title=f"Ingestion failed for {src.name}", body=run.error_message, entity_type="ingestion_run", entity_id=str(run_id)))
        db.commit()
        return run


def rollback_run(db: Session, run: IngestionRun, user_id: uuid.UUID | None = None) -> int:
    """Retract (never delete) every observation created by a run; history stays auditable."""
    res = db.execute(update(SurveillanceObservation).where(SurveillanceObservation.ingestion_run_id == run.id,
                                                           SurveillanceObservation.is_retracted.is_(False)).values(is_retracted=True))
    run.status = "ROLLED_BACK"
    run.params = {**(run.params or {}), "rolled_back_at": datetime.now(UTC).isoformat(), "rolled_back_by": str(user_id) if user_id else None}
    db.flush()
    return res.rowcount or 0


def _jsonable(raw):
    if raw is None:
        return None
    try:
        return json.loads(json.dumps(raw, default=str))
    except Exception:
        return {"repr": str(raw)[:1000]}
