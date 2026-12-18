"""Turn irregular observations into regular weekly series (missing weeks stay NaN)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd


@dataclass
class WeeklySeries:
    key: str
    dates: pd.DatetimeIndex
    values: np.ndarray  # NaN = missing
    observation_ids: list[list[str]] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def n_observed(self) -> int:
        return int(np.sum(~np.isnan(self.values)))


def to_weekly(rows: list[tuple[datetime, float | None, str]], key: str, how: str = "sum", meta: dict | None = None) -> WeeklySeries:
    """rows: (observed_at, value, observation_id). Weeks end on Saturday (W-SAT)."""
    if not rows:
        return WeeklySeries(key, pd.DatetimeIndex([]), np.array([]), [], meta or {})
    df = pd.DataFrame(rows, columns=["t", "v", "id"])
    df["t"] = pd.to_datetime(df["t"], utc=True)
    df["week"] = df["t"].dt.tz_convert(None).dt.to_period("W-SAT").dt.end_time.dt.normalize()
    agg = df.groupby("week").agg(v=("v", "sum" if how == "sum" else "mean"), n=("v", "count"), ids=("id", list))
    agg.loc[agg["n"] == 0, "v"] = np.nan  # all values missing → missing, not zero
    full = pd.date_range(agg.index.min(), agg.index.max(), freq="7D")
    agg = agg.reindex(full)
    ids = [x if isinstance(x, list) else [] for x in agg["ids"]]
    return WeeklySeries(key, full, agg["v"].to_numpy(dtype=float), ids, meta or {})
