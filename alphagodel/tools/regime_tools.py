"""Regime tools: IC conditional on benchmark market state (bull/bear, high/low volatility).

Uses the named index benchmark configured in ``ToolContext`` (``SH000300`` in production) over
``factor_train`` and ``factor_valid``. Warm-up NaN days are excluded rather than mislabelled as bear/low_vol.

Owner: P4. Status: Implemented and verified against SH000300 on Factor-Train/Valid.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool(
    "ic_by_regime",
    "Mean RankIC split by benchmark market regime on Factor-Train+Valid. "
    "kind='bull_bear' (benchmark 60d return > 0 vs <= 0) or 'vol' (benchmark 20d vol above/below Factor-Train median).",
    {"kind": "'bull_bear' | 'vol', default 'bull_bear'"},
)
def ic_by_regime(ctx: ToolContext, kind: str = "bull_bear") -> dict:
    if kind not in ("bull_bear", "vol"):
        return {"error": f"kind must be 'bull_bear' or 'vol', got {kind!r}"}

    ic_tr = ctx.daily_rank_ic("factor_train", h=1, min_stocks=10)
    ic_va = ctx.daily_rank_ic("factor_valid", h=1, min_stocks=10)
    r_tr = ctx.benchmark_return("factor_train").astype(float)
    r_va = ctx.benchmark_return("factor_valid").astype(float)

    if kind == "vol":
        v_tr = r_tr.rolling(20, min_periods=20).std()
        v_va = r_va.rolling(20, min_periods=20).std()
        v_tr_valid = v_tr.dropna()
        if v_tr_valid.empty:
            return {"error": "insufficient benchmark observations to compute 20d volatility threshold"}
        vol_med = float(v_tr_valid.median())
        v_all = pd.concat([v_tr, v_va])
        st = pd.Series(np.where(v_all > vol_med, "high_vol", "low_vol"), index=v_all.index, dtype=object)
        st = st.where(v_all.notna(), np.nan)
    else:
        r60_tr = r_tr.rolling(60, min_periods=60).sum()
        r60_va = r_va.rolling(60, min_periods=60).sum()
        r60_all = pd.concat([r60_tr, r60_va])
        st = pd.Series(np.where(r60_all > 0.0, "bull", "bear"), index=r60_all.index, dtype=object)
        st = st.where(r60_all.notna(), np.nan)

    ic = pd.concat([ic_tr, ic_va])
    df = pd.concat({"ic": ic, "state": st}, axis=1).dropna()
    if df.empty:
        return {"error": "no overlapping valid IC and benchmark regime dates"}

    out = {}
    for k, g in df.groupby("state"):
        m = float(g["ic"].mean())
        if np.isfinite(m):
            out[str(k)] = {"mean_rank_ic": round(m, 4), "days": int(len(g))}
    return {
        "kind": kind,
        "benchmark": ctx.benchmark_name,
        "by_state": out,
        "total_days": int(len(df)),
    }
