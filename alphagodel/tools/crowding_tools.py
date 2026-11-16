"""Crowding tools: cross-sectional rank correlation with the existing factor library.

Owner: P4. Status: Implemented and verified on synthetic + real Qlib Factor-Valid.
"""
from __future__ import annotations

import numpy as np

from alphagodel.core.evaluator import mean_cs_corr
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool(
    "crowding",
    "Mean cross-sectional rank correlation (Factor-Valid) between this factor and each library factor; "
    "returns the top-3 most correlated. High correlation = crowding / redundancy.",
)
def crowding(ctx: ToolContext) -> dict:
    f = ctx.factor("factor_valid")
    valid_days = int(f.dropna().index.get_level_values("datetime").nunique()) if not f.empty else 0
    lib_vals = ctx.library_values("factor_valid")
    corr = {}
    for k, v in lib_vals.items():
        c = mean_cs_corr(f, v)
        corr[k] = round(float(c), 4) if np.isfinite(c) else 0.0
    top = sorted(corr.items(), key=lambda kv: abs(kv[1]), reverse=True)[:3]
    max_abs = round(max((abs(v) for v in corr.values()), default=0.0), 4)
    return {
        "top_correlated": [{"fid": k, "corr": round(c, 3), "expression": ctx.library_exprs[k]} for k, c in top],
        "max_abs_corr": max_abs,
        "library_size": len(corr),
        "valid_days": valid_days,
    }
