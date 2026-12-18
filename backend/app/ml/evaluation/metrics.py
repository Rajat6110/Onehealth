"""Evaluation metrics: detection, calibration, forecasting and agent reliability."""
from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score


def detection_metrics(y_true: np.ndarray, y_pred: np.ndarray, scores: np.ndarray | None = None, n_site_weeks: int | None = None) -> dict:
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    out = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "tp": tp, "fp": fp, "fn": fn, "tn": tn}
    if scores is not None and y_true.sum() and (1 - y_true).sum():
        s = np.nan_to_num(np.asarray(scores, dtype=float), nan=-1e9)
        out["pr_auc"] = round(float(average_precision_score(y_true, s)), 4)
    if n_site_weeks:
        out["false_alerts_per_100_site_weeks"] = round(100 * fp / n_site_weeks, 3)
    return out


def lead_times(events: list[tuple[int, int]], y_pred: np.ndarray) -> list[int | None]:
    """Weeks from event start to first detection inside [start, end]; None if missed."""
    out = []
    for start, end in events:
        hits = np.where(np.asarray(y_pred)[start:end + 1] == 1)[0]
        out.append(int(hits[0]) if len(hits) else None)
    return out


def brier(y_true, p) -> float:
    y, p = np.asarray(y_true, float), np.asarray(p, float)
    return round(float(np.mean((p - y) ** 2)), 4)


def ece(y_true, p, bins: int = 10) -> tuple[float, list[dict]]:
    y, p = np.asarray(y_true, float), np.asarray(p, float)
    edges = np.linspace(0, 1, bins + 1)
    total, err, diagram = len(y), 0.0, []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi) if hi < 1 else (p >= lo) & (p <= hi)
        if m.sum() == 0:
            continue
        conf, acc = float(p[m].mean()), float(y[m].mean())
        err += m.sum() / total * abs(conf - acc)
        diagram.append({"bin": f"{lo:.1f}-{hi:.1f}", "confidence": round(conf, 3), "accuracy": round(acc, 3), "n": int(m.sum())})
    return round(float(err), 4), diagram


def forecast_metrics(errors: list[float], covered: list[bool]) -> dict:
    e = np.asarray(errors, float)
    return {"mae": round(float(np.mean(np.abs(e))), 4) if len(e) else None, "rmse": round(float(np.sqrt(np.mean(e ** 2))), 4) if len(e) else None,
            "interval_coverage_80": round(float(np.mean(covered)), 4) if covered else None, "n": len(e)}
