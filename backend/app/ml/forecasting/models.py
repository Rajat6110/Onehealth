"""Baseline forecasters with rolling-origin evaluation (MAE, RMSE, 80% interval coverage)."""
from __future__ import annotations

import warnings

import numpy as np

FORECASTERS = ("seasonal_naive", "moving_average", "exponential_smoothing", "xgboost")


def _fill(y: np.ndarray) -> np.ndarray:
    y = y.astype(float).copy()
    m = np.isnan(y)
    if m.all():
        return np.zeros_like(y)
    if m.any():
        y[m] = np.interp(np.where(m)[0], np.where(~m)[0], y[~m])
    return y


def forecast(y: np.ndarray, h: int, method: str, period: int = 52) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (mean, lower80, upper80) for the next h steps using only y."""
    y = _fill(np.asarray(y, dtype=float))
    n = len(y)
    if method == "seasonal_naive" and n > period:
        mean = np.array([y[n - period + (k % period)] for k in range(h)])
        resid = y[period:] - y[:-period]
    elif method in ("seasonal_naive", "moving_average"):
        w = min(8, n)
        mean = np.full(h, y[-w:].mean())
        resid = y[w:] - np.convolve(y, np.ones(w) / w, mode="valid")[:-1] if n > w else y - y.mean()
    elif method == "exponential_smoothing":
        from statsmodels.tsa.holtwinters import ExponentialSmoothing

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            seasonal = "add" if n >= 2 * period else None
            fit = ExponentialSmoothing(np.log1p(np.clip(y, 0, None)), trend="add", damped_trend=True, seasonal=seasonal,
                                       seasonal_periods=period if seasonal else None).fit()
            lm = fit.forecast(h)
            resid = fit.resid
            sd = float(np.std(resid))
            return np.expm1(lm), np.expm1(lm - 1.2816 * sd), np.expm1(lm + 1.2816 * sd)
    elif method == "xgboost":
        from xgboost import XGBRegressor

        ly = np.log1p(np.clip(y, 0, None))
        lags = [1, 2, 3, 4, 52] if n > 60 else [1, 2, 3, 4]
        maxlag = max(lags)
        if n - maxlag < 12:
            return forecast(y, h, "moving_average", period)
        def feats(series, t):
            return [series[t - l] for l in lags] + [np.cos(2 * np.pi * (t % 52) / 52), np.sin(2 * np.pi * (t % 52) / 52)]
        X = np.array([feats(ly, t) for t in range(maxlag, n)])
        target = ly[maxlag:]
        model = XGBRegressor(n_estimators=150, max_depth=3, learning_rate=0.08, subsample=0.9, random_state=0, n_jobs=1)
        model.fit(X, target)
        resid = target - model.predict(X)
        ext = list(ly)
        out = []
        for k in range(h):
            t = n + k
            p = float(model.predict(np.array([feats(np.array(ext), t)]))[0])
            out.append(p)
            ext.append(p)
        sd = float(np.std(resid)) * 1.3  # in-sample residuals understate error
        lm = np.array(out)
        return np.expm1(lm), np.expm1(lm - 1.2816 * sd), np.expm1(lm + 1.2816 * sd)
    else:
        raise ValueError(f"unknown forecaster {method}")
    sd = float(np.nanstd(resid)) if len(resid) else float(np.std(y))
    return mean, mean - 1.2816 * sd, mean + 1.2816 * sd


def backtest(y: np.ndarray, method: str, origins: int = 12, h: int = 1) -> dict:
    """Rolling-origin one-step evaluation over the last `origins` points."""
    y = np.asarray(y, dtype=float)
    errs, covered, n_eval = [], 0, 0
    for o in range(len(y) - origins, len(y) - h + 1):
        if o < 20 or np.isnan(y[o + h - 1]):
            continue
        mean, lo, hi = forecast(y[:o], h, method)
        actual = y[o + h - 1]
        errs.append(actual - mean[-1])
        covered += int(lo[-1] <= actual <= hi[-1])
        n_eval += 1
    if not errs:
        return {"mae": None, "rmse": None, "coverage80": None, "n": 0}
    e = np.array(errs)
    return {"mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e ** 2))), "coverage80": covered / n_eval, "n": n_eval}
