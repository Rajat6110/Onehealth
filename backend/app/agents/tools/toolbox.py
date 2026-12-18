"""Controlled data-access tools for agents.

Agents never receive a database session. They call these tools, which are read-only (except
``register_evidence``), scoped to one organisation, aggregate-only (no record-level clinical data beyond
aggregated counts), logged, and strip simulator-internal metadata so agents cannot read ground truth.
"""
from __future__ import annotations

import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from functools import wraps
from typing import Any

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.anomaly_detection.detectors import DetectorConfig, score_series
from app.ml.preprocessing.series import to_weekly
from app.models import (
    DataSource,
    EvidenceItem,
    GeographicArea,
    SignalDetection,
    SurveillanceSite,
)
from app.models import SurveillanceObservation as Obs
from app.services.detection import SUM_UNITS, haversine_km

HIDDEN_METADATA = {"scenario", "seed", "week_index", "injected_artifact", "lineage_share_new", "claimed_district"}


def logged(fn):
    @wraps(fn)
    def wrapper(self: ToolBox, *args, **kwargs):
        t0 = time.perf_counter()
        status, summary = "ok", ""
        try:
            out = fn(self, *args, **kwargs)
            summary = _summarize(out)
            return out
        except Exception as exc:
            status, summary = "error", f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self.calls.append({"tool": fn.__name__, "args": {k: _short(v) for k, v in kwargs.items()} | ({"args": [_short(a) for a in args]} if args else {}),
                               "status": status, "result": summary[:300], "ms": round((time.perf_counter() - t0) * 1000, 1),
                               "agent": self.current_agent})
    return wrapper


def _short(v):
    if isinstance(v, (list, tuple)) and len(v) > 6:
        return [str(x) for x in v[:6]] + [f"... (+{len(v) - 6})"]
    return str(v) if isinstance(v, (uuid.UUID, datetime)) else v


def _summarize(out) -> str:
    if isinstance(out, list):
        return f"{len(out)} item(s)"
    if isinstance(out, dict):
        return ", ".join(f"{k}={_short(v)}" for k, v in list(out.items())[:6] if not isinstance(v, (list, dict)))
    return str(out)[:200]


