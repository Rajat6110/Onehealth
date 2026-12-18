"""Detection experiment: compare detectors on the benchmark with chronological and geographic hold-outs.

Rules that prevent leakage:
* All detectors are online (scores at week t use data < t).
* Thresholds / supervised models are fitted on the TRAIN split only (weeks before the split point, and
  for the geographic hold-out, districts not held out). The test split is never used for tuning.
"""
from __future__ import annotations

import numpy as np

from app.ml.anomaly_detection.detectors import DetectorConfig, score_series
from app.ml.evaluation.benchmark import instances, series_with_labels
from app.ml.evaluation.metrics import brier, detection_metrics, ece, lead_times

MODELS = ("seasonal_baseline", "robust_z", "ewma", "cusum", "isolation_forest", "ensemble", "xgboost", "bayesian_multisource", "graph_neighbour")
NEIGHBOURS = {"SYN-D01": ["SYN-D02", "SYN-D03", "SYN-D06"], "SYN-D02": ["SYN-D01", "SYN-D04", "SYN-D06"], "SYN-D03": ["SYN-D01", "SYN-D04", "SYN-D05"],
              "SYN-D04": ["SYN-D02", "SYN-D03", "SYN-D05"], "SYN-D05": ["SYN-D03", "SYN-D04"], "SYN-D06": ["SYN-D01", "SYN-D02"]}


