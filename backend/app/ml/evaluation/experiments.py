"""Architecture, sampling and forecasting experiments on the versioned benchmark.

Architectures (identical data and protocol):
  A  statistical rules only (persistence ≥ 2 weeks and robust z ≥ 3.5)
  B  single analyst agent with the trigger context only (no specialists, no verification)
  C  specialised multi-agent investigation (no verification, no adaptive sampling)
  D  full pipeline: specialists + verification + adaptive sampling
  D_no_clinical  D with the clinical source made unavailable (robustness)

Each instance is loaded into a throw-away sandbox organisation, which is deleted afterwards; results keep the
benchmark version and instance ids so they can be regenerated exactly.
"""
from __future__ import annotations

import random
import time
import uuid
from datetime import timedelta

import numpy as np
from sqlalchemy.orm import Session

from app.ml.evaluation.benchmark import instances, series_with_labels
from app.ml.evaluation.metrics import detection_metrics, forecast_metrics
from app.ml.forecasting.models import FORECASTERS, forecast

ARCHITECTURES = ("A", "B", "C", "D", "D_no_clinical")


def _sandbox(db: Session, label: str):
    from app.models import Organization
    from app.services.seed import ensure_sources

    org = Organization(name=f"Research sandbox {label} (temporary)", slug=f"sandbox-{uuid.uuid4().hex[:10]}")
    db.add(org)
    db.flush()
    ensure_sources(db, org)
    db.commit()
    return org


def _drop(db: Session, org) -> None:
    """Delete a sandbox organisation and everything it produced, children before parents."""
    from sqlalchemy import text

    db.rollback()
    params = {"o": org.id}
    for stmt in (
        "DELETE FROM investigations WHERE organization_id = :o",
        "DELETE FROM sampling_plans WHERE organization_id = :o",
        "DELETE FROM signal_detections WHERE organization_id = :o",
        "DELETE FROM surveillance_observations WHERE organization_id = :o",
        "DELETE FROM surveillance_sites WHERE organization_id = :o",
        "DELETE FROM organizations WHERE id = :o",
    ):
        db.execute(text(stmt), params)
    db.commit()


def _signal_label(sig, truth: list[dict]) -> bool:
    for g in truth:
        if not g["label"] or g["district"] != sig.geographic_area_id or sig.observation_type not in g["streams"]:
            continue
        from datetime import date

        a, b = date.fromisoformat(g["start"]) - timedelta(days=7), date.fromisoformat(g["end"]) + timedelta(days=21)
        if sig.window_start.date() <= b and sig.window_end.date() >= a:
            return True
    return False


