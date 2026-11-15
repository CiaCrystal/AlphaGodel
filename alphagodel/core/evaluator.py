"""Factor evaluation (Factor-Train / Factor-Valid only) -> FactorReport.

Pure-pandas metric functions are implemented and unit-tested on synthetic data. ``Evaluator`` wires them
to ``DataAccess(INNER)``.

All factor / label objects are pandas Series indexed by (datetime, instrument).

Owner: P2.
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd

from alphagodel.core import dsl
from alphagodel.core.causality import check_causality
from alphagodel.core.data import AccessLevel, DataAccess
from alphagodel.schemas import FactorCard, FactorReport


# ---------------------------------------------------------------- cross-sectional processing
def cs_winsorize_mad(s: pd.Series, k: float = 5.0) -> pd.Series:
    def _f(x):
        med = x.median()
        mad = (x - med).abs().median()
        if not np.isfinite(mad) or mad == 0:
            return x
        return x.clip(med - k * 1.4826 * mad, med + k * 1.4826 * mad)

    return s.groupby(level="datetime", group_keys=False).apply(_f)


def cs_zscore(s: pd.Series) -> pd.Series:
    g = s.groupby(level="datetime")
    return (s - g.transform("mean")) / g.transform("std").replace(0, np.nan)


def preprocess(s: pd.Series, cfg: dict) -> pd.Series:
    ev = cfg.get("evaluator", {})
    s = s.replace([np.inf, -np.inf], np.nan)
    if ev.get("winsorize", "mad") == "mad":
        s = cs_winsorize_mad(s, ev.get("mad_k", 5.0))
    if ev.get("zscore", True):
        s = cs_zscore(s)
    return s


# ---------------------------------------------------------------- IC metrics
def daily_ic(f: pd.Series, y: pd.Series, method: str = "spearman", min_stocks: int = 30) -> pd.Series:
    df = pd.concat({"f": f, "y": y}, axis=1).dropna()
    counts = df.groupby(level="datetime").size()
    df = df[df.index.get_level_values("datetime").isin(counts[counts >= min_stocks].index)]
    if df.empty:
        return pd.Series(dtype=float)
    if method == "spearman":
        df = df.groupby(level="datetime").rank()
    return df.groupby(level="datetime").apply(lambda x: x["f"].corr(x["y"]))


def ic_summary(ic: pd.Series) -> Dict[str, float]:
    ic = ic.dropna()
    if ic.empty:
        return {"mean": float("nan"), "std": float("nan"), "ir": float("nan"), "n": 0}
    std = float(ic.std())
    return {"mean": float(ic.mean()), "std": std, "ir": float(ic.mean() / std) if std > 0 else float("nan"), "n": int(len(ic))}


def ic_by_year(ic: pd.Series) -> Dict[str, float]:
    ic = ic.dropna()
    if ic.empty:
        return {}
    return {str(k): round(float(v), 5) for k, v in ic.groupby(pd.DatetimeIndex(ic.index).year).mean().items()}


def factor_autocorr(f: pd.Series, lag: int = 1) -> float:
    """Mean cross-sectional rank autocorrelation between t and t-lag (turnover proxy; high = slow)."""
    r = f.groupby(level="datetime").rank(pct=True)
    wide = r.unstack("instrument").sort_index()
    prev = wide.shift(lag)
    vals = [wide.iloc[i].corr(prev.iloc[i]) for i in range(lag, len(wide))]
    vals = [v for v in vals if v == v]
    return float(np.mean(vals)) if vals else float("nan")


def mean_cs_corr(a: pd.Series, b: pd.Series, method: str = "spearman") -> float:
    ic = daily_ic(a, b, method=method, min_stocks=10)
    return float(ic.mean()) if len(ic) else 0.0


def max_abs_corr(f: pd.Series, others: Dict[str, pd.Series]) -> tuple:
    best, best_id = 0.0, None
    for k, o in others.items():
        c = abs(mean_cs_corr(f, o))
        if c > best:
            best, best_id = c, k
    return best, best_id


# ---------------------------------------------------------------- evaluator
class Evaluator:
    """Computes FactorReport for a FactorCard. Never touches meta_valid / final_test."""

    def __init__(self, cfg: dict, data: Optional[DataAccess] = None, alpha158_values: Optional[Dict[str, pd.Series]] = None):
        self.cfg = cfg
        self.data = data or DataAccess(cfg, AccessLevel.INNER)
        assert self.data.level == AccessLevel.INNER, "Evaluator must use INNER access"
        self.alpha158 = alpha158_values or {}
        self._label: Dict[str, pd.Series] = {}

    def label(self, seg: str) -> pd.Series:
        if seg not in self._label:
            self._label[seg] = self.data.label(seg)
        return self._label[seg]

    def factor_values(self, expr: str, seg: str) -> pd.Series:
        return preprocess(self.data.load({"f": expr}, seg)["f"], self.cfg)

    def values_for(self, exprs: Dict[str, str], seg: str = "factor_valid") -> Dict[str, pd.Series]:
        return {k: self.factor_values(v, seg) for k, v in exprs.items()}

    def evaluate(self, card: FactorCard, library_exprs: Optional[Dict[str, str]] = None) -> FactorReport:
        """Evaluate one factor. ``library_exprs`` = {fid: expression} of the current library (for redundancy)."""
        library_values = self.values_for(library_exprs, "factor_valid") if library_exprs else None
        chk = dsl.check_with_config(card.expression, self.cfg)
        rep = FactorReport(fid=card.fid, ast_depth=chk.depth, n_ops=chk.n_ops)
        if not chk.ok:
            rep.error = "; ".join(chk.errors)
            rep.causality_ok = not chk.lookahead
            return rep
        try:
            m = self.cfg["evaluator"].get("ic_method", "spearman")
            ms = self.cfg["evaluator"].get("min_stocks_per_day", 30)
            f_tr, f_va = self.factor_values(card.expression, "factor_train"), self.factor_values(card.expression, "factor_valid")
            ic_tr_p = daily_ic(f_tr, self.label("factor_train"), "pearson", ms)
            ic_tr = daily_ic(f_tr, self.label("factor_train"), m, ms)
            ic_va_p = daily_ic(f_va, self.label("factor_valid"), "pearson", ms)
            ic_va = daily_ic(f_va, self.label("factor_valid"), m, ms)
            s_tr, s_va = ic_summary(ic_tr), ic_summary(ic_va)
            rep.ic_train, rep.icir_train = ic_summary(ic_tr_p)["mean"], ic_summary(ic_tr_p)["ir"]
            rep.rank_ic_train = s_tr["mean"]
            rep.ic_valid, rep.icir_valid = ic_summary(ic_va_p)["mean"], ic_summary(ic_va_p)["ir"]
            rep.rank_ic_valid, rep.rank_icir_valid = s_va["mean"], s_va["ir"]
            rep.ic_by_year = {**ic_by_year(ic_tr), **ic_by_year(ic_va)}
            rep.autocorr_1d = factor_autocorr(f_va)
            if library_values:
                rep.max_corr_lib, _ = max_abs_corr(f_va, library_values)
            if self.alpha158:
                rep.max_corr_alpha158, _ = max_abs_corr(f_va, self.alpha158)
            rep.sign_consistent = bool(np.sign(rep.rank_ic_valid) == np.sign(card.expected_sign)) and bool(
                np.sign(rep.rank_ic_train) == np.sign(card.expected_sign))
            rep.causality_ok = self.causality(card.expression)
        except Exception as e:  # keep the loop alive; error is reported to the agent
            rep.error = f"{type(e).__name__}: {e}"
        return rep

    def causality(self, expr: str) -> bool:
        """Dynamic look-ahead test inside Factor-Train (cut = train end - 60 trading days)."""
        start, end = self.data.segment("factor_train")
        cal = self.data.calendar(start, end)
        if len(cal) < 120:
            return True
        cut, ext = cal[-60], cal[-40]
        warm = cal[max(0, len(cal) - 400)]

        def compute(e: str) -> pd.Series:
            return self.data.load_range({"f": expr}, warm, e)["f"]

        ok, _ = check_causality(compute, cut, ext)
        return ok
