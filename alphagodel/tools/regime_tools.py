"""Regime tools: IC conditional on market state (bull/bear, high/low volatility)."""
from __future__ import annotations

import pandas as pd

from alphagodel.core.evaluator import daily_ic
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool("ic_by_regime", "Mean RankIC split by market regime on Factor-Train+Valid. kind='bull_bear' (benchmark 60d return sign) "
      "or 'vol' (benchmark 20d volatility above/below median).", {"kind": "'bull_bear' | 'vol', default 'bull_bear'"})
def ic_by_regime(ctx: ToolContext, kind: str = "bull_bear") -> dict:
    out = {}
    ics, states = [], []
    for seg in ("factor_train", "factor_valid"):
        ic = daily_ic(ctx.factor(seg), ctx.label(seg), "spearman", 10)
        r = ctx.benchmark_return(seg)
        if kind == "vol":
            v = r.rolling(20).std()
            st = (v > v.median()).map({True: "high_vol", False: "low_vol"})
        else:
            st = (r.rolling(60).sum() > 0).map({True: "bull", False: "bear"})
        ics.append(ic)
        states.append(st)
    ic, st = pd.concat(ics), pd.concat(states)
    df = pd.concat({"ic": ic, "state": st}, axis=1).dropna()
    for k, g in df.groupby("state"):
        out[str(k)] = {"mean_rank_ic": round(float(g["ic"].mean()), 4), "days": int(len(g))}
    return {"kind": kind, "by_state": out}
