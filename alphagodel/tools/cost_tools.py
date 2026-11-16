"""Cost tools: rank autocorrelation (turnover proxy) and simplified cost-adjusted long-short proxy.

NOTE: ``cost_adjusted_ls`` is a diagnostic analytical approximation (equal-weight Q5-Q1 long-short spread
minus ``2 * (1 - rank_autocorr_1d) * cost_bps``), NOT an executable Qlib ``TopkDropout`` backtest (which
enforces long-only A-share constraints, T+1 settlement, price limits and exact lot accounting).

Owner: P4. Status: Implemented and verified on synthetic + real Qlib Factor-Valid.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.core.evaluator import factor_autocorr
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


def _daily_quintiles(f: pd.Series) -> pd.Series:
    def _cut(x: pd.Series) -> pd.Series:
        if int(x.notna().sum()) < 5:
            return pd.Series(np.nan, index=x.index, dtype=float)
        return pd.qcut(x.rank(method="first"), 5, labels=False).astype(float)

    return f.groupby(level="datetime", group_keys=False).transform(_cut)


@tool(
    "cost_adjusted_ls",
    "Simplified Factor-Valid Q5-minus-Q1 daily return proxy before/after linear turnover cost (`cost_bps` per unit "
    "turnover proxy `1 - rank_autocorr_1d`; analytical diagnostic only, NOT an executable A-share Qlib backtest).",
    {"cost_bps": "float >= 0, default 20"},
)
def cost_adjusted_ls(ctx: ToolContext, cost_bps: float = 20.0) -> dict:
    bps = float(cost_bps)
    if not np.isfinite(bps) or bps < 0.0:
        return {"error": f"cost_bps must be a non-negative finite number, got {cost_bps}"}
    seg = "factor_valid"
    f, y = ctx.factor(seg), ctx.label(seg)
    q = _daily_quintiles(f)
    df = pd.concat({"q": q, "y": y}, axis=1).dropna()
    if df.empty:
        return {"error": "no valid joint factor/label observations on Factor-Valid"}
    q_top = df[df["q"] == 4].groupby(level="datetime")["y"].mean()
    q_bot = df[df["q"] == 0].groupby(level="datetime")["y"].mean()
    ls = (q_top - q_bot).dropna()
    ac = factor_autocorr(f)
    if ls.empty or not np.isfinite(ac):
        return {"error": "insufficient observations to compute long-short return or rank autocorrelation"}
    turnover = max(0.0, 1.0 - float(ac))
    gross = float(ls.mean() * 252.0)
    net = gross - 2.0 * turnover * bps / 1e4 * 252.0
    return {
        "ls_annual_gross": round(gross, 4),
        "ls_annual_net_est": round(net, 4),
        "rank_autocorr_1d": round(float(ac), 3),
        "turnover_proxy": round(turnover, 3),
        "days": int(len(ls)),
        "model_note": "simplified equal-weight Q5-Q1 proxy (ignores A-share short-sale, T+1 and limit constraints)",
    }
