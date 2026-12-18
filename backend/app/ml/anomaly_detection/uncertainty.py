"""Uncertainty breakdown for a signal: separate components, never collapsed into one score."""
from __future__ import annotations

import numpy as np


def breakdown(*, z_peak: float, votes_peak: int, n_methods: int, values_window: np.ndarray, history_observed: int,
              quality_flags: set[str], source_reliability: float, coordinate_precision: str, persistence_weeks: int,
              notes: list[str]) -> dict:
    missing_frac = float(np.mean(np.isnan(values_window))) if len(values_window) else 1.0
    q_penalty = 0.15 * len(quality_flags & {"UNEXPECTED_UNIT", "SERIES_HAS_GAPS", "EXTREME_VALUE", "GEOGRAPHY_CONFLICT", "INVALID_COORDINATES"})
    geo = {"exact": ("low", "Site coordinates are exact."),
           "county_centroid": ("medium", "Location is a county centroid."),
           "state_centroid": ("high", "Location is a state centroid; sub-state placement is unknown.")}.get(coordinate_precision, ("high", "Location precision unknown."))
    agreement = votes_peak / max(n_methods, 1)

    def level(x: float, lo: float, hi: float, invert: bool = False) -> str:
        if invert:
            x = -x
            lo, hi = -hi, -lo
        return "low" if x < lo else ("high" if x > hi else "medium")

    return {
        "anomaly_strength": {"value": round(float(z_peak), 2), "unit": "robust z (seasonally adjusted)",
                             "level": "strong" if z_peak >= 5 else ("moderate" if z_peak >= 3.5 else "weak"),
                             "explanation": f"Peak value is {z_peak:.1f} robust standard deviations above the seasonal expectation."},
        "data_quality": {"value": round(max(0.0, 1 - missing_frac - q_penalty), 2), "missing_fraction_in_window": round(missing_frac, 2),
                         "flags": sorted(quality_flags), "level": level(missing_frac + q_penalty, 0.1, 0.3),
                         "explanation": "Share of expected weekly reports present, penalised for quality flags."},
        "model_uncertainty": {"value": round(1 - agreement, 2), "detector_agreement": f"{votes_peak}/{n_methods}",
                              "level": level(1 - agreement, 0.35, 0.65), "notes": notes,
                              "explanation": "Lower when more independent detectors agree."},
        "source_reliability": {"value": round(source_reliability, 2), "level": level(1 - source_reliability, 0.2, 0.4),
                               "explanation": "Configured reliability of the reporting source."},
        "geographic_uncertainty": {"level": geo[0], "coordinate_precision": coordinate_precision, "explanation": geo[1]},
        "evidence_completeness": {"history_weeks": int(history_observed), "persistence_weeks": int(persistence_weeks),
                                  "level": "high" if history_observed >= 52 and persistence_weeks >= 2 else ("low" if history_observed < 20 or persistence_weeks < 2 else "medium"),
                                  "explanation": ("Single-week excursion; transient artefacts are common." if persistence_weeks < 2
                                                  else f"Elevated for {persistence_weeks} consecutive weeks with {history_observed} weeks of history.")},
    }
