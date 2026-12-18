"""Dependency-aware Bayesian evidence fusion.

Each piece of evidence contributes a likelihood ratio LR = P(e | H) / P(e | not H). Evidence items that
share an upstream provider (same ``dependency_group``) are NOT treated as independent: within a group
only the strongest LR is used (a conservative choice), discounted by source reliability. Groups combine
additively on the log-odds scale. The result keeps per-group contributions so the UI can show exactly
what moved the estimate.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class EvidenceLR:
    code: str
    likelihood_ratio: float
    dependency_group: str
    reliability: float = 0.8   # 0..1, shrinks LR toward 1
    quality: float = 1.0       # 0..1, from data-quality checks


def z_to_lr(z: float | None, cap: float = 20.0) -> float:
    """Map an anomaly z-score to a likelihood ratio with a capped, monotone logistic curve."""
    if z is None or math.isnan(z):
        return 1.0
    return float(1 + (cap - 1) / (1 + math.exp(-(z - 3.0))))


def fuse(prior: float, evidence: list[EvidenceLR]) -> dict:
    prior = min(max(prior, 1e-4), 1 - 1e-4)
    log_odds = math.log(prior / (1 - prior))
    groups: dict[str, list[EvidenceLR]] = {}
    for e in evidence:
        groups.setdefault(e.dependency_group, []).append(e)
    contributions = []
    for g, items in groups.items():
        def eff(e: EvidenceLR) -> float:
            w = max(0.0, min(1.0, e.reliability * e.quality))
            return math.log(max(e.likelihood_ratio, 1e-6)) * w
        strongest = max(items, key=lambda e: abs(eff(e)))
        delta = eff(strongest)
        log_odds += delta
        contributions.append({"dependency_group": g, "used_evidence": strongest.code, "ignored_as_dependent": [e.code for e in items if e is not strongest],
                              "log_lr": round(delta, 4)})
    posterior = 1 / (1 + math.exp(-log_odds))
    return {"prior": prior, "posterior": posterior, "log_odds": log_odds, "contributions": contributions,
            "independent_groups": len(groups),
            "note": "Posterior is a model-based support estimate for statistical association, not confirmation of an outbreak."}