def run_architecture(db: Session, config: dict) -> dict:
    from app.investigations.service import create_from_signal, run_investigation
    from app.models import AgentFinding, AgentRun, Hypothesis, Investigation, SignalDetection
    from app.services.detection import run_detection
    from app.services.sources import load_synthetic

    n = int(config.get("n_per_category", 1))
    cats = config.get("categories")
    max_sig = int(config.get("max_signals_per_instance", 4))
    archs = config.get("architectures", list(ARCHITECTURES))
    rows = []
    for inst in instances(n_per_category=n, base_seed=int(config.get("seed", 2000))):
        if cats and inst.category not in cats:
            continue
        org = _sandbox(db, inst.instance_id)
        try:
            out = load_synthetic(db, org.id, inst.config)
            run_detection(db, org.id, lookback_weeks=int(config.get("lookback_weeks", 70)))
            sigs = db.query(SignalDetection).filter_by(organization_id=org.id).order_by(SignalDetection.score.desc()).limit(max_sig).all()
            for sig in sigs:
                label = _signal_label(sig, out["ground_truth"])
                pers = (sig.model_output or {}).get("persistence_weeks", 1)
                for arch in archs:
                    t0 = time.perf_counter()
                    if arch == "A":
                        pred = int(pers >= 2 and sig.score >= 3.5)
                        rows.append({"arch": arch, "label": int(label), "pred": pred, "secs": time.perf_counter() - t0, "llm_calls": 0, "tokens": 0,
                                     "findings": 0, "cited_ok": 0, "runs": 0, "runs_ok": 0, "artifact_flagged": 0, "category": inst.category})
                        continue
                    sig.status = "NEW"
                    db.commit()
                    inv = create_from_signal(db, org.id, str(sig.id))
                    db.commit()
                    excl = ("clinical",) if arch == "D_no_clinical" else ()
                    inv = run_investigation(db, inv, use_llm=bool(config.get("use_llm", False)), architecture=arch[0], excluded_streams=excl)
                    hyps = {h.code: h for h in db.query(Hypothesis).filter_by(investigation_id=inv.id)}
                    runs = db.query(AgentRun).filter_by(investigation_id=inv.id).all()
                    finds = db.query(AgentFinding).filter_by(investigation_id=inv.id).all()
                    from app.models import EvidenceItem

                    codes = {e.code for e in db.query(EvidenceItem.code).filter_by(investigation_id=inv.id)}
                    h1 = hyps.get("H1")
                    pred = int(bool(h1 and h1.status == "SUPPORTED"))
                    artifact_flag = int(bool((hyps.get("H4") and hyps["H4"].status == "SUPPORTED") or (h1 and h1.status == "CONTRADICTED")))
                    rows.append({"arch": arch, "label": int(label), "pred": pred, "secs": time.perf_counter() - t0,
                                 "llm_calls": sum(r.llm_calls for r in runs), "tokens": sum(r.tokens for r in runs), "findings": len(finds),
                                 "cited_ok": sum(1 for f in finds if f.evidence_codes and set(f.evidence_codes) <= codes),
                                 "runs": len(runs), "runs_ok": sum(1 for r in runs if r.status == "SUCCEEDED"), "artifact_flagged": artifact_flag,
                                 "category": inst.category})
                    db.query(Investigation).filter_by(id=inv.id).update({"status": "CLOSED"})
                    db.commit()
        finally:
            _drop(db, org)
    results = []
    for arch in archs:
        rs = [r for r in rows if r["arch"] == arch]
        if not rs:
            continue
        y = np.array([r["label"] for r in rs])
        p = np.array([r["pred"] for r in rs])
        m = detection_metrics(y, p)
        negatives = [r for r in rs if r["label"] == 0]
        m.update({
            "signals_evaluated": len(rs), "unsupported_conclusion_rate": round(float(((p == 1) & (y == 0)).sum() / max(1, (p == 1).sum())), 4),
            "evidence_citation_precision": round(sum(r["cited_ok"] for r in rs) / max(1, sum(r["findings"] for r in rs)), 4) if arch != "A" else None,
            "contradiction_detection_rate": round(sum(r["artifact_flagged"] for r in negatives) / max(1, len(negatives)), 4) if arch != "A" else None,
            "task_completion_rate": round(sum(r["runs_ok"] for r in rs) / max(1, sum(r["runs"] for r in rs)), 4) if arch != "A" else 1.0,
            "mean_execution_seconds": round(float(np.mean([r["secs"] for r in rs])), 3), "llm_calls_per_investigation": round(float(np.mean([r["llm_calls"] for r in rs])), 2),
            "tokens_per_investigation": round(float(np.mean([r["tokens"] for r in rs])), 1), "cost_per_investigation_usd": 0.0 if not config.get("use_llm") else None,
        })
        results.append({"model": f"architecture_{arch}", "split": "benchmark", "metrics": m, "confusion": {k: m[k] for k in ("tp", "fp", "fn", "tn")},
                        "extra": {"llm_mode": "offline deterministic summaries" if not config.get("use_llm") else "configured LLM provider"}})
    return {"results": results, "n_rows": len(rows)}


