"""Small serialisers shared by routers."""
from app.models import DataSource, IngestionRun, SurveillanceObservation, SurveillanceSite


def observation_dict(o: SurveillanceObservation, names: dict | None = None) -> dict:
    names = names or {}
    detail = {}
    for rel in ("wastewater", "clinical", "environmental", "animal", "genomic"):
        d = getattr(o, rel, None)
        if d is not None:
            detail = {c.name: getattr(d, c.name) for c in d.__table__.columns if c.name != "observation_id"}
    return {
        "id": str(o.id), "observation_type": o.observation_type, "pathogen_id": o.pathogen_id,
        "pathogen_name": names.get(("pathogen", o.pathogen_id)), "source_id": str(o.source_id),
        "source_name": names.get(("source", o.source_id)), "source_record_id": o.source_record_id,
        "site_id": str(o.site_id) if o.site_id else None, "site_name": names.get(("site", o.site_id)),
        "geographic_area_id": o.geographic_area_id, "geographic_area_name": names.get(("area", o.geographic_area_id)),
        "observed_at": o.observed_at, "reported_at": o.reported_at, "ingested_at": o.ingested_at, "latitude": o.latitude,
        "longitude": o.longitude, "value": o.value, "unit": o.unit, "population_denominator": o.population_denominator,
        "quality_flags": o.quality_flags or [], "is_synthetic": o.is_synthetic, "data_origin": o.data_origin,
        "provenance_url": o.provenance_url, "metadata": o.attributes or {}, "detail": detail,
        "ingestion_run_id": str(o.ingestion_run_id) if o.ingestion_run_id else None, "is_retracted": o.is_retracted,
    }


def source_dict(s: DataSource, observation_count: int | None = None) -> dict:
    return {"id": str(s.id), "key": s.key, "name": s.name, "connector_type": s.connector_type, "source_kind": s.source_kind,
            "description": s.description, "homepage_url": s.homepage_url, "license": s.license, "update_frequency": s.update_frequency,
            "reliability_score": s.reliability_score, "dependency_group": s.dependency_group, "status": s.status,
            "is_synthetic": s.is_synthetic, "last_attempt_at": s.last_attempt_at, "last_success_at": s.last_success_at,
            "last_error": s.last_error, "observation_count": observation_count}


def run_dict(r: IngestionRun, source_name: str | None = None, quality=None) -> dict:
    return {"id": str(r.id), "data_source_id": str(r.data_source_id), "source_name": source_name, "status": r.status, "trigger": r.trigger,
            "started_at": r.started_at, "finished_at": r.finished_at, "created_at": r.created_at, "records_received": r.records_received,
            "records_accepted": r.records_accepted, "records_rejected": r.records_rejected, "file_name": r.file_name,
            "error_message": r.error_message, "params": {k: v for k, v in (r.params or {}).items() if k != "ground_truth"},
            "quality": ({"status": quality.quality_status, "counts": quality.counts} if quality else None)}


def site_dict(s: SurveillanceSite) -> dict:
    return {"id": str(s.id), "code": s.code, "name": s.name, "site_type": s.site_type, "geographic_area_id": s.geographic_area_id,
            "latitude": s.latitude, "longitude": s.longitude, "coordinate_precision": s.coordinate_precision,
            "population_served": s.population_served, "is_active": s.is_active, "is_candidate": s.is_candidate,
            "sampling_cost": s.sampling_cost, "capacity_per_week": s.capacity_per_week, "is_synthetic": s.is_synthetic}
