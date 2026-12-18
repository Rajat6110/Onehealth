"""Run anomaly detection over every surveillance series and store signals (ML output only)."""
from __future__ import annotations

import logging
import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.ml.anomaly_detection.detectors import METHODS, DetectorConfig, flagged_runs, score_series
from app.ml.anomaly_detection.uncertainty import breakdown
from app.ml.preprocessing.series import to_weekly
from app.models import Alert, DataSource, GeographicArea, SignalDetection, SignalModel, SurveillanceObservation as Obs, SurveillanceSite

log = logging.getLogger("sentinel.detection")
SUM_UNITS = {"cases", "outbreaks", "sequences", "isolates", "count", "events", "animals_affected", "tests"}


def series_key(obs_type: str, pathogen: str | None, site_id, area: str | None, source_id) -> str:
    loc = f"site:{site_id}" if site_id else f"area:{area}"
    return f"{obs_type}|{pathogen or 'unknown'}|{loc}|src:{source_id}"


def next_code(db: Session, prefix: str, model, org_id) -> str:
    year = datetime.now(timezone.utc).year
    n = db.query(func.count()).select_from(model).filter(model.organization_id == org_id).scalar() or 0
    while True:
        n += 1
        code = f"{prefix}-{year}-{n:04d}"
        if not db.query(model).filter(model.code == code).first():
            return code


def haversine_km(a_lat, a_lon, b_lat, b_lon) -> float:
    r = 6371.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def load_series(db: Session, org_id: uuid.UUID, recent_days: int = 120, history_weeks: int = 156):
    """Group recent-enough series. Returns {key: (meta, rows)}."""
    latest = db.execute(select(func.max(Obs.observed_at)).where(Obs.organization_id == org_id, Obs.is_retracted.is_(False))).scalar()
    if latest is None:
        return {}, None
    since = latest - timedelta(weeks=history_weeks)
    rows = db.execute(select(Obs.observation_type, Obs.pathogen_id, Obs.site_id, Obs.geographic_area_id, Obs.source_id, Obs.observed_at,
                             Obs.value, Obs.id, Obs.unit, Obs.is_synthetic, Obs.quality_flags)
                      .where(Obs.organization_id == org_id, Obs.is_retracted.is_(False), Obs.observed_at >= since,
                             Obs.observation_type.in_(["wastewater", "clinical", "animal", "environmental", "genomic"]))).all()
    groups: dict[str, dict] = defaultdict(lambda: {"rows": [], "flags": defaultdict(set)})
    for r in rows:
        k = series_key(r.observation_type, r.pathogen_id, r.site_id, r.geographic_area_id, r.source_id)
        g = groups[k]
        g["meta"] = {"observation_type": r.observation_type, "pathogen_id": r.pathogen_id, "site_id": r.site_id,
                     "geographic_area_id": r.geographic_area_id, "source_id": r.source_id, "unit": r.unit}
        g["synthetic"] = g.get("synthetic", False) or r.is_synthetic
        g["rows"].append((r.observed_at, r.value, str(r.id)))
        g["flags"][r.observed_at.date()].update(r.quality_flags or [])
    cutoff = latest - timedelta(days=recent_days)
    return {k: g for k, g in groups.items() if max(x[0] for x in g["rows"]) >= cutoff}, latest


