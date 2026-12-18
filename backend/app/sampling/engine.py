"""Adaptive sampling: choose registered candidate sites that maximise expected information gain under a budget.

Model
-----
* Each area a has a belief p_a = P(activity elevated). It is computed from active signals with the same
  dependency-aware fusion used by investigations (prior 0.10, strongest signal per source group).
* A sample at site s returns a binary detection with type-specific sensitivity/specificity (documented
  defaults below). The expected information gain is the expected reduction in Shannon entropy (nats)
  of p_a, computed exactly over all outcome combinations for the sites chosen in that area, plus a
  distance-decayed contribution to neighbouring areas.
* Objective: max_S  Σ_a w IG_a(S) + λ·coverage_gain(S)  s.t. Σ cost ≤ B, |S| ≤ K, availability and
  required-coverage constraints. Solved by cost-benefit greedy (with the best-singleton safeguard) or
  by OR-Tools CP-SAT on a separable approximation; the exact set objective is reported for both.
* Only registered candidate sites are ever proposed. LLMs take no part.
"""
from __future__ import annotations

import itertools
import math
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy.orm import Session

from app.ml.fusion.bayes import EvidenceLR, fuse, z_to_lr
from app.models import Alert, DataSource, GeographicArea, SamplingCandidate, SamplingPlan, SignalDetection, SurveillanceSite
from app.services.detection import haversine_km, next_code

ASSAY = {  # (sensitivity, specificity) — assumed defaults, documented as a limitation
    "wastewater_plant": (0.85, 0.90), "environmental_station": (0.70, 0.85), "hospital": (0.80, 0.95),
    "clinic": (0.75, 0.95), "veterinary": (0.75, 0.90), "farm": (0.70, 0.90), "laboratory": (0.80, 0.95),
}
COVERAGE_WEIGHT = 0.10
NEIGHBOUR_DECAY_KM = 30.0
PRIOR = 0.10


@dataclass
class OptimizationRequest:
    region_area_ids: list[str]
    budget: float = 6.0
    max_sites: int = 3
    method: str = "greedy"  # greedy | ortools
    pathogen_id: str | None = None
    investigation_id: str | None = None
    excluded_site_ids: list[str] = field(default_factory=list)
    required_area_ids: list[str] = field(default_factory=list)  # at least one selected site in each
    max_per_area: int = 2
    window_weeks: int = 8


def entropy(p: float) -> float:
    p = min(max(p, 1e-9), 1 - 1e-9)
    return -(p * math.log(p) + (1 - p) * math.log(1 - p))


def expected_posterior_entropy(p: float, tests: list[tuple[float, float]]) -> float:
    """Exact E[H(p | outcomes)] for independent binary tests given the true state."""
    if not tests:
        return entropy(p)
    total = 0.0
    for outcome in itertools.product((0, 1), repeat=len(tests)):
        like_pos = like_neg = 1.0
        for (se, sp), r in zip(tests, outcome):
            like_pos *= se if r else (1 - se)
            like_neg *= (1 - sp) if r else sp
        pr = p * like_pos + (1 - p) * like_neg
        if pr <= 0:
            continue
        total += pr * entropy(p * like_pos / pr)
    return total


def area_beliefs(db: Session, org_id: uuid.UUID, area_ids: list[str], pathogen_id: str | None, weeks: int) -> dict[str, dict]:
    latest = db.query(SignalDetection.window_end).filter(SignalDetection.organization_id == org_id).order_by(SignalDetection.window_end.desc()).first()
    since = (latest[0] - timedelta(weeks=weeks)) if latest else None
    q = db.query(SignalDetection).filter(SignalDetection.organization_id == org_id, SignalDetection.geographic_area_id.in_(area_ids),
                                         SignalDetection.status != "DISMISSED")
    if since:
        q = q.filter(SignalDetection.window_end >= since)
    groups = {s.id: s.dependency_group for s in db.query(DataSource).filter_by(organization_id=org_id)}
    by_area: dict[str, list[EvidenceLR]] = {a: [] for a in area_ids}
    for s in q:
        if pathogen_id and s.pathogen_id not in (pathogen_id, None) and s.observation_type != "animal":
            continue
        pers = (s.model_output or {}).get("persistence_weeks", 1)
        lr = z_to_lr(s.score) if pers >= 2 else 1 + (z_to_lr(s.score) - 1) * 0.3  # transient spikes count for little
        by_area[s.geographic_area_id].append(EvidenceLR(s.code, lr, f"{groups.get(s.source_id)}:{s.observation_type}", 0.85))
    out = {}
    for a, lrs in by_area.items():
        f = fuse(PRIOR, lrs)
        out[a] = {"p": f["posterior"], "entropy": entropy(f["posterior"]), "signals": [l.code for l in lrs]}
    return out