class ToolBox:
    def __init__(self, db: Session, organization_id: uuid.UUID, investigation_id: uuid.UUID):
        self.db = db
        self.org = organization_id
        self.investigation_id = investigation_id
        self.calls: list[dict] = []
        self.current_agent = "coordinator"
        self._areas = {a.id: a for a in db.query(GeographicArea)}
        self._sources = {s.id: s for s in db.query(DataSource).filter_by(organization_id=organization_id)}

    # ---------- helpers ----------
    def pathogen_name(self, pathogen_id: str | None) -> str | None:
        from app.models import Pathogen

        p = self.db.get(Pathogen, pathogen_id) if pathogen_id else None
        return p.name if p else pathogen_id

    def area_name(self, area_id: str | None) -> str:
        a = self._areas.get(area_id or "")
        return a.name if a else (area_id or "unknown area")

    def source(self, source_id) -> DataSource | None:
        return self._sources.get(source_id)

    def _base(self):
        return self.db.query(Obs).filter(Obs.organization_id == self.org, Obs.is_retracted.is_(False))

    # ---------- tools ----------
    @logged
    def get_signal(self, signal_id: str) -> dict:
        s = self.db.query(SignalDetection).filter_by(id=signal_id, organization_id=self.org).one()
        return {"id": str(s.id), "code": s.code, "observation_type": s.observation_type, "pathogen_id": s.pathogen_id,
                "geographic_area_id": s.geographic_area_id, "site_id": str(s.site_id) if s.site_id else None,
                "source_id": str(s.source_id) if s.source_id else None, "window_start": s.window_start, "window_end": s.window_end,
                "score": s.score, "observed_value": s.observed_value, "baseline_value": s.baseline_value,
                "persistence_weeks": s.model_output.get("persistence_weeks"), "methods": s.methods_triggered,
                "observation_ids": [str(i) for i in s.observation_ids or []], "is_synthetic": s.is_synthetic,
                "uncertainty": s.uncertainty, "latitude": s.model_output.get("latitude"), "longitude": s.model_output.get("longitude")}

    @logged
    def data_availability(self, area_ids: list[str], start: datetime, end: datetime, pathogen_ids: list[str] | None = None) -> dict:
        q = self._base().with_entities(Obs.observation_type, func.count()).filter(
            Obs.geographic_area_id.in_(area_ids), Obs.observed_at.between(start, end))
        if pathogen_ids:
            q = q.filter((Obs.pathogen_id.in_(pathogen_ids)) | (Obs.observation_type == "animal"))
        return dict(q.group_by(Obs.observation_type).all())

    @logged
    def nearby_areas(self, area_id: str, radius_km: float = 60.0) -> list[dict]:
        a = self._areas.get(area_id)
        if a is None or a.centroid is None:
            return []
        rows = self.db.execute(select(GeographicArea.id, GeographicArea.name, func.ST_Distance(GeographicArea.centroid, a.centroid).label("d"))
                               .where(GeographicArea.id != area_id, GeographicArea.level == a.level,
                                      func.ST_DWithin(GeographicArea.centroid, a.centroid, radius_km * 1000))
                               .order_by("d")).all()
        return [{"id": r.id, "name": r.name, "distance_km": round(r.d / 1000, 1)} for r in rows]

    @logged
    def series_stats(self, observation_type: str, area_id: str, pathogen_id: str | None, end: datetime, weeks: int = 104,
                     site_id: str | None = None) -> dict:
        """Weekly aggregate series with seasonal-adjusted anomaly scores (same detector as the signal engine)."""
        q = self._base().filter(Obs.observation_type == observation_type, Obs.observed_at > end - timedelta(weeks=weeks),
                                Obs.observed_at <= end + timedelta(days=6))
        q = q.filter(Obs.site_id == site_id) if site_id else q.filter(Obs.geographic_area_id == area_id)
        if pathogen_id and observation_type != "animal":
            q = q.filter(Obs.pathogen_id == pathogen_id)
        rows = q.order_by(Obs.observed_at).all()
        if not rows:
            return {"available": False, "observation_type": observation_type, "area_id": area_id}
        unit = rows[0].unit
        how = "sum" if (unit or "").lower() in SUM_UNITS else "mean"
        s = to_weekly([(o.observed_at, o.value, str(o.id)) for o in rows], "tool", how=how)
        n = len(s.values)
        sc = score_series(s.values, DetectorConfig(), start=max(10, n - 8))
        recent = slice(max(0, n - 6), n)
        zr = sc.z[recent]
        flags = sc.flags[recent]
        last_ids = [i for w in range(max(0, n - 6), n) for i in s.observation_ids[w]]
        yoy = None
        if n > 56 and not np.isnan(s.values[-1]) and not np.isnan(s.values[-53]):
            yoy = float(s.values[-1] / s.values[-53]) if s.values[-53] else None
        return {"available": True, "observation_type": observation_type, "area_id": area_id, "unit": unit, "aggregation": how,
                "weeks_observed": s.n_observed, "weeks_expected": n, "missing_weeks_recent": int(np.isnan(s.values[recent]).sum()),
                "last_week": s.dates[-1].date().isoformat(), "recent_values": [None if np.isnan(x) else round(float(x), 2) for x in s.values[recent]],
                "recent_expected": [None if np.isnan(x) else round(float(x), 2) for x in sc.expected[recent]],
                "recent_z": [None if np.isnan(x) else round(float(x), 2) for x in zr],
                "max_recent_z": None if np.all(np.isnan(zr)) else round(float(np.nanmax(zr)), 2),
                "flagged_recent_weeks": int(flags.sum()), "persistence": _longest_run(flags),
                "ratio_to_expected": None if np.isnan(sc.expected[-1]) or not sc.expected[-1] or np.isnan(s.values[-1]) else round(float(s.values[-1] / sc.expected[-1]), 2),
                "year_over_year_ratio": round(yoy, 2) if yoy else None, "observation_ids": last_ids,
                "source_ids": sorted({str(o.source_id) for o in rows}), "is_synthetic": any(o.is_synthetic for o in rows),
                "quality_flags": sorted({f for o in rows[-30:] for f in (o.quality_flags or [])}), "notes": sc.notes}

    @logged
    def reporting_pattern(self, observation_type: str, area_id: str, end: datetime, weeks: int = 26) -> dict:
        rows = self._base().filter(Obs.observation_type == observation_type, Obs.geographic_area_id == area_id,
                                   Obs.observed_at > end - timedelta(weeks=weeks), Obs.observed_at <= end + timedelta(days=6)).all()
        if not rows:
            return {"available": False}
        delays = [(o.reported_at - o.observed_at).days for o in rows if o.reported_at]
        rows.sort(key=lambda o: o.observed_at)
        half = len(rows) // 2
        early, late = rows[:half], rows[half:]
        def per_week(rs):
            if not rs:
                return 0
            span = max(1, ((rs[-1].observed_at - rs[0].observed_at).days // 7) + 1)
            return len(rs) / span
        tests_early = [o.clinical.test_count for o in early if o.clinical and o.clinical.test_count]
        tests_late = [o.clinical.test_count for o in late[-6:] if o.clinical and o.clinical.test_count]
        test_ratio = (np.mean(tests_late) / np.mean(tests_early)) if tests_early and tests_late else None
        pos_early = [o.clinical.case_count / o.clinical.test_count for o in early if o.clinical and o.clinical.test_count and o.clinical.case_count is not None]
        pos_late = [o.clinical.case_count / o.clinical.test_count for o in late[-6:] if o.clinical and o.clinical.test_count and o.clinical.case_count is not None]
        dates = sorted({o.observed_at.date() for o in rows})
        gaps = [(b - a).days for a, b in zip(dates, dates[1:]) if (b - a).days > 10]
        return {"available": True, "reports": len(rows), "reports_per_week_early": round(per_week(early), 2), "reports_per_week_late": round(per_week(late), 2),
                "median_delay_days": float(np.median(delays)) if delays else None, "max_delay_days": max(delays) if delays else None,
                "test_volume_ratio_recent_vs_baseline": round(float(test_ratio), 2) if test_ratio else None,
                "positivity_baseline": round(float(np.mean(pos_early)), 3) if pos_early else None,
                "positivity_recent": round(float(np.mean(pos_late)), 3) if pos_late else None, "gaps_over_10_days": len(gaps),
                "observation_ids": [str(o.id) for o in rows[-6:]]}

    @logged
    def sites_in(self, area_ids: list[str], include_candidates: bool = False) -> list[dict]:
        q = self.db.query(SurveillanceSite).filter(SurveillanceSite.organization_id == self.org, SurveillanceSite.geographic_area_id.in_(area_ids))
        if not include_candidates:
            q = q.filter(SurveillanceSite.is_candidate.is_(False))
        return [{"id": str(s.id), "code": s.code, "name": s.name, "site_type": s.site_type, "area": s.geographic_area_id,
                 "latitude": s.latitude, "longitude": s.longitude, "is_candidate": s.is_candidate, "cost": s.sampling_cost} for s in q]

    @logged
    def peer_sites_same_type(self, site_id: str | None, observation_type: str, pathogen_id: str | None, end: datetime, radius_km: float = 60) -> list[dict]:
        if not site_id:
            return []
        site = self.db.get(SurveillanceSite, uuid.UUID(site_id))
        if site is None or site.latitude is None:
            return []
        peers = self.db.query(SurveillanceSite).filter(SurveillanceSite.organization_id == self.org, SurveillanceSite.id != site.id,
                                                       SurveillanceSite.site_type == site.site_type, SurveillanceSite.is_candidate.is_(False)).all()
        out = []
        for p in peers:
            if p.latitude is None:
                continue
            d = haversine_km(site.latitude, site.longitude, p.latitude, p.longitude)
            if d <= radius_km:
                st = self.series_stats.__wrapped__(self, observation_type, p.geographic_area_id, pathogen_id, end, site_id=str(p.id))
                out.append({"site_id": str(p.id), "name": p.name, "area": p.geographic_area_id, "distance_km": round(d, 1),
                            "max_recent_z": st.get("max_recent_z"), "persistence": st.get("persistence"),
                            "observation_ids": st.get("observation_ids", [])[-3:], "available": st.get("available")})
        return sorted(out, key=lambda x: x["distance_km"])

    @logged
    def signals_near(self, area_ids: list[str], start: datetime, end: datetime, exclude: list[str] | None = None) -> list[dict]:
        q = self.db.query(SignalDetection).filter(SignalDetection.organization_id == self.org, SignalDetection.geographic_area_id.in_(area_ids),
                                                  SignalDetection.window_end >= start, SignalDetection.window_start <= end,
                                                  SignalDetection.status != "DISMISSED")
        return [{"id": str(s.id), "code": s.code, "observation_type": s.observation_type, "pathogen_id": s.pathogen_id,
                 "area": s.geographic_area_id, "score": round(s.score, 2), "window_start": s.window_start, "window_end": s.window_end,
                 "persistence": s.model_output.get("persistence_weeks"), "source_id": str(s.source_id) if s.source_id else None,
                 "observation_ids": [str(i) for i in (s.observation_ids or [])][-4:], "is_synthetic": s.is_synthetic}
                for s in q if str(s.id) not in (exclude or [])]

    @logged
    def genomic_summary(self, area_ids: list[str], pathogen_id: str | None, end: datetime, weeks: int = 26) -> dict:
        q = self._base().filter(Obs.observation_type == "genomic", Obs.geographic_area_id.in_(area_ids),
                                Obs.observed_at > end - timedelta(weeks=weeks), Obs.observed_at <= end + timedelta(days=6))
        if pathogen_id:
            q = q.filter(Obs.pathogen_id == pathogen_id)
        rows = q.order_by(Obs.observed_at).all()
        if not rows:
            return {"available": False}
        cutoff = end - timedelta(weeks=4)
        base = Counter(o.genomic.lineage for o in rows if o.genomic and o.observed_at <= cutoff and o.genomic.lineage)
        recent = Counter(o.genomic.lineage for o in rows if o.genomic and o.observed_at > cutoff and o.genomic.lineage)
        new_lineages = [l for l in recent if base.get(l, 0) == 0]
        total_recent = sum(recent.values()) or 1
        conflicts = [str(o.id) for o in rows if "GEOGRAPHY_CONFLICT" in (o.quality_flags or [])]
        missing_meta = sum(1 for o in rows if o.genomic and (not o.genomic.lineage or o.latitude is None))
        return {"available": True, "records": len(rows), "baseline_lineages": dict(base), "recent_lineages": dict(recent),
                "new_lineages_recent": new_lineages, "new_lineage_share": round(sum(recent[l] for l in new_lineages) / total_recent, 2),
                "geography_conflict_ids": conflicts, "records_missing_metadata": missing_meta,
                "observation_ids": [str(o.id) for o in rows if o.observed_at > cutoff][-8:], "is_synthetic": any(o.is_synthetic for o in rows)}

    @logged
    def animal_events(self, area_ids: list[str], end: datetime, weeks: int = 12) -> dict:
        rows = self._base().filter(Obs.observation_type == "animal", Obs.geographic_area_id.in_(area_ids),
                                   Obs.observed_at > end - timedelta(weeks=weeks), Obs.observed_at <= end + timedelta(days=6)).all()
        if not rows:
            return {"available": False}
        by_area = defaultdict(float)
        species = Counter()
        for o in rows:
            by_area[o.geographic_area_id] += o.value or 0
            if o.animal and o.animal.species_id:
                species[o.animal.species_id] += 1
        ongoing = [str(o.id) for o in rows if o.animal and o.animal.outbreak_status == "ongoing" and (o.value or 0) > 0]
        return {"available": True, "reports": len(rows), "events_by_area": dict(by_area), "species": dict(species),
                "pathogens": sorted({o.pathogen_id for o in rows if o.pathogen_id}), "ongoing_event_ids": ongoing[-8:]}

    @logged
    def coverage(self, area_ids: list[str]) -> dict:
        sites = self.db.query(SurveillanceSite).filter(SurveillanceSite.organization_id == self.org, SurveillanceSite.geographic_area_id.in_(area_ids)).all()
        by = defaultdict(lambda: defaultdict(int))
        for s in sites:
            by[s.geographic_area_id]["candidate" if s.is_candidate else s.site_type] += 1
        streams = {"wastewater_plant", "hospital", "veterinary", "environmental_station", "laboratory"}
        gaps = {a: sorted(streams - set(k for k in by.get(a, {}) if k != "candidate")) for a in area_ids}
        return {"sites_by_area": {a: dict(v) for a, v in by.items()}, "gaps": {a: g for a, g in gaps.items() if g}}

    @logged
    def observation_exists(self, ids: list[str]) -> dict:
        valid = {str(x) for x in self.db.execute(select(Obs.id).where(Obs.id.in_([uuid.UUID(i) for i in ids]), Obs.organization_id == self.org,
                                                                       Obs.is_retracted.is_(False))).scalars()}
        return {"requested": len(ids), "valid": len(valid), "missing": [i for i in ids if i not in valid]}

    # ---------- the only write tool ----------
    def register_evidence(self, *, evidence_type: str, claim: str, source_label: str, observation_ids: list[str] | None = None,
                          signal_id: str | None = None, source_id=None, source_url: str | None = None, observed_at=None,
                          area_id: str | None = None, classification: str = "CONTEXTUAL", dependency_group: str | None = None,
                          quality_status: str = "OK", is_synthetic: bool = False, payload: dict | None = None) -> str:
        if observation_ids and not is_synthetic:
            is_synthetic = bool(self.db.query(Obs.id).filter(Obs.id.in_([uuid.UUID(i) for i in observation_ids]), Obs.is_synthetic.is_(True)).first())
        existing = self.db.query(func.count()).select_from(EvidenceItem).filter(EvidenceItem.investigation_id == self.investigation_id).scalar() or 0
        code = f"EV-{existing + 1:03d}"
        payload = {k: v for k, v in (payload or {}).items() if k not in HIDDEN_METADATA}
        self.db.add(EvidenceItem(code=code, investigation_id=self.investigation_id, evidence_type=evidence_type, claim=claim, source_label=source_label,
                                 source_id=source_id, observation_ids=[uuid.UUID(i) for i in (observation_ids or [])],
                                 signal_id=uuid.UUID(signal_id) if signal_id else None, source_url=source_url, observed_at=observed_at,
                                 geographic_area_id=area_id, quality_status=quality_status, classification=classification,
                                 dependency_group=dependency_group, is_synthetic=is_synthetic, payload=_json(payload), produced_by=self.current_agent))
        self.db.flush()
        self.calls.append({"tool": "register_evidence", "args": {"code": code, "type": evidence_type}, "status": "ok", "result": claim[:200],
                           "ms": 0, "agent": self.current_agent})
        return code


def _longest_run(flags) -> int:
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0
        best = max(best, cur)
    return best


def _json(d: Any):
    import json

    return json.loads(json.dumps(d, default=str))
