"""Cross-sectional tools: IC by liquidity bucket (20d mean amount); industry IC is optional (CSMAR SW)."""
from __future__ import annotations

import pandas as pd

from alphagodel.core.evaluator import daily_ic
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool("ic_by_liquidity", "Mean RankIC on Factor-Valid within liquidity buckets (quantiles of 20-day mean $amount). "
      "Signal concentrated in one bucket = liquidity_concentrated.", {"n": "int buckets, default 5"})
def ic_by_liquidity(ctx: ToolContext, n: int = 5) -> dict:
    seg = "factor_valid"
    f, y = ctx.factor(seg), ctx.label(seg)
    liq = ctx.feature("Mean($amount, 20)", seg)
    bucket = liq.groupby(level="datetime").transform(lambda x: pd.qcut(x.rank(method="first"), int(n), labels=False))
    out = {}
    for b in range(int(n)):
        m = bucket == b
        ic = daily_ic(f[m], y[m], "spearman", 5)
        out[f"Q{b + 1}{'(least liquid)' if b == 0 else '(most liquid)' if b == n - 1 else ''}"] = round(float(ic.mean()), 4)
    return {"rank_ic_by_liquidity_bucket": out}


@tool("ic_by_industry", "Mean RankIC by Shenwan industry (OPTIONAL; requires CSMAR industry file, coverage 2020-2024).")
def ic_by_industry(ctx: ToolContext) -> dict:
    return {"error": "not implemented: TODO(P4) map instruments to SW industry using CSMAR file if time permits"}