def optimize(db: Session, org_id: uuid.UUID, req: OptimizationRequest) -> dict:
    areas = {a.id: a for a in db.query(GeographicArea).filter(GeographicArea.id.in_(req.region_area_ids))}
    beliefs = area_beliefs(db, org_id, req.region_area_ids, req.pathogen_id, req.window_weeks)
    sites = db.query(SurveillanceSite).filter(SurveillanceSite.organization_id == org_id, SurveillanceSite.geographic_area_id.in_(req.region_area_ids)).all()
    existing_types = {(s.geographic_area_id, s.site_type) for s in sites if not s.is_candidate and s.is_active}
    cands = [s for s in sites if s.is_candidate and s.is_active and str(s.id) not in set(req.excluded_site_ids) and s.latitude is not None]

    def weights(site: SurveillanceSite) -> dict[str, float]:
        w = {}
        for aid, a in areas.items():
            if aid == site.geographic_area_id:
                w[aid] = 1.0
            elif a.latitude is not None:
                d = haversine_km(site.latitude, site.longitude, a.latitude, a.longitude)
                w[aid] = math.exp(-d / NEIGHBOUR_DECAY_KM) * 0.5
        return w

    W = {str(s.id): weights(s) for s in cands}

    def set_value(selected: list[SurveillanceSite]) -> tuple[float, float, dict]:
        ig_total, per_area = 0.0, {}
        for aid, b in beliefs.items():
            tests = []
            for s in selected:
                w = W[str(s.id)].get(aid, 0.0)
                if w <= 0.01:
                    continue
                se, sp = ASSAY.get(s.site_type, (0.75, 0.9))
                # attenuate an off-area test toward uninformative in proportion to its weight
                tests.append((0.5 + (se - 0.5) * w, 0.5 + (sp - 0.5) * w))
            gain = b["entropy"] - expected_posterior_entropy(b["p"], tests[:6])
            per_area[aid] = gain
            ig_total += gain
        cov = sum(1 for s in selected if (s.geographic_area_id, s.site_type) not in existing_types)
        return ig_total, cov, per_area

    def objective(selected):
        ig, cov, _ = set_value(selected)
        return ig + COVERAGE_WEIGHT * cov

    def feasible(selected):
        if sum(s.sampling_cost for s in selected) > req.budget + 1e-9 or len(selected) > req.max_sites:
            return False
        per = {}
        for s in selected:
            per[s.geographic_area_id] = per.get(s.geographic_area_id, 0) + 1
        return all(v <= req.max_per_area for v in per.values())

    singleton = {str(s.id): objective([s]) for s in cands}
    if req.method == "ortools" and cands:
        selected = _ortools(cands, singleton, req)
    else:
        selected = []
        remaining = list(cands)
        # satisfy required areas first
        for aid in req.required_area_ids:
            opts = [s for s in remaining if s.geographic_area_id == aid and feasible(selected + [s])]
            if opts:
                best = max(opts, key=lambda s: (objective(selected + [s]) - objective(selected)) / s.sampling_cost)
                selected.append(best)
                remaining.remove(best)
        while True:
            base = objective(selected)
            opts = [(objective(selected + [s]) - base) / s.sampling_cost for s in remaining if feasible(selected + [s])]
            if not opts:
                break
            best_i = max(range(len(opts)), key=lambda i: opts[i])
            feas = [s for s in remaining if feasible(selected + [s])]
            if opts[best_i] <= 1e-6:
                break
            chosen = feas[best_i]
            selected.append(chosen)
            remaining.remove(chosen)
        best_single = max((s for s in cands if feasible([s])), key=lambda s: singleton[str(s.id)], default=None)
        if best_single and objective([best_single]) > objective(selected) and not req.required_area_ids:
            selected = [best_single]
    unmet = [a for a in req.required_area_ids if not any(s.geographic_area_id == a for s in selected)]
    ig, cov, per_area = set_value(selected)
    # Rank all candidates by marginal value on top of the chosen set (selected first, in selection order).
    ranking = []
    for i, s in enumerate(selected):
        prev = selected[:i]
        marginal = objective(prev + [s]) - objective(prev)
        ranking.append((s, True, marginal))
    for s in sorted([c for c in cands if c not in selected], key=lambda c: -singleton[str(c.id)]):
        ranking.append((s, False, objective(selected + [s]) - objective(selected) if feasible(selected + [s]) else 0.0))
    covered_before = len({a for a, _ in existing_types})
    covered_after = len({a for a, _ in existing_types} | {s.geographic_area_id for s in selected})
    return {"selected": selected, "ranking": ranking, "beliefs": beliefs, "information_gain": ig, "coverage_gain": cov, "per_area_gain": per_area,
            "objective": ig + COVERAGE_WEIGHT * cov, "total_cost": sum(s.sampling_cost for s in selected), "existing_types": existing_types,
            "unmet_required_areas": unmet, "coverage_before": covered_before / max(len(areas), 1),
            "coverage_after": covered_after / max(len(areas), 1), "n_candidates": len(cands), "singleton": singleton, "areas": areas}


