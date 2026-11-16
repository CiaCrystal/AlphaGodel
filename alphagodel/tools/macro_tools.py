"""Macro tool (external macro database, 80-90 tier): descriptive association between monthly IC and macro series.

Data are fetched ONCE offline-ready by ``scripts/fetch_macro.py`` (AkShare) into ``data/macro/<series>.csv``.
At runtime this tool NEVER makes network calls—it strictly reads the local CSV cache.

Point-in-time & semantic notes:
- ``TSF_INC`` stores monthly Total Social Financing *increment* (flow in 100M CNY / 亿元), NOT stock YoY %.
  Legacy ``TSF_YOY`` is explicitly rejected to prevent mislabelling a seasonal flow level as YoY growth.
- Upstream free macro series lack vintage revision histories and exact historical announcement timestamps.
  We apply conservative whole-month publication lags so unreleased mid-month figures are never used for the
  same month's state: ``PMI`` uses +1 month (released ~last day of month M); ``M2_YOY``, ``CPI_YOY`` and
  ``TSF_INC`` use +2 months (released mid-month ~9th-15th of M+1, hence whole-month available from M+2).
- Correlation and median high/low splits over Factor-Train+Valid are ex-post descriptive diagnostics, NOT
  causal proof and NOT directly usable as Qlib DSL stock fields.

Owner: P4. Status: Implemented and verified offline with cached real AkShare data.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from alphagodel.tools import tool
from alphagodel.tools.context import ToolContext

SERIES = ("PMI", "M2_YOY", "TSF_INC", "CPI_YOY")

PUBLICATION_LAG_MONTHS = {
    "PMI": 1,
    "M2_YOY": 2,
    "TSF_INC": 2,
    "CPI_YOY": 2,
}

SERIES_UNITS = {
    "PMI": "index",
    "M2_YOY": "%",
    "TSF_INC": "100m_CNY",
    "CPI_YOY": "%",
}


@tool(
    "macro_ic_link",
    "Descriptive correlation between monthly mean RankIC (Factor-Train+Valid) and an offline-cached macro series "
    f"aligned by conservative whole-month publication lag. series in {list(SERIES)} "
    "(TSF_INC = monthly social financing increment in 100M CNY, not YoY).",
    {"series": "str in ['PMI', 'M2_YOY', 'TSF_INC', 'CPI_YOY'], default 'PMI'"},
)
def macro_ic_link(ctx: ToolContext, series: str = "PMI") -> dict:
    if series == "TSF_YOY":
        return {
            "error": (
                "series 'TSF_YOY' was renamed to 'TSF_INC' because upstream MOFCOM/PBoC data represent monthly "
                f"social financing increment (flow in 100M CNY), not YoY %; choose from {list(SERIES)}"
            )
        }
    if series not in SERIES:
        return {"error": f"series must be one of {list(SERIES)}, got {series!r}"}
    if ctx.macro_dir is None:
        return {"error": f"macro cache missing: macro_dir is not configured ({series}.csv)"}
    fp = ctx.macro_dir / f"{series}.csv"
    if not fp.exists():
        return {"error": f"macro cache missing: run scripts/fetch_macro.py ({series}.csv)"}

    try:
        raw = pd.read_csv(fp)
    except Exception as e:
        return {"error": f"failed to read macro cache {series}.csv: {e}"}

    if raw.empty or "date" not in raw.columns or "value" not in raw.columns:
        return {"error": f"invalid macro cache schema in {series}.csv: expected non-empty columns 'date,value'"}

    dates = pd.to_datetime(raw["date"], errors="coerce")
    vals = pd.to_numeric(raw["value"], errors="coerce")
    valid_mask = dates.notna() & np.isfinite(vals)
    if not valid_mask.any():
        return {"error": f"macro cache {series}.csv has 0 valid numeric rows"}

    clean = pd.DataFrame({"date": dates[valid_mask], "value": vals[valid_mask].astype(float)})
    if clean["date"].dt.to_period("M").duplicated().any():
        clean = clean.sort_values("date").drop_duplicates(subset=["date"], keep="first")

    lag_months = PUBLICATION_LAG_MONTHS[series]
    if "available_month" in raw.columns:
        avail = pd.PeriodIndex(raw.loc[clean.index, "available_month"].astype(str), freq="M")
    else:
        avail = pd.PeriodIndex(clean["date"].dt.to_period("M") + lag_months, freq="M")

    m = pd.Series(clean["value"].to_numpy(), index=avail, name="macro")
    m = m[~m.index.duplicated(keep="first")].sort_index()

    ic = pd.concat([
        ctx.daily_rank_ic("factor_train", h=1, min_stocks=10),
        ctx.daily_rank_ic("factor_valid", h=1, min_stocks=10),
    ]).dropna()
    if ic.empty:
        return {"error": "no valid daily RankIC observations on Factor-Train/Valid"}

    ic_m = ic.groupby(pd.DatetimeIndex(ic.index).to_period("M")).mean()
    # Restrict strictly to Factor-Train/Valid months present in ic_m
    df = pd.concat({"ic": ic_m, "macro": m.reindex(ic_m.index)}, axis=1).dropna()
    if len(df) < 24:
        return {"error": f"not enough overlapping months ({len(df)} < 24) for {series}"}
    if float(df["ic"].std()) == 0.0 or float(df["macro"].std()) == 0.0:
        return {"error": f"zero variance in monthly IC or macro series {series}"}

    corr = float(df["ic"].corr(df["macro"]))
    med = float(df["macro"].median())
    hi_s = df.loc[df["macro"] > med, "ic"]
    lo_s = df.loc[df["macro"] <= med, "ic"]
    if not np.isfinite(corr) or hi_s.empty or lo_s.empty:
        return {"error": f"unable to compute finite correlation / median split for {series}"}

    return {
        "series": series,
        "unit": SERIES_UNITS[series],
        "publication_lag_months": lag_months,
        "corr_monthly_ic_vs_macro": round(corr, 3),
        "ic_when_macro_high": round(float(hi_s.mean()), 4),
        "ic_when_macro_low": round(float(lo_s.mean()), 4),
        "months": int(len(df)),
        "note": "ex-post descriptive split under whole-month lag (no vintage PIT); macro is not a Qlib DSL field",
    }
