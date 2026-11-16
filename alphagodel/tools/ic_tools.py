"""IC-stability tools: yearly IC, rolling-IC trend (structural decay), horizon curve (signal speed).

Owner: P4. Status: Implemented and verified on synthetic + real Qlib INNER segments.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.core.evaluator import ic_summary
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


def _ic(ctx: ToolContext, seg: str, h: int = 1) -> pd.Series:
    return ctx.daily_rank_ic(seg, h=int(h), min_stocks=10)


@tool("ic_by_year", "Mean RankIC per calendar year over Factor-Train and Factor-Valid. Detects structural decay.")
def ic_by_year(ctx: ToolContext) -> dict:
    ic = pd.concat([_ic(ctx, "factor_train"), _ic(ctx, "factor_valid")]).dropna()
    if ic.empty:
        return {"error": "no valid daily RankIC observations across Factor-Train/Valid"}
    years = pd.DatetimeIndex(ic.index).year
    by = ic.groupby(years).mean()
    cnt = ic.groupby(years).size()
    return {
        "rank_ic_by_year": {str(int(k)): round(float(v), 4) for k, v in by.items() if np.isfinite(v)},
        "days_by_year": {str(int(k)): int(v) for k, v in cnt.items()},
        "total_days": int(len(ic)),
    }


@tool(
    "rolling_ic_trend",
    "Slope of the rolling RankIC over time with its indicative t-stat (overlapping windows inflate |t|; descriptive only).",
    {"window": "int, default 120"},
)
def rolling_ic_trend(ctx: ToolContext, window: int = 120) -> dict:
    win = int(window)
    if win < 10:
        return {"error": f"window must be >= 10, got {window}"}
    ic = pd.concat([_ic(ctx, "factor_train"), _ic(ctx, "factor_valid")]).dropna()
    roll = ic.rolling(win).mean().dropna()
    if len(roll) < 30:
        return {"error": f"not enough rolling observations ({len(roll)} < 30) for window={win}"}
    x = np.arange(len(roll), dtype=float)
    y = roll.to_numpy(dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    resid = y - (slope * x + intercept)
    denom = float(((x - x.mean()) ** 2).sum())
    # Indicative t-stat (overlapping rolling windows create strong serial correlation => |t| is overstated)
    se = float(np.sqrt(resid.var(ddof=2) / denom) * np.sqrt(win)) if denom > 0 and len(roll) > 2 else float("nan")
    t_ind = round(float(slope / se), 2) if np.isfinite(se) and se > 0 else None
    return {
        "slope_per_year": round(float(slope * 252), 5),
        "t_indicative": t_ind,
        "first_window_ic": round(float(y[0]), 4),
        "last_window_ic": round(float(y[-1]), 4),
        "n_daily_ic": int(len(ic)),
        "n_rolling_obs": int(len(roll)),
        "note": "t_indicative is descriptive only (overlapping rolling windows overstate significance)",
    }


@tool(
    "ic_horizon_curve",
    "RankIC for holding horizons in trading days on Factor-Valid (embargo-bounded). Fast decay across horizons = high-turnover signal.",
    {"horizons": "list[int], default [1,5,10,20]"},
)
def ic_horizon_curve(ctx: ToolContext, horizons=None) -> dict:
    hs = [1, 5, 10, 20] if horizons is None else horizons
    if not isinstance(hs, (list, tuple)) or not hs:
        return {"error": "horizons must be a non-empty list of positive integers"}
    try:
        hs_int = [int(h) for h in hs]
    except (TypeError, ValueError):
        return {"error": f"invalid horizon values: {horizons}"}
    if any(h < 1 or h > 60 for h in hs_int):
        return {"error": f"each horizon must be in [1, 60], got {hs_int}"}

    ric_out = {}
    days_out = {}
    for h in hs_int:
        s = ic_summary(_ic(ctx, "factor_valid", h))
        mean_v = s["mean"]
        ric_out[str(h)] = round(float(mean_v), 4) if np.isfinite(mean_v) else None
        days_out[str(h)] = int(s["n"])
    if all(v is None for v in ric_out.values()):
        return {"error": "no valid Factor-Valid IC observations for requested horizons"}
    return {
        "rank_ic_by_horizon": ric_out,
        "valid_days_by_horizon": days_out,
    }