def run_detection(db: Session, org_id: uuid.UUID, lookback_weeks: int = 8, cfg: DetectorConfig | None = None) -> dict:
    cfg = cfg or DetectorConfig()
    model = db.query(SignalModel).filter_by(name="ensemble", version="1.0").one()
    groups, latest = load_series(db, org_id)
    if not groups:
        return {"series_analyzed": 0, "signals_created": 0, "signals_updated": 0}
    sources = {s.id: s for s in db.query(DataSource).filter_by(organization_id=org_id)}
    sites = {s.id: s for s in db.query(SurveillanceSite).filter_by(organization_id=org_id)}
    areas = {a.id: a for a in db.query(GeographicArea)}
    created = updated = 0
    new_signals: list[SignalDetection] = []
    for key, g in groups.items():
        meta = g["meta"]
        how = "sum" if (meta["unit"] or "").lower() in SUM_UNITS else "mean"
        s = to_weekly(g["rows"], key, how=how, meta=meta)
        n = len(s.values)
        if s.n_observed < cfg.min_history + 2:
            continue
        start = max(cfg.min_history, n - lookback_weeks)
        sc = score_series(s.values, cfg, start=start)
        for a, b in flagged_runs(sc.flags, start):
            peak = a + int(np.nanargmax(sc.z[a:b + 1]))
            obs_ids = [uuid.UUID(i) for w in range(a, b + 1) for i in s.observation_ids[w]]
            site = sites.get(meta["site_id"])
            area = areas.get(meta["geographic_area_id"])
            lat = site.latitude if site and site.latitude is not None else (area.latitude if area else None)
            lon = site.longitude if site and site.longitude is not None else (area.longitude if area else None)
            precision = site.coordinate_precision if site else ("county_centroid" if area and area.level == "county" else "state_centroid")
            src = sources.get(meta["source_id"])
            votes_peak = int(sc.votes[peak])
            n_methods = 5 + int(cfg.use_isolation_forest)
            unc = breakdown(z_peak=float(sc.z[peak]), votes_peak=votes_peak, n_methods=n_methods,
                            values_window=s.values[max(0, a - 4): b + 1], history_observed=int(np.sum(~np.isnan(s.values[:a]))),
                            quality_flags=_all_flags(g, s, a, b), source_reliability=src.reliability_score if src else 0.5,
                            coordinate_precision=precision, persistence_weeks=b - a + 1, notes=sc.notes)
            window_start = s.dates[a].to_pydatetime().replace(tzinfo=timezone.utc)
            window_end = s.dates[b].to_pydatetime().replace(tzinfo=timezone.utc)
            existing = (db.query(SignalDetection).filter(SignalDetection.organization_id == org_id, SignalDetection.series_key == key,
                                                         SignalDetection.window_end >= window_start - timedelta(days=14))
                        .order_by(SignalDetection.window_end.desc()).first())
            model_output = {
                "methods": {m: _f(sc.method_scores[m][peak]) for m in METHODS},
                "flags": {m: bool(sc.method_flags[m][peak]) for m in METHODS},
                "votes": votes_peak, "min_votes": cfg.min_votes, "z_series_window": [_f(x) for x in sc.z[a:b + 1]],
                "expected_series_window": [_f(x) for x in sc.expected[a:b + 1]], "config": cfg.__dict__,
                "latitude": lat, "longitude": lon, "coordinate_precision": precision, "aggregation": how,
                "persistence_weeks": b - a + 1, "notes": sc.notes,
            }
            methods_triggered = [m for m in METHODS if sc.method_flags[m][a:b + 1].any()]
            if existing and existing.status != "DISMISSED":
                existing.window_end = window_end
                existing.window_start = min(existing.window_start, window_start)
                existing.score = max(existing.score, float(sc.z[peak]))
                existing.observed_value = _f(s.values[peak])
                existing.baseline_value = _f(sc.expected[peak])
                existing.uncertainty = unc
                existing.model_output = model_output
                existing.methods_triggered = methods_triggered
                existing.observation_ids = sorted(set(existing.observation_ids or []) | set(obs_ids))
                existing.detected_at = utcnow()
                updated += 1
                continue
            if existing and existing.status == "DISMISSED" and existing.window_end >= window_end:
                continue
            strong = float(sc.z[peak]) >= 5 and (b - a + 1) >= 2
            sig = SignalDetection(
                code=next_code(db, "SIG", SignalDetection, org_id), organization_id=org_id, signal_model_id=model.id,
                observation_type=meta["observation_type"], pathogen_id=meta["pathogen_id"], geographic_area_id=meta["geographic_area_id"],
                site_id=meta["site_id"], source_id=meta["source_id"], series_key=key, detected_at=utcnow(), window_start=window_start,
                window_end=window_end, observed_value=_f(s.values[peak]), baseline_value=_f(sc.expected[peak]),
                baseline_std=_f(sc.scale[peak]), score=float(sc.z[peak]), direction="up", methods_triggered=methods_triggered,
                status="REQUIRES_ATTENTION" if strong else "NEW", uncertainty=unc, model_output=model_output,
                observation_ids=obs_ids, is_synthetic=bool(g.get("synthetic")),
            )
            db.add(sig)
            db.flush()
            new_signals.append(sig)
            created += 1
    for sig in new_signals:
        label = f"{sig.observation_type} signal {sig.code}"
        place = areas[sig.geographic_area_id].name if sig.geographic_area_id in areas else "unknown area"
        db.add(Alert(organization_id=org_id, alert_type="new_signal", severity="warning" if sig.status == "REQUIRES_ATTENTION" else "info",
                     title=f"New {label} in {place}" + (" (synthetic data)" if sig.is_synthetic else ""),
                     body=f"Robust z {sig.score:.1f}; detectors: {', '.join(sig.methods_triggered)}. Statistical anomaly only — requires review.",
                     entity_type="signal", entity_id=str(sig.id)))
    db.commit()
    return {"series_analyzed": len(groups), "signals_created": created, "signals_updated": updated, "latest_observation": latest}


def _all_flags(g, s, a, b) -> set[str]:
    out: set[str] = set()
    for d in s.dates[a:b + 1]:
        for day, fl in g["flags"].items():
            if abs((datetime(day.year, day.month, day.day) - d.to_pydatetime()).days) <= 6:
                out |= set(fl)
    return out


def _f(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or math.isinf(x) else round(x, 4)


def related_signals(db: Session, sig: SignalDetection, radius_km: float = 75.0, days: int = 28) -> list[dict]:
    lat, lon = sig.model_output.get("latitude"), sig.model_output.get("longitude")
    cands = db.query(SignalDetection).filter(SignalDetection.organization_id == sig.organization_id, SignalDetection.id != sig.id,
                                             SignalDetection.window_end >= sig.window_start - timedelta(days=days),
                                             SignalDetection.window_start <= sig.window_end + timedelta(days=days)).all()
    out = []
    for c in cands:
        clat, clon = c.model_output.get("latitude"), c.model_output.get("longitude")
        dist = haversine_km(lat, lon, clat, clon) if None not in (lat, lon, clat, clon) else None
        same_area = c.geographic_area_id == sig.geographic_area_id
        if not same_area and (dist is None or dist > radius_km):
            continue
        lag = (c.window_start - sig.window_start).days
        out.append({"id": str(c.id), "code": c.code, "observation_type": c.observation_type, "pathogen_id": c.pathogen_id,
                    "geographic_area_id": c.geographic_area_id, "distance_km": round(dist, 1) if dist is not None else None,
                    "lag_days": lag, "score": round(c.score, 2), "status": c.status, "is_synthetic": c.is_synthetic,
                    "same_pathogen": c.pathogen_id == sig.pathogen_id})
    return sorted(out, key=lambda x: (x["distance_km"] or 0, abs(x["lag_days"])))


def job_run_detection(organization_id: str) -> dict:
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        res = run_detection(db, uuid.UUID(organization_id))
        res["latest_observation"] = str(res.get("latest_observation"))
        return res
