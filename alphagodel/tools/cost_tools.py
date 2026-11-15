"""Cost tools: rank autocorrelation (turnover proxy) and cost-adjusted long-short return."""
from __future__ import annotations

import pandas as pd

from alphagodel.core.evaluator import factor_autocorr
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool("cost_adjusted_ls", "Factor-Valid top-minus-bottom quintile daily return before/after a cost of `cost_bps` per unit "
      "turnover, plus rank autocorrelation. Large gap = turnover_cost.", {"cost_bps": "float, default 20"})
def cost_adjusted_ls(ctx: ToolContext, cost_bps: float = 20.0) -> dict:
    seg = "factor_valid"
    f, y = ctx.factor(seg), ctx.label(seg)
    q = f.groupby(level="datetime").transform(lambda x: pd.qcut(x.rank(method="first"), 5, labels=False))
    df = pd.concat({"q": q, "y": y}, axis=1).dropna()
    ls = df[df.q == 4].groupby(level="datetime")["y"].mean() - df[df.q == 0].groupby(level="datetime")["y"].mean()
    ac = factor_autocorr(f)
    turnover = max(0.0, 1.0 - ac) if ac == ac else float("nan")  # crude proxy of daily name turnover
    gross = float(ls.mean() * 252)
    net = gross - 2 * turnover * cost_bps / 1e4 * 252
    return {"ls_annual_gross": round(gross, 4), "ls_annual_net_est": round(net, 4),
            "rank_autocorr_1d": round(ac, 3), "turnover_proxy": round(turnover, 3)}
