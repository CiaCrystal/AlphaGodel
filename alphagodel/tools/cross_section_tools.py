"""Cross-sectional tools: IC by liquidity bucket (20d mean $amount); industry IC is optional (CSMAR SW).

Liquidity buckets use ``Mean($amount, 20)`` (trading value in currency scale), NOT normalised ``$volume``
or ``$amount / $close`` (which are distorted by per-stock day-0=1.0 backward-adjustment scaling and lack
free-float share counts).

Owner: P4. Status: ``ic_by_liquidity`` implemented & verified; ``ic_by_industry`` optional stub.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.core.evaluator import daily_ic
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


def _daily_quantile_buckets(s: pd.Series, n: int) -> pd.Series:
    def _cut_day(x: pd.Series) -> pd.Series:
        if int(x.notna().sum()) < n:
            return pd.Series(np.nan, index=x.index, dtype=float)
        return pd.qcut(x.rank(method="first"), n, labels=False).astype(float)

    return s.groupby(level="datetime", group_keys=False).transform(_cut_day)


@tool(
    "ic_by_liquidity",
    "Mean RankIC on Factor-Valid within liquidity buckets (quantiles of 20-day mean $amount trading value; "
    "NOT float-share turnover). Signal concentrated in Q1 = liquidity_concentrated.",
    {"n": "int buckets in [2, 10], default 5"},
)
def ic_by_liquidity(ctx: ToolContext, n: int = 5) -> dict:
    nb = int(n)
    if nb < 2 or nb > 10:
        return {"error": f"n must be between 2 and 10, got {n}"}
    seg = "factor_valid"
    f, y = ctx.factor(seg), ctx.label(seg)
    liq = ctx.feature("Mean($amount, 20)", seg)
    bucket = _daily_quantile_buckets(liq, nb)
    out = {}
    days_per_bucket = {}
    for b in range(nb):
        m = bucket == b
        ic = daily_ic(f[m], y[m], "spearman", 5).dropna()
        label = f"Q{b + 1}{'(least liquid)' if b == 0 else '(most liquid)' if b == nb - 1 else ''}"
        out[label] = round(float(ic.mean()), 4) if not ic.empty and np.isfinite(ic.mean()) else None
        days_per_bucket[label] = int(len(ic))
    if all(v is None for v in out.values()):
        return {"error": "insufficient valid cross-sectional observations for liquidity buckets"}
    return {
        "liquidity_metric": "Mean($amount, 20)",
        "rank_ic_by_liquidity_bucket": out,
        "valid_days_by_bucket": days_per_bucket,
    }


@tool(
    "ic_by_industry",
    "Mean RankIC by Shenwan industry (OPTIONAL/UNAVAILABLE: CSMAR industry mapping not installed; do not call).",
    optional=True,
)
def ic_by_industry(ctx: ToolContext) -> dict:
    return {"error": "not implemented: optional Shenwan industry mapping file (CSMAR) is not installed"}
