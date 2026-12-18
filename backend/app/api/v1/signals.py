from datetime import datetime, timedelta, timezone

import numpy as np
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.db.session import get_db
from app.ml.anomaly_detection.detectors import DetectorConfig, score_series
from app.ml.forecasting.models import forecast
from app.ml.preprocessing.series import to_weekly
from app.models import DataSource, GeographicArea, Investigation, Pathogen, SignalDetection, SignalModel, SurveillanceSite
from app.models import SurveillanceObservation as Obs
from app.services.detection import SUM_UNITS, job_run_detection, related_signals
from app.services.serializers import observation_dict
from app.tasks.queue import enqueue

router = APIRouter(prefix="/signals", tags=["signals"])


def signal_dict(s: SignalDetection, names: dict) -> dict:
    return {"id": str(s.id), "code": s.code, "observation_type": s.observation_type, "pathogen_id": s.pathogen_id,
            "pathogen_name": names.get(("p", s.pathogen_id)), "geographic_area_id": s.geographic_area_id,
            "geographic_area_name": names.get(("a", s.geographic_area_id)), "site_id": str(s.site_id) if s.site_id else None,
            "site_name": names.get(("s", s.site_id)), "source_id": str(s.source_id) if s.source_id else None,
            "source_name": names.get(("src", s.source_id)), "detected_at": s.detected_at, "window_start": s.window_start,
            "window_end": s.window_end, "observed_value": s.observed_value, "baseline_value": s.baseline_value, "score": s.score,
            "methods_triggered": s.methods_triggered, "status": s.status, "is_synthetic": s.is_synthetic,
            "persistence_weeks": (s.model_output or {}).get("persistence_weeks"),
            "data_quality": (s.uncertainty or {}).get("data_quality", {}).get("level"),
            "latitude": (s.model_output or {}).get("latitude"), "longitude": (s.model_output or {}).get("longitude"),
            "review_note": s.review_note}


def names(db: Session, org_id) -> dict:
    out: dict = {}
    out.update({("p", p.id): p.name for p in db.query(Pathogen)})
    out.update({("a", a.id): a.name for a in db.query(GeographicArea.id, GeographicArea.name)})
    out.update({("s", s.id): s.name for s in db.query(SurveillanceSite.id, SurveillanceSite.name).filter_by(organization_id=org_id)})
    out.update({("src", s.id): s.name for s in db.query(DataSource.id, DataSource.name).filter_by(organization_id=org_id)})
    return out


@router.get("")
def list_signals(ctx: Context = Depends(require("signals:read")), page: Page = Depends(pagination), status: str | None = None,
                 pathogen_id: str | None = None, geography_id: str | None = None, observation_type: str | None = None,
                 source_id: str | None = None, min_score: float | None = None, date_from: datetime | None = None,
                 date_to: datetime | None = None, method: str | None = None, synthetic: bool | None = None,
                 sort: str = Query("detected_at"), db: Session = Depends(get_db)):
    q = db.query(SignalDetection).filter(SignalDetection.organization_id == ctx.organization_id)
    if status:
        q = q.filter(SignalDetection.status.in_(status.split(",")))
    if pathogen_id:
        q = q.filter(SignalDetection.pathogen_id == pathogen_id)
    if geography_id:
        q = q.filter(SignalDetection.geographic_area_id.like(f"{geography_id}%"))
    if observation_type:
        q = q.filter(SignalDetection.observation_type.in_(observation_type.split(",")))
    if source_id:
        q = q.filter(SignalDetection.source_id == source_id)
    if min_score is not None:
        q = q.filter(SignalDetection.score >= min_score)
    if date_from:
        q = q.filter(SignalDetection.window_end >= date_from)
    if date_to:
        q = q.filter(SignalDetection.window_start <= date_to)
    if method:
        q = q.filter(SignalDetection.methods_triggered.any(method))
    if synthetic is not None:
        q = q.filter(SignalDetection.is_synthetic.is_(synthetic))
    order = {"score": SignalDetection.score.desc(), "window_end": SignalDetection.window_end.desc()}.get(sort, SignalDetection.detected_at.desc())
    q = q.order_by(order, SignalDetection.code.desc())
    nm = names(db, ctx.organization_id)
    data = paginate(q, page, lambda s: signal_dict(s, nm))
    counts = dict(db.query(SignalDetection.status, __import__("sqlalchemy").func.count()).filter(
        SignalDetection.organization_id == ctx.organization_id).group_by(SignalDetection.status).all())
    data["status_counts"] = counts
    return data


@router.post("/detect")
def detect(ctx: Context = Depends(require("signals:detect")), db: Session = Depends(get_db)):
    audit(db, action="signals.detect", user=ctx.user, organization_id=ctx.organization_id)
    db.commit()
    return enqueue(job_run_detection, str(ctx.organization_id))


def _get(db, ctx, signal_id) -> SignalDetection:
    s = db.query(SignalDetection).filter(SignalDetection.organization_id == ctx.organization_id,
                                         (SignalDetection.code == signal_id) | (SignalDetection.id == _uuid_or_none(signal_id))).one_or_none()
    if s is None:
        raise NotFound("Signal")
    return s


def _uuid_or_none(x):
    import uuid

    try:
        return uuid.UUID(x)
    except ValueError:
        return None