def _ortools(cands, singleton, req):
    from ortools.sat.python import cp_model

    m = cp_model.CpModel()
    x = {str(s.id): m.NewBoolVar(str(s.id)) for s in cands}
    m.Add(sum(int(round(s.sampling_cost * 100)) * x[str(s.id)] for s in cands) <= int(round(req.budget * 100)))
    m.Add(sum(x.values()) <= req.max_sites)
    for aid in {s.geographic_area_id for s in cands}:
        m.Add(sum(x[str(s.id)] for s in cands if s.geographic_area_id == aid) <= req.max_per_area)
    for aid in req.required_area_ids:
        opts = [x[str(s.id)] for s in cands if s.geographic_area_id == aid]
        if opts:
            m.Add(sum(opts) >= 1)
    m.Maximize(sum(int(round(singleton[str(s.id)] * 10000)) * x[str(s.id)] for s in cands))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    solver.parameters.num_workers = 1
    st = solver.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return []
    return [s for s in cands if solver.Value(x[str(s.id)])]


def _reason(s, beliefs, areas, existing_types, marginal) -> tuple[str, str]:
    b = beliefs.get(s.geographic_area_id, {"p": PRIOR, "entropy": entropy(PRIOR), "signals": []})
    se, sp = ASSAY.get(s.site_type, (0.75, 0.9))
    area = areas[s.geographic_area_id].name if s.geographic_area_id in areas else s.geographic_area_id
    parts = [f"{area}: current activity belief p={b['p']:.2f} (uncertainty {b['entropy']:.2f} nats"
             + (f", signals {', '.join(b['signals'][:3])})" if b["signals"] else ", no active signals)"),
             f"expected marginal gain {marginal:.3f}"]
    if (s.geographic_area_id, s.site_type) not in existing_types:
        parts.append(f"fills missing {s.site_type.replace('_', ' ')} coverage")
    limitations = (f"Assumed assay sensitivity {se:.2f} / specificity {sp:.2f}; gains are model-based estimates. "
                   + ("Site is simulated. " if s.is_synthetic else "") + "Field feasibility and access are not modelled.")
    return "; ".join(parts) + f"; cost {s.sampling_cost:g}.", limitations


