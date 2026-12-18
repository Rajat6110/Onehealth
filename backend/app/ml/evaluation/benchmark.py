"""Versioned synthetic benchmark with ground-truth labels.

A benchmark is a deterministic list of scenario instances. Each instance is produced by the synthetic
generator with a fixed seed and event list, so ``(BENCHMARK_VERSION, instance_id)`` fully reproduces it.
Labels are weekly per (district, stream): 1 inside the window of a *real* event (label=True), 0 elsewhere,
including injected artefacts (false positives, sensor errors) which detectors should NOT flag.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from app.ingestion.connectors.synthetic import ScenarioConfig, ScenarioEvent, generate

BENCHMARK_VERSION = "ohs-bench-1.0"
STREAMS = ("wastewater", "clinical", "animal", "environmental", "genomic")


@dataclass
class Instance:
    instance_id: str
    category: str
    config: ScenarioConfig


ALL_DISTRICTS = ["SYN-D01", "SYN-D02", "SYN-D03", "SYN-D04", "SYN-D05", "SYN-D06"]


def _events(category: str, w: int, rng: np.random.Generator) -> list[ScenarioEvent]:
    """Events for one instance. A second, independent real event is added at another time and place so that
    both the chronological train/test split and the geographic hold-out contain positives."""
    base = _events_one(category, w, rng)
    if category not in ("normal_baseline", "seasonal_variation", "false_correlation"):
        base += _events_one(category, w, rng)
    return base


def _events_one(category: str, w: int, rng: np.random.Generator) -> list[ScenarioEvent]:
    d = ALL_DISTRICTS[int(rng.integers(0, 6))]
    start = int(rng.integers(40, w - 8))
    if category == "normal_baseline":
        return []
    if category == "seasonal_variation":
        return []  # handled by a stronger seasonal amplitude; no events
    if category == "single_source_anomaly":
        stream = ["wastewater", "clinical", "environmental"][int(rng.integers(0, 3))]
        return [ScenarioEvent("isolated_environmental_anomaly" if stream == "environmental" else "clinical_trend", d, [stream], start, 5, float(rng.uniform(2.2, 3.2)))]
    if category == "multi_source_correlated":
        return [ScenarioEvent("multi_source_correlated", d, ["wastewater", "clinical", "genomic"], start, 6, float(rng.uniform(2.3, 3.2)),
                              lag={"wastewater": 0, "clinical": 1, "genomic": 2}, params={"spread_to": [], "spread_factor": 0.5})]
    if category == "missing_data":
        return [ScenarioEvent("multi_source_correlated", d, ["wastewater", "clinical"], start, 6, 2.6, lag={"clinical": 1}),
                ScenarioEvent("missing_periods", d, ["wastewater"], start - 2, 4, label=False)]
    if category == "delayed_reporting":
        return [ScenarioEvent("multi_source_correlated", d, ["wastewater", "clinical"], start, 6, 2.6, lag={"clinical": 1}),
                ScenarioEvent("delayed_reporting", d, ["clinical"], 0, w, label=False, params={"delay_days": 21})]
    if category == "false_correlation":
        # Two unrelated one-week artefacts in neighbouring districts in the same week: should not be read as one event.
        return [ScenarioEvent("environmental_false_positive", "SYN-D01", ["environmental"], start, 1, 6.0, label=False),
                ScenarioEvent("sensor_error", "SYN-D02", ["wastewater"], start, 1, 25.0, label=False)]
    if category == "geographic_confounding":
        # Real activity only in the neighbour; the focal district stays quiet.
        nb = {"SYN-D01": "SYN-D02", "SYN-D02": "SYN-D04", "SYN-D03": "SYN-D04", "SYN-D04": "SYN-D02", "SYN-D05": "SYN-D04", "SYN-D06": "SYN-D01"}[d]
        return [ScenarioEvent("multi_source_correlated", nb, ["wastewater", "clinical"], start, 6, 2.8, lag={"clinical": 1}),
                ScenarioEvent("environmental_false_positive", d if d not in ("SYN-D03", "SYN-D06") else "SYN-D01", ["environmental"], start + 1, 1, 5.0, label=False)]
    raise ValueError(category)


CATEGORIES = ("normal_baseline", "single_source_anomaly", "multi_source_correlated", "seasonal_variation", "missing_data", "delayed_reporting",
              "false_correlation", "geographic_confounding")


def instances(n_per_category: int = 2, weeks: int = 104, base_seed: int = 1000) -> list[Instance]:
    out = []
    for ci, cat in enumerate(CATEGORIES):
        for k in range(n_per_category):
            seed = base_seed + ci * 100 + k
            rng = np.random.default_rng(seed)
            cfg = ScenarioConfig(name=f"bench-{cat}", weeks=weeks, seed=seed, events=_events(cat, weeks, rng),
                                 seasonal_amplitude=0.75 if cat == "seasonal_variation" else 0.45)
            out.append(Instance(f"{BENCHMARK_VERSION}:{cat}:{k}", cat, cfg))
    return out


def series_with_labels(inst: Instance) -> dict:
    """Return {(district, stream): {"values": array, "labels": array, "events": [(s, e)]}} for one instance."""
    out = generate(inst.config)
    cfg = out.config
    W = cfg.weeks
    vals: dict = defaultdict(lambda: np.full(W, np.nan))
    for r in out.records:
        k = int(r.metadata["week_index"])
        vals[(r.geography_id, r.observation_type)][k] = r.value if r.value is not None else np.nan
    labels = {k: np.zeros(W, dtype=int) for k in vals}
    events: dict = defaultdict(list)
    for g in out.ground_truth:
        if not g["label"]:
            continue
        for s in g["streams"]:
            key = (g["district"], s)
            if key not in labels:
                continue
            lag = 0
            for ev in cfg.events:
                if ev.district == g["district"] and ev.scenario == g["scenario"]:
                    lag = ev.lag.get(s, 0)
            a, b = g["start_week"] + lag, min(W - 1, g["start_week"] + lag + g["duration"] - 1)
            labels[key][a:b + 1] = 1
            events[key].append((a, b))
    return {k: {"values": vals[k], "labels": labels[k], "events": events.get(k, [])} for k in vals}