@router.get("/{signal_id}")
def get_signal(signal_id: str, ctx: Context = Depends(require("signals:read")), db: Session = Depends(get_db)):
    s = _get(db, ctx, signal_id)
    nm = names(db, ctx.organization_id)
    data = signal_dict(s, nm)
    data["uncertainty"] = s.uncertainty
    data["model_output"] = s.model_output
    model = db.get(SignalModel, s.signal_model_id)
    data["model"] = {"name": model.name, "version": model.version, "method": model.method, "params": model.params, "description": model.description}
    # Reconstruct the series with the same configuration for the chart (deterministic, no LLM).
    obs_type, pathogen, loc, src = s.series_key.split("|")
    q = db.query(Obs).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False), Obs.observation_type == obs_type,
                             Obs.observed_at >= s.window_end - timedelta(weeks=104), Obs.observed_at <= s.window_end + timedelta(weeks=8))
    if pathogen != "unknown":
        q = q.filter(Obs.pathogen_id == pathogen)
    q = q.filter(Obs.site_id == loc[5:]) if loc.startswith("site:") else q.filter(Obs.geographic_area_id == loc[5:])
    q = q.filter(Obs.source_id == src[4:])
    rows = q.order_by(Obs.observed_at).all()
    unit = rows[0].unit if rows else None
    series = to_weekly([(o.observed_at, o.value, str(o.id)) for o in rows], s.series_key, how="sum" if (unit or "").lower() in SUM_UNITS else "mean")
    chart = []
    fc = {}
    if len(series.values):
        cfg = DetectorConfig(**{k: v for k, v in (s.model_output.get("config") or {}).items() if k in DetectorConfig.__dataclass_fields__})
        sc = score_series(series.values, cfg, start=cfg.min_history)
        for i, d in enumerate(series.dates):
            v = series.values[i]
            e = sc.expected[i]
            band = sc.scale[i]
            lo = float(np.expm1(np.log1p(e) - 2 * band)) if not np.isnan(e) and not np.isnan(band) else None
            hi = float(np.expm1(np.log1p(e) + 2 * band)) if not np.isnan(e) and not np.isnan(band) else None
            chart.append({"week": d.date().isoformat(), "value": None if np.isnan(v) else float(v), "expected": None if np.isnan(e) else float(e),
                          "lower": lo, "upper": hi, "flagged": bool(sc.flags[i]), "z": None if np.isnan(sc.z[i]) else float(sc.z[i])})
        if series.n_observed >= 20:
            mean, lo80, hi80 = forecast(series.values, 4, "exponential_smoothing")
            last = series.dates[-1]
            fc = {"method": "exponential_smoothing", "interval": 0.8,
                  "points": [{"week": (last + timedelta(weeks=k + 1)).date().isoformat(), "mean": float(mean[k]), "lower": float(max(lo80[k], 0)),
                              "upper": float(hi80[k])} for k in range(4)]}
    data["series"] = chart
    data["unit"] = unit
    data["forecast"] = fc
    obs = db.query(Obs).filter(Obs.id.in_(s.observation_ids or [])).order_by(Obs.observed_at).limit(50).all()
    onm = {("pathogen", k[1]): v for k, v in nm.items() if k[0] == "p"}
    onm.update({("area", k[1]): v for k, v in nm.items() if k[0] == "a"})
    onm.update({("site", k[1]): v for k, v in nm.items() if k[0] == "s"})
    onm.update({("source", k[1]): v for k, v in nm.items() if k[0] == "src"})
    data["observations"] = [observation_dict(o, onm) for o in obs]
    data["related_signals"] = related_signals(db, s)
    data["related_note"] = "Related signals overlap in space and time. Co-occurrence alone does not establish a causal link."
    data["investigations"] = [{"id": str(i.id), "code": i.code, "status": i.status, "title": i.title}
                              for i in db.query(Investigation).filter_by(triggering_signal_id=s.id)]
    data["suggested_investigation"] = suggested_investigation(s, data["related_signals"], nm)
    return data


def suggested_investigation(s: SignalDetection, related: list[dict], nm: dict) -> dict:
    place = nm.get(("a", s.geographic_area_id), s.geographic_area_id or "unknown area")
    pathogen = nm.get(("p", s.pathogen_id), s.pathogen_id or "unspecified pathogen")
    streams = sorted({s.observation_type} | {r["observation_type"] for r in related})
    return {"title": f"{s.observation_type.title()} anomaly — {pathogen} — {place}",
            "objective": f"Determine whether the {s.observation_type} anomaly {s.code} reflects a change in {pathogen} activity in {place} "
                         f"or an alternative explanation (seasonality, sampling or reporting change, instrument error).",
            "related_streams": streams, "related_signal_count": len(related)}


class ReviewBody(BaseModel):
    status: str = Field(pattern="^(UNDER_REVIEW|DISMISSED|REQUIRES_ATTENTION|NEW)$")
    note: str = Field("", max_length=2000)


@router.post("/{signal_id}/review")
def review(signal_id: str, body: ReviewBody, ctx: Context = Depends(require("signals:review")), db: Session = Depends(get_db)):
    s = _get(db, ctx, signal_id)
    if s.status == "LINKED" and body.status == "DISMISSED":
        raise AppError("linked", "Signal is linked to an investigation; close the investigation instead", 409)
    prev = s.status
    s.status = body.status
    s.review_note = body.note or s.review_note
    audit(db, action="signal.review", user=ctx.user, organization_id=ctx.organization_id, entity_type="signal", entity_id=s.id,
          details={"from": prev, "to": body.status, "note": body.note})
    db.commit()
    return signal_dict(s, names(db, ctx.organization_id))


_ = timezone