def run_sampling(db: Session, config: dict) -> dict:
    from app.models import SurveillanceSite
    from app.sampling.engine import OptimizationRequest, optimize
    from app.services.detection import run_detection
    from app.services.sources import load_synthetic

    region = ["SYN-D01", "SYN-D02", "SYN-D03", "SYN-D04", "SYN-D05", "SYN-D06"]
    rng = random.Random(int(config.get("seed", 7)))
    opt_gain, rnd_gain, opt_cov, rnd_cov, costs = [], [], [], [], []
    for inst in instances(n_per_category=int(config.get("n_per_category", 1)), base_seed=int(config.get("seed", 3000))):
        if config.get("categories") and inst.category not in config["categories"]:
            continue
        org = _sandbox(db, inst.instance_id)
        try:
            load_synthetic(db, org.id, inst.config)
            run_detection(db, org.id, lookback_weeks=12)
            req = OptimizationRequest(region_area_ids=region, budget=float(config.get("budget", 6)), max_sites=int(config.get("max_sites", 3)))
            res = optimize(db, org.id, req)
            opt_gain.append(res["information_gain"])
            opt_cov.append(res["coverage_gain"])
            costs.append(res["total_cost"])
            cands = db.query(SurveillanceSite).filter_by(organization_id=org.id, is_candidate=True).all()
            gains, covs = [], []
            for _ in range(int(config.get("random_draws", 30))):
                rng.shuffle(cands)
                pick, spent = [], 0.0
                for c in cands:
                    if len(pick) < req.max_sites and spent + c.sampling_cost <= req.budget:
                        pick.append(c)
                        spent += c.sampling_cost
                excl = [str(c.id) for c in cands if c not in pick]
                r2 = optimize(db, org.id, OptimizationRequest(region_area_ids=region, budget=req.budget, max_sites=req.max_sites, excluded_site_ids=excl,
                                                              required_area_ids=list({c.geographic_area_id for c in pick})))
                gains.append(r2["information_gain"])
                covs.append(r2["coverage_gain"])
            rnd_gain.append(float(np.mean(gains)))
            rnd_cov.append(float(np.mean(covs)))
        finally:
            _drop(db, org)
    results = [
        {"model": "info_gain_optimizer", "split": "benchmark", "metrics": {"expected_information_gain": round(float(np.mean(opt_gain)), 4), "coverage_improvement": round(float(np.mean(opt_cov)), 3),
                                                                            "sampling_cost": round(float(np.mean(costs)), 3), "instances": len(opt_gain)}, "confusion": {}, "extra": {}},
        {"model": "random_feasible_selection", "split": "benchmark", "metrics": {"expected_information_gain": round(float(np.mean(rnd_gain)), 4), "coverage_improvement": round(float(np.mean(rnd_cov)), 3),
                                                                                  "instances": len(rnd_gain)}, "confusion": {}, "extra": {"note": "approximate: random sites, valued with the same objective"}},
    ]
    if opt_gain and rnd_gain:
        results[0]["metrics"]["uncertainty_reduction_vs_random"] = round(float(np.mean(opt_gain) - np.mean(rnd_gain)), 4)
    return {"results": results}


def run_forecasting(config: dict) -> dict:
    errs = {m: [] for m in FORECASTERS}
    cov = {m: [] for m in FORECASTERS}
    origins = int(config.get("origins", 8))
    for inst in instances(n_per_category=1, base_seed=int(config.get("seed", 4000))):
        if inst.category not in config.get("categories", ["normal_baseline", "seasonal_variation"]):
            continue
        data = series_with_labels(inst)
        for (_d, s), item in data.items():
            if s not in config.get("streams", ["clinical", "wastewater"]):
                continue
            y = item["values"]
            for o in range(len(y) - origins, len(y)):
                if np.isnan(y[o]):
                    continue
                for m in FORECASTERS:
                    mean, lo, hi = forecast(y[:o], 1, m)
                    errs[m].append(float(y[o] - mean[0]) / max(1.0, float(np.nanmean(y[:o]))))  # scale-free (relative) error
                    cov[m].append(bool(lo[0] <= y[o] <= hi[0]))
    return {"results": [{"model": m, "split": "rolling_origin", "metrics": forecast_metrics(errs[m], cov[m]) | {"error_scale": "relative to series mean"},
                         "confusion": {}, "extra": {}} for m in FORECASTERS]}


_ = series_with_labels
