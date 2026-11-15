"""IC-stability tools: yearly IC, rolling-IC trend (structural decay), horizon curve (signal speed)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.core.evaluator import daily_ic, ic_summary
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


def _ic(ctx: ToolContext, seg: str, h: int = 1) -> pd.Series:
    return daily_ic(ctx.factor(seg), ctx.fwd_return(h, seg), "spearman", 10)


@tool("ic_by_year", "Mean RankIC per calendar year over Factor-Train and Factor-Valid. Detects structural decay.")
def ic_by_year(ctx: ToolContext) -> dict:
    ic = pd.concat([_ic(ctx, "factor_train"), _ic(ctx, "factor_valid")]).dropna()
    by = ic.groupby(pd.DatetimeIndex(ic.index).year).mean()
    return {"rank_ic_by_year": {str(k): round(float(v), 4) for k, v in by.items()}}


@tool("rolling_ic_trend", "Slope of the rolling RankIC over time with its t-stat. Negative significant slope = structural decay.",
      {"window": "int, default 120"})
def rolling_ic_trend(ctx: ToolContext, window: int = 120) -> dict:
    ic = pd.concat([_ic(ctx, "factor_train"), _ic(ctx, "factor_valid")]).dropna()
    roll = ic.rolling(int(window)).mean().dropna()
    if len(roll) < 30:
        return {"error": "not enough data"}
    x = np.arange(len(roll), dtype=float)
    y = roll.to_numpy()
    slope, intercept = np.polyfit(x, y, 1)
    resid = y - (slope * x + intercept)
    # crude t-stat (overlapping windows => overstated; reported as indicative only)
    se = np.sqrt(resid.var(ddof=2) / ((x - x.mean()) ** 2).sum()) * np.sqrt(window)
    return {"slope_per_year": round(float(slope * 252), 5), "t_indicative": round(float(slope / se), 2) if se > 0 else None,
            "first_window_ic": round(float(y[0]), 4), "last_window_ic": round(float(y[-1]), 4)}


@tool("ic_horizon_curve", "RankIC for holding horizons in days on Factor-Valid. Fast decay across horizons = high-turnover signal.",
      {"horizons": "list[int], default [1,5,10,20]"})
def ic_horizon_curve(ctx: ToolContext, horizons=None) -> dict:
    horizons = horizons or [1, 5, 10, 20]
    return {"rank_ic_by_horizon": {str(h): round(ic_summary(_ic(ctx, "factor_valid", int(h)))["mean"], 4) for h in horizons}}
