"""Statistical anomaly detectors for weekly surveillance series.

All detectors are *online*: the score at week t uses only data observed before t, so the same code
serves live detection and leakage-free benchmark evaluation.

Values are transformed with log1p, de-seasonalised with a harmonic regression (annual + semi-annual
terms plus linear trend) fitted on past data, and standardised by a robust (MAD) scale. Detectors then
operate on the standardised residual z_t.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

MAD_K = 1.4826
METHODS = ("robust_z", "ewma", "cusum", "stl", "changepoint", "isolation_forest")


@dataclass
class DetectorConfig:
    window: int = 12            # trailing window for short-history fallback
    min_history: int = 10       # minimum observed points before scoring
    seasonal_min_history: int = 40
    z_threshold: float = 3.5
    ewma_lambda: float = 0.3
    ewma_L: float = 3.0
    cusum_k: float = 0.5
    cusum_h: float = 5.0
    cp_window: int = 3
    cp_threshold: float = 3.0
    stl_period: int = 52
    use_isolation_forest: bool = False
    min_votes: int = 2
    direction: str = "up"       # up | both


@dataclass
class SeriesScores:
    z: np.ndarray
    expected: np.ndarray        # expected value on the original scale
    scale: np.ndarray           # robust scale on the log scale
    method_scores: dict[str, np.ndarray] = field(default_factory=dict)
    method_flags: dict[str, np.ndarray] = field(default_factory=dict)
    votes: np.ndarray | None = None
    flags: np.ndarray | None = None
    seasonal_adjusted: np.ndarray | None = None
    notes: list[str] = field(default_factory=list)


def _design(t: np.ndarray, seasonal: bool) -> np.ndarray:
    cols = [np.ones_like(t, dtype=float), t / 52.0]
    if seasonal:
        for k in (1, 2):
            cols += [np.cos(2 * np.pi * k * t / 52.0), np.sin(2 * np.pi * k * t / 52.0)]
    return np.column_stack(cols)


def _robust_scale(x: np.ndarray) -> float:
    x = x[~np.isnan(x)]
    if len(x) < 3:
        return np.nan
    mad = np.median(np.abs(x - np.median(x))) * MAD_K
    if mad < 1e-6:
        mad = np.std(x) or 0.1
    return float(max(mad, 0.05))


def standardise_online(y: np.ndarray, cfg: DetectorConfig, start: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """Return z, expected (original scale), scale for indices >= start (NaN before)."""
    n = len(y)
    ly = np.log1p(np.clip(y, 0, None))
    z = np.full(n, np.nan)
    expected = np.full(n, np.nan)
    scale = np.full(n, np.nan)
    tt = np.arange(n, dtype=float)
    notes: list[str] = []
    count_like = _is_sparse_count(y[:start])
    if count_like:
        notes.append("SPARSE_COUNTS_POISSON_TAIL")
    for i in range(start, n):
        if count_like:
            hist = y[:i][~np.isnan(y[:i])][-26:]
            if len(hist) < cfg.min_history:
                continue
            lam = max(float(np.mean(hist)), 0.2)
            expected[i] = lam
            scale[i] = float(np.sqrt(lam))
            if not np.isnan(y[i]):
                from scipy.stats import norm, poisson

                p = float(poisson.sf(y[i] - 1, lam)) if y[i] > lam else 0.5
                z[i] = float(min(norm.isf(max(p, 1e-12)), 12.0))
            continue
        past = ~np.isnan(ly[:i])
        n_past = int(past.sum())
        if n_past < cfg.min_history:
            continue
        idx = np.where(past)[0]
        if n_past >= cfg.seasonal_min_history:
            # use at most 3 years of history to follow level changes
            idx = idx[idx >= i - 156]
            X = _design(tt[idx], seasonal=True)
            beta, *_ = np.linalg.lstsq(X, ly[idx], rcond=None)
            fitted = X @ beta
            resid = ly[idx] - fitted
            # level correction: recent residual median keeps the baseline current without chasing the signal
            recent = resid[-cfg.window:]
            level = float(np.median(recent)) if len(recent) >= 4 else 0.0
            exp_i = float((_design(np.array([tt[i]]), True) @ beta)[0]) + level
            s = _robust_scale(resid - level)
        else:
            w = ly[idx][-cfg.window:]
            exp_i = float(np.median(w))
            s = _robust_scale(w)
            if "SHORT_HISTORY_NO_SEASONAL_ADJUSTMENT" not in notes:
                notes.append("SHORT_HISTORY_NO_SEASONAL_ADJUSTMENT")
        expected[i] = np.expm1(exp_i)
        scale[i] = s
        if not np.isnan(ly[i]) and s and not np.isnan(s):
            z[i] = (ly[i] - exp_i) / s
    return z, expected, scale, notes


def _is_sparse_count(hist: np.ndarray) -> bool:
    h = hist[~np.isnan(hist)]
    if len(h) < 10:
        return False
    return bool(np.all(np.abs(h - np.round(h)) < 1e-9) and np.median(h) < 5)


def _directional(z: np.ndarray, direction: str) -> np.ndarray:
    return z if direction == "up" else np.abs(z)


def score_series(y: np.ndarray, cfg: DetectorConfig | None = None, start: int | None = None) -> SeriesScores:
    cfg = cfg or DetectorConfig()
    y = np.asarray(y, dtype=float)
    n = len(y)
    start = cfg.min_history if start is None else max(start, 1)
    z, expected, scale, notes = standardise_online(y, cfg, start)
    zd = _directional(z, cfg.direction)
    ms: dict[str, np.ndarray] = {}
    mf: dict[str, np.ndarray] = {}

    # 1. robust z-score
    ms["robust_z"] = zd
    mf["robust_z"] = np.nan_to_num(zd) > cfg.z_threshold

    # 2. EWMA chart on z (missing weeks carry the statistic forward)
    e = np.full(n, np.nan)
    prev = 0.0
    lim = cfg.ewma_L * np.sqrt(cfg.ewma_lambda / (2 - cfg.ewma_lambda))
    for i in range(n):
        if np.isnan(zd[i]):
            e[i] = prev if i >= start else np.nan
            continue
        prev = cfg.ewma_lambda * zd[i] + (1 - cfg.ewma_lambda) * prev
        e[i] = prev
    ms["ewma"] = e / lim
    mf["ewma"] = np.nan_to_num(e) > lim

    # 3. one-sided CUSUM
    c = np.full(n, np.nan)
    s_ = 0.0
    for i in range(n):
        if np.isnan(zd[i]):
            c[i] = s_ if i >= start else np.nan
            continue
        s_ = max(0.0, s_ + zd[i] - cfg.cusum_k)
        c[i] = s_
    ms["cusum"] = c / cfg.cusum_h
    mf["cusum"] = np.nan_to_num(c) > cfg.cusum_h

    # 4. change-point: mean shift of the last cp_window points vs the trailing baseline (in z units)
    cp = np.full(n, np.nan)
    w = cfg.cp_window
    for i in range(n):
        seg = zd[max(0, i - w + 1): i + 1]
        seg = seg[~np.isnan(seg)]
        if len(seg) >= 2:
            cp[i] = float(np.mean(seg) * np.sqrt(len(seg)))
    ms["changepoint"] = cp
    mf["changepoint"] = (np.nan_to_num(cp) > cfg.cp_threshold) & (np.nan_to_num(zd) > 1.0)

    # 5. STL residual test (needs two full seasonal periods before the evaluation origin)
    ms["stl"] = np.full(n, np.nan)
    mf["stl"] = np.zeros(n, dtype=bool)
    hist = y[:start]
    if np.sum(~np.isnan(hist)) >= 2 * cfg.stl_period:
        try:
            from statsmodels.tsa.seasonal import STL

            lh = np.log1p(np.clip(hist, 0, None))
            mask = np.isnan(lh)
            if mask.any():
                lh[mask] = np.interp(np.where(mask)[0], np.where(~mask)[0], lh[~mask])
            fit = STL(lh, period=cfg.stl_period, robust=True).fit()
            season = np.array([fit.seasonal[-cfg.stl_period + (k % cfg.stl_period)] for k in range(n - start)])
            trend_level = float(np.median(fit.trend[-8:]))
            rs = _robust_scale(fit.resid)
            ly = np.log1p(np.clip(y[start:], 0, None))
            stl_z = (ly - season - trend_level) / rs
            ms["stl"][start:] = _directional(stl_z, cfg.direction)
            mf["stl"][start:] = np.nan_to_num(ms["stl"][start:]) > cfg.z_threshold
        except Exception as exc:  # pragma: no cover
            notes.append(f"STL_FAILED:{type(exc).__name__}")
    else:
        notes.append("STL_SKIPPED_INSUFFICIENT_HISTORY")

    # 6. Isolation Forest (optional) on [z, Δz, ewma]
    ms["isolation_forest"] = np.full(n, np.nan)
    mf["isolation_forest"] = np.zeros(n, dtype=bool)
    if cfg.use_isolation_forest:
        from sklearn.ensemble import IsolationForest

        dz = np.concatenate([[np.nan], np.diff(z)])
        feats = np.column_stack([z, dz, e])
        ok = ~np.isnan(feats).any(axis=1)
        train = ok & (np.arange(n) < max(start + 20, int(n * 0.6)))
        if train.sum() >= 20:
            iso = IsolationForest(n_estimators=200, contamination=0.05, random_state=0).fit(feats[train])
            sc = -iso.score_samples(feats[ok])
            ms["isolation_forest"][ok] = sc
            mf["isolation_forest"][ok] = (iso.predict(feats[ok]) == -1) & (np.nan_to_num(z[ok]) > 1.5)

    votes = np.zeros(n, dtype=int)
    for m in ("robust_z", "ewma", "cusum", "changepoint", "stl") + (("isolation_forest",) if cfg.use_isolation_forest else ()):
        votes += mf[m].astype(int)
    # A week only counts as anomalous if the current value itself is elevated; this stops EWMA/CUSUM
    # memory from stretching a one-week spike into a multi-week "persistent" signal.
    flags = (votes >= cfg.min_votes) & (np.nan_to_num(zd) > 2.0)
    return SeriesScores(z=z, expected=expected, scale=scale, method_scores=ms, method_flags=mf, votes=votes, flags=flags, notes=notes)


def flagged_runs(flags: np.ndarray, start: int = 0) -> list[tuple[int, int]]:
    """Contiguous runs of flagged indices (inclusive) at or after start; a one-week gap does not break a run."""
    runs = []
    i, n = start, len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j + 1 < n and (flags[j + 1] or (j + 2 < n and flags[j + 2])):
                j += 1
            while not flags[j]:
                j -= 1
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    return runs
