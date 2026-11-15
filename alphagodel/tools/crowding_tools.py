"""Crowding tools: correlation with the existing library (and Alpha158 if loaded)."""
from __future__ import annotations

from alphagodel.core.evaluator import mean_cs_corr
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext


@tool("crowding", "Mean cross-sectional rank correlation (Factor-Valid) between this factor and each library factor; "
      "returns the top-3 most correlated. High correlation = crowding / redundancy.")
def crowding(ctx: ToolContext) -> dict:
    f = ctx.factor("factor_valid")
    corr = {k: round(mean_cs_corr(f, v), 3) for k, v in ctx.library_values("factor_valid").items()}
    top = sorted(corr.items(), key=lambda kv: abs(kv[1]), reverse=True)[:3]
    return {"top_correlated": [{"fid": k, "corr": c, "expression": ctx.library_exprs[k]} for k, c in top],
            "library_size": len(corr)}