def _seasonal_baseline_score(y: np.ndarray, start: int) -> np.ndarray:
    """Seasonal naive: log-ratio of this week vs mean of the same week ±1 one year earlier, standardised on past ratios."""
    import warnings

    ly = np.log1p(np.clip(y, 0, None))
    n = len(y)
    ratio = np.full(n, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for t in range(53, n):
            ref = ly[t - 53:t - 50]
            if not np.all(np.isnan(ref)) and not np.isnan(ly[t]):
                ratio[t] = ly[t] - np.nanmean(ref)
    out = np.full(n, np.nan)
    for t in range(max(start, 55), n):
        past = ratio[53:t]
        past = past[~np.isnan(past)]
        sd = float(np.std(past)) if len(past) > 5 else 0.5
        if not np.isnan(ratio[t]):
            out[t] = ratio[t] / max(sd, 0.05)
    return out


def _features(sc) -> np.ndarray:
    m = sc.method_scores
    return np.column_stack([np.nan_to_num(sc.z), np.nan_to_num(m["ewma"]), np.nan_to_num(m["cusum"]), np.nan_to_num(m["changepoint"]),
                            np.nan_to_num(np.concatenate([[0], np.diff(np.nan_to_num(sc.z))]))])


def run(config: dict) -> dict:
    n = int(config.get("n_per_category", 2))
    split = float(config.get("chronological_split", 0.7))
    holdout = set(config.get("geographic_holdout", ["SYN-D05", "SYN-D06"]))
    start = int(config.get("eval_start", 30))
    rows = []  # one row per (instance, district, stream, week)
    for inst in instances(n_per_category=n, base_seed=int(config.get("seed", 1000))):
        data = series_with_labels(inst)
        district_z: dict = {}
        cache = {}
        for (d, s), item in data.items():
            y = item["values"]
            sc = score_series(y, DetectorConfig(use_isolation_forest=True), start=start)
            cache[(d, s)] = (sc, _seasonal_baseline_score(y, start))
            district_z.setdefault(d, []).append(np.nan_to_num(sc.z))
        for (d, s), item in data.items():
            sc, sb = cache[(d, s)]
            W = len(item["values"])
            # multi-source evidence in the same district (excluding this stream) and neighbour maximum (graph feature)
            others = [np.nan_to_num(cache[(d, s2)][0].z) for (d2, s2) in data if d2 == d and s2 != s]
            other_max = np.max(others, axis=0) if others else np.zeros(W)
            neigh = [np.nan_to_num(cache[(nd, s)][0].z) for nd in NEIGHBOURS.get(d, []) if (nd, s) in cache]
            neigh_max = np.max(neigh, axis=0) if neigh else np.zeros(W)
            feats = _features(sc)
            for t in range(start, W):
                rows.append({"inst": inst.instance_id, "cat": inst.category, "d": d, "s": s, "t": t, "W": W, "y": int(item["labels"][t]),
                             "z": sc.z[t], "sb": sb[t], "ewma": sc.method_scores["ewma"][t], "cusum": sc.method_scores["cusum"][t],
                             "iso": sc.method_scores["isolation_forest"][t], "iso_flag": bool(sc.method_flags["isolation_forest"][t]),
                             "ens": bool(sc.flags[t]), "votes": int(sc.votes[t]), "other": other_max[t], "neigh": neigh_max[t], "feats": feats[t],
                             "events": item["events"]})
    rows_arr = rows
    is_train = np.array([(r["t"] < int(r["W"] * split)) and r["d"] not in holdout for r in rows_arr])
    is_test_chrono = np.array([(r["t"] >= int(r["W"] * split)) and r["d"] not in holdout for r in rows_arr])
    is_test_geo = np.array([r["d"] in holdout for r in rows_arr])
    y = np.array([r["y"] for r in rows_arr])

    def col(k):
        return np.array([np.nan if r[k] is None else r[k] for r in rows_arr], dtype=float)

    raw_scores = {"seasonal_baseline": col("sb"), "robust_z": col("z"), "ewma": col("ewma"), "cusum": col("cusum"), "isolation_forest": col("iso")}
    # Bayesian multi-source: posterior log-odds combining own and other-stream z via capped LRs (no tuning)
    from app.ml.fusion.bayes import z_to_lr

    own = col("z")
    other = col("other")
    bayes = np.array([np.log(z_to_lr(a) if not np.isnan(a) else 1.0) + 0.6 * np.log(z_to_lr(b)) for a, b in zip(own, other)])
    raw_scores["bayesian_multisource"] = bayes
    raw_scores["graph_neighbour"] = np.nan_to_num(own) + 0.35 * np.clip(col("neigh"), 0, None)

    def tune_threshold(score: np.ndarray) -> float:
        cand = np.nanpercentile(score[is_train], np.linspace(50, 99.5, 60))
        best, best_f1 = cand[-1], -1
        for c in cand:
            m = detection_metrics(y[is_train], (np.nan_to_num(score[is_train], nan=-1e9) > c).astype(int))
            if m["f1"] > best_f1:
                best, best_f1 = c, m["f1"]
        return float(best)

    preds, scores_out, thresholds = {}, {}, {}
    for name, sc in raw_scores.items():
        thr = tune_threshold(sc)
        thresholds[name] = thr
        preds[name] = (np.nan_to_num(sc, nan=-1e9) > thr).astype(int)
        scores_out[name] = sc
    preds["ensemble"] = np.array([int(r["ens"]) for r in rows_arr])
    scores_out["ensemble"] = np.array([r["votes"] + np.nan_to_num(r["z"]) / 10 for r in rows_arr])
    thresholds["ensemble"] = "fixed rule (>=2 detectors and z>2)"
    # Supervised XGBoost on detector features, trained on TRAIN only
    from xgboost import XGBClassifier

    X = np.array([np.concatenate([r["feats"], [np.nan_to_num(r["other"]), np.nan_to_num(r["neigh"])]]) for r in rows_arr])
    clf = XGBClassifier(n_estimators=120, max_depth=3, learning_rate=0.1, subsample=0.9, random_state=0, n_jobs=1, eval_metric="logloss")
    clf.fit(X[is_train], y[is_train])
    p_xgb = clf.predict_proba(X)[:, 1]
    thr_x = tune_threshold(p_xgb)
    preds["xgboost"], scores_out["xgboost"], thresholds["xgboost"] = (p_xgb > thr_x).astype(int), p_xgb, thr_x

    results = []
    for split_name, mask in (("chronological_test", is_test_chrono), ("geographic_holdout", is_test_geo)):
        n_site_weeks = int(mask.sum())
        for name in MODELS:
            pr, sc = preds[name][mask], scores_out[name][mask]
            m = detection_metrics(y[mask], pr, sc, n_site_weeks)
            # calibration: Platt scaling fitted on TRAIN scores
            from sklearn.linear_model import LogisticRegression

            tr_s = np.nan_to_num(scores_out[name][is_train], nan=-10).reshape(-1, 1)
            if len(set(y[is_train])) > 1:
                lr = LogisticRegression().fit(tr_s, y[is_train])
                p = lr.predict_proba(np.nan_to_num(sc, nan=-10).reshape(-1, 1))[:, 1]
                m["brier"] = brier(y[mask], p)
                m["ece"], diagram = ece(y[mask], p)
            else:
                diagram = []
            # lead time over test-split events
            leads, n_events = [], 0
            idx = np.where(mask)[0]
            groups: dict = {}
            for i in idx:
                r = rows_arr[i]
                groups.setdefault((r["inst"], r["d"], r["s"]), []).append(i)
            for _key, ids in groups.items():
                r0 = rows_arr[ids[0]]
                tmin = r0["t"]
                for (a, b) in r0["events"]:
                    if a < tmin:
                        continue
                    n_events += 1
                    series_pred = np.zeros(r0["W"], dtype=int)
                    for i in ids:
                        series_pred[rows_arr[i]["t"]] = preds[name][i]
                    leads.extend(lead_times([(a, b)], series_pred))
            detected = [l for l in leads if l is not None]
            m["events_in_split"] = n_events
            m["event_recall"] = round(len(detected) / n_events, 4) if n_events else None
            m["mean_lead_time_weeks"] = round(float(np.mean(detected)), 3) if detected else None
            results.append({"model": name, "split": split_name, "metrics": m, "confusion": {"tp": m["tp"], "fp": m["fp"], "fn": m["fn"], "tn": m["tn"]},
                            "extra": {"threshold": thresholds[name], "reliability_diagram": diagram}})
    return {"results": results, "n_rows": len(rows_arr), "n_train_rows": int(is_train.sum()), "categories": sorted({r["cat"] for r in rows_arr})}
