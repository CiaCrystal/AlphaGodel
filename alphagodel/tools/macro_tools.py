"""Macro tool (external macro database, 80-90 tier): correlation between rolling IC and a macro series.

Data are fetched ONCE by ``scripts/fetch_macro.py`` (AkShare) into data/macro/<series>.csv with columns
``date,value`` (monthly; values are aligned by *publication* month + 1 to avoid look-ahead).
"""
from __future__ import annotations

import pandas as pd

from alphagodel.core.evaluator import daily_ic
from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext

SERIES = ("PMI", "M2_YOY", "TSF_YOY", "CPI_YOY")


@tool("macro_ic_link", "Correlation between the factor's monthly mean RankIC (Factor-Train+Valid) and a macro series "
      f"(lagged one month). series in {list(SERIES)}. Strong correlation = macro-driven regime dependence.",
      {"series": "str, default 'PMI'"})
def macro_ic_link(ctx: ToolContext, series: str = "PMI") -> dict:
    if series not in SERIES:
        return {"error": f"series must be one of {list(SERIES)}"}
    if ctx.macro_dir is None or not (ctx.macro_dir / f"{series}.csv").exists():
        return {"error": f"macro cache missing: run scripts/fetch_macro.py ({series}.csv)"}
    m = pd.read_csv(ctx.macro_dir / f"{series}.csv", parse_dates=["date"]).set_index("date")["value"]
    m.index = m.index.to_period("M") + 1  # publication lag
    ic = pd.concat([daily_ic(ctx.factor(s), ctx.label(s), "spearman", 10) for s in ("factor_train", "factor_valid")])
    ic_m = ic.groupby(pd.DatetimeIndex(ic.index).to_period("M")).mean()
    df = pd.concat({"ic": ic_m, "macro": m}, axis=1).dropna()
    if len(df) < 24:
        return {"error": "not enough overlapping months"}
    hi = df[df.macro > df.macro.median()]["ic"].mean()
    lo = df[df.macro <= df.macro.median()]["ic"].mean()
    return {"series": series, "corr_monthly_ic_vs_macro": round(float(df.ic.corr(df.macro)), 3),
            "ic_when_macro_high": round(float(hi), 4), "ic_when_macro_low": round(float(lo), 4), "months": int(len(df))}