def optimize_and_store(db: Session, org_id: uuid.UUID, req: OptimizationRequest, created_by=None) -> SamplingPlan:
    res = optimize(db, org_id, req)
    alternatives = []
    for label, budget in (("half_budget", req.budget / 2), ("one_and_half_budget", req.budget * 1.5)):
        alt = optimize(db, org_id, OptimizationRequest(**{**req.__dict__, "budget": budget}))
        alternatives.append({"label": label, "budget": budget, "sites": [s.code for s in alt["selected"]], "information_gain": round(alt["information_gain"], 4),
                             "cost": alt["total_cost"]})
    other = optimize(db, org_id, OptimizationRequest(**{**req.__dict__, "method": "ortools" if req.method == "greedy" else "greedy"}))
    alternatives.append({"label": f"method_{other and ('ortools' if req.method == 'greedy' else 'greedy')}", "budget": req.budget,
                         "sites": [s.code for s in other["selected"]], "information_gain": round(other["information_gain"], 4), "cost": other["total_cost"]})
    plan = SamplingPlan(code=next_code(db, "SMP", SamplingPlan, org_id), organization_id=org_id,
                        investigation_id=uuid.UUID(req.investigation_id) if req.investigation_id else None,
                        region_id=req.region_area_ids[0] if req.region_area_ids else None, pathogen_id=req.pathogen_id, method=req.method,
                        budget=req.budget, max_sites=req.max_sites,
                        constraints={"excluded_site_ids": req.excluded_site_ids, "required_area_ids": req.required_area_ids, "max_per_area": req.max_per_area,
                                     "region_area_ids": req.region_area_ids, "unmet_required_areas": res["unmet_required_areas"]},
                        status="PENDING_APPROVAL", total_cost=res["total_cost"], total_information_gain=res["information_gain"],
                        coverage_before=res["coverage_before"], coverage_after=res["coverage_after"], created_by=created_by,
                        is_synthetic=any(s.is_synthetic for s in res["selected"]),
                        diagnostics={"objective": res["objective"], "coverage_gain": res["coverage_gain"], "n_candidates": res["n_candidates"],
                                     "beliefs": {a: {"p": round(b["p"], 4), "entropy": round(b["entropy"], 4), "signals": b["signals"]} for a, b in res["beliefs"].items()},
                                     "per_area_gain": {a: round(g, 4) for a, g in res["per_area_gain"].items()}, "alternatives": alternatives,
                                     "assay_assumptions": ASSAY, "coverage_weight": COVERAGE_WEIGHT, "neighbour_decay_km": NEIGHBOUR_DECAY_KM,
                                     "constraints_satisfied": not res["unmet_required_areas"]})
    db.add(plan)
    db.flush()
    for rank, (s, selected, marginal) in enumerate(res["ranking"], start=1):
        reason, limits = _reason(s, res["beliefs"], res["areas"], res["existing_types"], marginal)
        b = res["beliefs"].get(s.geographic_area_id, {"entropy": entropy(PRIOR)})
        db.add(SamplingCandidate(plan_id=plan.id, site_id=s.id, rank=rank, selected=selected, expected_information_gain=res["singleton"][str(s.id)],
                                 marginal_information_gain=marginal, current_uncertainty=b["entropy"], cost=s.sampling_cost,
                                 coverage_gain=0.0 if (s.geographic_area_id, s.site_type) in res["existing_types"] else 1.0,
                                 existing_coverage=sum(1 for a, _ in res["existing_types"] if a == s.geographic_area_id), reason=reason, limitations=limits))
    db.add(Alert(organization_id=org_id, alert_type="sampling_recommendation", severity="info",
                 title=f"Sampling plan {plan.code} awaiting approval", body=f"{len(res['selected'])} site(s), cost {res['total_cost']:g}, expected gain {res['information_gain']:.2f} nats.",
                 entity_type="sampling_plan", entity_id=str(plan.id)))
    db.flush()
    db.refresh(plan)
    return plan
