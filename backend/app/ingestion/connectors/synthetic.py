"""Synthetic multi-source scenario generator with ground-truth labels.

Every record is ``is_synthetic=True`` and ``data_origin="SIMULATED"`` and lives in the fictional
"Synthetic Demonstration Region". Output is deterministic for a given seed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

import numpy as np

from app.schemas.observation import CanonicalRecord, SiteRef
from app.services.reference_data import SYNTHETIC_DISTRICTS

SCENARIO_TYPES = [
    "normal_seasonal", "isolated_environmental_anomaly", "clinical_trend", "animal_incident", "multi_source_correlated",
    "environmental_false_positive", "missing_periods", "delayed_reporting", "sensor_error", "conflicting_geography",
]
STREAMS = ("wastewater", "clinical", "animal", "environmental", "genomic")
NEIGHBOURS = {"SYN-D01": ["SYN-D02", "SYN-D03", "SYN-D06"], "SYN-D02": ["SYN-D01", "SYN-D04", "SYN-D06"],
              "SYN-D03": ["SYN-D01", "SYN-D04", "SYN-D05"], "SYN-D04": ["SYN-D02", "SYN-D03", "SYN-D05"],
              "SYN-D05": ["SYN-D03", "SYN-D04"], "SYN-D06": ["SYN-D01", "SYN-D02"]}
# Deliberate coverage gaps: no environmental station in D03/D06, no wastewater plant in D05.
MISSING_SITES = {("SYN-D03", "environmental"), ("SYN-D06", "environmental"), ("SYN-D05", "wastewater")}
SITE_TYPES = {"wastewater": "wastewater_plant", "clinical": "hospital", "animal": "veterinary", "environmental": "environmental_station",
              "genomic": "laboratory"}
OFFSETS = {"wastewater": (0.03, -0.02), "clinical": (-0.02, 0.02), "animal": (0.05, 0.06), "environmental": (-0.05, -0.04), "genomic": (0.0, 0.035)}


@dataclass
class ScenarioEvent:
    scenario: str
    district: str
    streams: list[str]
    start_week: int
    duration: int
    magnitude: float = 2.5
    lag: dict[str, int] = field(default_factory=dict)
    label: bool = True  # False for injected artefacts that should NOT be considered real activity
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScenarioConfig:
    name: str = "demo_one_health"
    pathogen: str = "influenza-a"
    animal_pathogen: str | None = "influenza-a-h5n1"
    start_date: date | None = None
    weeks: int = 104
    baseline_incidence: float = 12.0  # weekly clinical cases per 100k at seasonal mean
    seasonal_amplitude: float = 0.45
    seasonal_peak_week: int = 2
    noise: float = 0.15
    reporting_delay_days: int = 3
    seed: int = 42
    districts: list[str] = field(default_factory=lambda: [d[0] for d in SYNTHETIC_DISTRICTS])
    events: list[ScenarioEvent] = field(default_factory=list)


@dataclass
class ScenarioOutput:
    config: ScenarioConfig
    sites: list[SiteRef]
    candidate_sites: list[dict[str, Any]]
    records: list[CanonicalRecord]
    ground_truth: list[dict[str, Any]]


def default_demo_events(weeks: int) -> list[ScenarioEvent]:
    w = weeks
    return [
        ScenarioEvent("multi_source_correlated", "SYN-D02", ["wastewater", "clinical", "genomic"], w - 7, 7, 3.0,
                      lag={"wastewater": 0, "clinical": 1, "genomic": 2}, params={"spread_to": ["SYN-D04"], "spread_factor": 0.55, "spread_lag": 1}),
        ScenarioEvent("animal_incident", "SYN-D04", ["animal"], w - 9, 5, 4.0, params={"species": "poultry"}),
        ScenarioEvent("environmental_false_positive", "SYN-D05", ["environmental"], w - 4, 1, 6.0, label=False),
        ScenarioEvent("missing_periods", "SYN-D06", ["clinical"], w - 30, 6, label=False),
        ScenarioEvent("delayed_reporting", "SYN-D03", ["clinical"], 0, w, label=False, params={"delay_days": 14}),
        ScenarioEvent("sensor_error", "SYN-D01", ["wastewater"], w - 40, 1, 40.0, label=False),
        ScenarioEvent("conflicting_geography", "SYN-D02", ["genomic"], w - 5, 3, label=False, params={"claimed_district": "SYN-D06"}),
        ScenarioEvent("isolated_environmental_anomaly", "SYN-D01", ["environmental"], w - 20, 3, 3.0),
        ScenarioEvent("clinical_trend", "SYN-D03", ["clinical"], w - 60, 8, 1.8),
    ]


def _week_end(start: date, k: int) -> datetime:
    d = start + timedelta(weeks=int(k))
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _district(did: str):
    return next(d for d in SYNTHETIC_DISTRICTS if d[0] == did)


def build_sites(districts: list[str]) -> tuple[list[SiteRef], list[dict[str, Any]]]:
    sites, candidates = [], []
    for did in districts:
        _, name, lat, lon, pop = _district(did)
        short = name.split(" (")[0].replace("District ", "")
        for stream in STREAMS:
            if (did, stream) in MISSING_SITES:
                continue
            dlat, dlon = OFFSETS[stream]
            sites.append(SiteRef(code=f"syn:{did}:{stream}", name=f"{short} {stream.replace('_', ' ')} site (simulated)",
                                 site_type=SITE_TYPES[stream], latitude=round(lat + dlat, 4), longitude=round(lon + dlon, 4),
                                 population_served=int(pop * (0.6 if stream == "wastewater" else 1.0)), geographic_area_id=did))
        # Registered-but-unsampled candidate sites for the sampling optimiser.
        for j, (kind, dlat, dlon, cost) in enumerate([("wastewater_plant", 0.09, 0.08, 3.0), ("environmental_station", -0.08, 0.1, 1.5),
                                                       ("hospital", 0.1, -0.09, 2.0)]):
            candidates.append({"code": f"syn:{did}:candidate:{j + 1}", "name": f"{short} candidate {kind.replace('_', ' ')} (simulated)",
                               "site_type": kind, "latitude": round(lat + dlat, 4), "longitude": round(lon + dlon, 4),
                               "geographic_area_id": did, "sampling_cost": cost, "capacity_per_week": 2 if kind != "hospital" else 1,
                               "population_served": int(pop * 0.25)})
    return sites, candidates


def generate(config: ScenarioConfig | None = None) -> ScenarioOutput:
    cfg = config or ScenarioConfig()
    if not cfg.events and cfg.name == "demo_one_health":
        cfg.events = default_demo_events(cfg.weeks)
    rng = np.random.default_rng(cfg.seed)
    if cfg.start_date is None:
        today = date.today()
        last_sat = today - timedelta(days=(today.weekday() - 5) % 7)
        cfg.start_date = last_sat - timedelta(weeks=cfg.weeks - 1)
    sites, candidates = build_sites(cfg.districts)
    site_by = {(s.geographic_area_id, s.code.split(":")[-1]): s for s in sites}
    W = cfg.weeks
    weeks = np.arange(W)
    # Seasonal multiplier keyed on calendar week of year.
    woy = np.array([_week_end(cfg.start_date, k).isocalendar().week for k in weeks])
    season = 1 + cfg.seasonal_amplitude * np.cos(2 * math.pi * (woy - cfg.seasonal_peak_week) / 52)

    # multiplicative effect per (district, stream, week)
    effect = {(d, s): np.ones(W) for d in cfg.districts for s in STREAMS}
    drop: dict[tuple[str, str], set[int]] = {}
    spike: dict[tuple[str, str], dict[int, float]] = {}
    delay: dict[tuple[str, str], int] = {}
    conflict: dict[tuple[str, str], tuple[set[int], str]] = {}
    truth: list[dict[str, Any]] = []

    def ramp(start: int, duration: int, mag: float) -> np.ndarray:
        out = np.ones(W)
        for k in range(duration + 3):
            t = start + k
            if 0 <= t < W:
                # rise, plateau, decay
                frac = min(1.0, (k + 1) / max(2, duration // 2)) if k < duration else max(0.0, 1 - (k - duration + 1) / 3)
                out[t] = 1 + (mag - 1) * frac
        return out

    for ev in cfg.events:
        targets = [(ev.district, 1.0, 0)]
        for nd in ev.params.get("spread_to", []):
            targets.append((nd, ev.params.get("spread_factor", 0.5), ev.params.get("spread_lag", 1)))
        for d, factor, extra_lag in targets:
            if d not in cfg.districts:
                continue
            for s in ev.streams:
                start = ev.start_week + ev.lag.get(s, 0) + extra_lag
                if ev.scenario in ("multi_source_correlated", "clinical_trend", "animal_incident", "isolated_environmental_anomaly"):
                    effect[(d, s)] *= ramp(start, ev.duration, 1 + (ev.magnitude - 1) * factor)
                elif ev.scenario in ("environmental_false_positive", "sensor_error"):
                    spike.setdefault((d, s), {})[start] = ev.magnitude
                elif ev.scenario == "missing_periods":
                    drop.setdefault((d, s), set()).update(range(start, min(W, start + ev.duration)))
                elif ev.scenario == "delayed_reporting":
                    delay[(d, s)] = ev.params.get("delay_days", 14)
                elif ev.scenario == "conflicting_geography":
                    conflict[(d, s)] = (set(range(start, min(W, start + ev.duration))), ev.params["claimed_district"])
            truth.append({"scenario": ev.scenario, "district": d, "streams": ev.streams, "label": ev.label,
                          "start": _week_end(cfg.start_date, max(0, ev.start_week + extra_lag)).date().isoformat(),
                          "end": _week_end(cfg.start_date, min(W - 1, ev.start_week + extra_lag + ev.duration - 1)).date().isoformat(),
                          "start_week": ev.start_week + extra_lag, "duration": ev.duration, "magnitude": ev.magnitude * factor if factor != 1 else ev.magnitude})

    records: list[CanonicalRecord] = []
    lineages = ["clade-A1", "clade-A2", "clade-B1"]
    for d in cfg.districts:
        _, dname, dlat, dlon, pop = _district(d)
        for s in STREAMS:
            site = site_by.get((d, s))
            if site is None:
                continue
            for k in weeks:
                if k in drop.get((d, s), set()):
                    continue
                obs = _week_end(cfg.start_date, int(k))
                mult = season[k] * effect[(d, s)][k]
                noise = float(rng.lognormal(0, cfg.noise))
                flags: list[str] = []
                meta: dict[str, Any] = {"scenario": cfg.name, "seed": cfg.seed, "week_index": int(k)}
                detail: dict[str, Any] = {}
                lat, lon = site.latitude, site.longitude
                pathogen = cfg.pathogen
                if s == "clinical":
                    lam = cfg.baseline_incidence * pop / 100_000 * mult
                    cases = int(rng.poisson(lam * noise))
                    # Testing volume follows the seasonal baseline, not the event, so positivity carries signal.
                    tests = int(max(cases, rng.poisson(cfg.baseline_incidence * pop / 100_000 * season[k] * 8)))
                    value, unit = float(cases), "cases"
                    detail = {"case_count": cases, "test_count": tests, "facility_type": "sentinel_hospital"}
                elif s == "wastewater":
                    value = float(2.0e4 * cfg.baseline_incidence * mult * noise)
                    unit = "copies/l"
                    detail = {"sample_type": "raw_influent_24h_composite", "normalization_method": "none", "concentration": value}
                elif s == "environmental":
                    value = float(1.5e3 * (0.6 + 0.4 * season[k]) * effect[(d, s)][k] * noise)
                    unit = "copies/l"
                    detail = {"matrix": "surface_water", "method": "RT-qPCR"}
                elif s == "animal":
                    pathogen = cfg.animal_pathogen or cfg.pathogen
                    base = 0.6 * (effect[(d, s)][k] ** 1.6)
                    value = float(rng.poisson(base * noise))
                    unit = "outbreaks"
                    detail = {"species_id": "poultry", "outbreak_status": "resolved" if value == 0 else "ongoing", "cases": int(value * 40),
                              "official_report_id": f"SIM-{d}-{k:03d}"}
                else:  # genomic
                    n = int(rng.poisson(4 * mult))
                    value, unit = float(n), "sequences"
                    shift = effect[(d, "genomic")][k] > 1.3
                    lin = lineages[2] if shift else lineages[int(rng.integers(0, 2))]
                    detail = {"accession": f"SIMACC{d[-2:]}{k:04d}", "lineage": lin, "snp_cluster": f"SIMCL-{lin}",
                              "amr_genotypes": [], "isolation_source": "clinical respiratory specimen (aggregated)"}
                    meta["lineage_share_new"] = 0.7 if shift else 0.05
                    if (d, s) in conflict and k in conflict[(d, s)][0]:
                        cd = _district(conflict[(d, s)][1])
                        lat, lon = cd[2], cd[3]
                        flags.append("GEOGRAPHY_CONFLICT")
                        meta["claimed_district"] = conflict[(d, s)][1]
                sp = spike.get((d, s), {}).get(int(k))
                if sp:
                    value *= sp
                    meta["injected_artifact"] = "sensor_error" if sp >= 20 else "transient_spike"
                rdelay = delay.get((d, s), cfg.reporting_delay_days)
                records.append(CanonicalRecord(
                    observation_type=s, pathogen_id=pathogen, source_record_id=f"syn:{cfg.name}:{cfg.seed}:{d}:{s}:{k}",
                    observed_at=obs, reported_at=obs + timedelta(days=rdelay), geography_id=d, latitude=lat, longitude=lon,
                    value=round(value, 3), unit=unit, population_denominator=float(pop), metadata=meta, quality_flags=flags,
                    is_synthetic=True, data_origin="SIMULATED", provenance_url=None, site=site, detail=detail,
                ))
    return ScenarioOutput(config=cfg, sites=sites, candidate_sites=candidates, records=records, ground_truth=truth)
