"""Factor evaluation (Factor-Train / Factor-Valid only) -> FactorReport.

Pure-pandas metric functions are implemented and unit-tested on synthetic data. ``Evaluator`` wires them
to ``DataAccess(INNER)`` and consumes core's unified ``SegmentIdentity`` + ``PreprocessIdentity`` for both
factor and label caches so configuration or dataset changes never reuse stale values.

All factor / label objects are pandas Series indexed by (datetime, instrument).

Owner: P2 (repaired in T03R).
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from alphagodel.core import dsl
from alphagodel.core.causality import check_causality
from alphagodel.core.data import AccessLevel, DataAccess, PreprocessIdentity
from alphagodel.schemas import FactorCard, FactorReport

_VAL_CACHE_MAX_ITEMS = 128
_LABEL_CACHE_MAX_ITEMS = 32


# ---------------------------------------------------------------- cross-sectional processing
def cs_winsorize_mad(s: pd.Series, k: float = 5.0) -> pd.Series:
    if s.empty:
        return s
    s64 = s.astype(float)
    med = s64.groupby(level="datetime").transform("median")
    mad = (s64 - med).abs().groupby(level="datetime").transform("median")
    valid = np.isfinite(mad) & (mad > 0)
    half = k * 1.4826 * mad
    return s64.clip(lower=med - half, upper=med + half).where(valid, s64)


def cs_zscore(s: pd.Series) -> pd.Series:
    if s.empty:
        return s
    s64 = s.astype(float)
    g = s64.groupby(level="datetime")
    return (s64 - g.transform("mean")) / g.transform("std").replace(0, np.nan)


def preprocess(s: pd.Series, cfg: dict) -> pd.Series:
    ev = cfg.get("evaluator", {})
    s = s.replace([np.inf, -np.inf], np.nan)
    if ev.get("winsorize", "mad") == "mad":
        s = cs_winsorize_mad(s, ev.get("mad_k", 5.0))
    if ev.get("zscore", True):
        s = cs_zscore(s)
    return s


# ---------------------------------------------------------------- IC metrics
def _row_corr(a: pd.DataFrame, b: pd.DataFrame, min_n: int = 2) -> pd.Series:
    """Vectorised row-wise Pearson correlation over jointly non-NaN entries."""
    valid = a.notna() & b.notna()
    n = valid.sum(axis=1)
    a_m = a.where(valid)
    b_m = b.where(valid)
    non_const = (a_m.max(axis=1) > a_m.min(axis=1)) & (b_m.max(axis=1) > b_m.min(axis=1)) & (n >= min_n)
    da = a_m.sub(a_m.mean(axis=1), axis=0)
    db = b_m.sub(b_m.mean(axis=1), axis=0)
    den = np.sqrt((da * da).sum(axis=1, min_count=1) * (db * db).sum(axis=1, min_count=1))
    return (da * db).sum(axis=1, min_count=1) / den.where(non_const & (den > 0))


def daily_ic(f: pd.Series, y: pd.Series, method: str = "spearman", min_stocks: int = 30) -> pd.Series:
    if f.empty or y.empty:
        return pd.Series(dtype=float)
    fw = f.astype(float).unstack(level=1)
    yw = y.astype(float).unstack(level=1)
    fw, yw = fw.align(yw, join="inner")
    valid = fw.notna() & yw.notna()
    keep = valid.sum(axis=1) >= min_stocks
    if not keep.any():
        return pd.Series(dtype=float)
    fw = fw.loc[keep].where(valid.loc[keep])
    yw = yw.loc[keep].where(valid.loc[keep])
    if method == "spearman":
        fw = fw.rank(axis=1)
        yw = yw.rank(axis=1)
    out = _row_corr(fw, yw, min_n=max(2, min_stocks)).sort_index()
    out.index.name = "datetime"
    return out


def ic_summary(ic: pd.Series) -> Dict[str, float]:
    ic = ic.dropna()
    if ic.empty:
        return {"mean": float("nan"), "std": float("nan"), "ir": float("nan"), "n": 0}
    std = float(ic.std())
    return {"mean": float(ic.mean()), "std": std, "ir": float(ic.mean() / std) if std > 0 else float("nan"), "n": int(len(ic))}


def top_k_long_excess(f: pd.Series, y: pd.Series, k: int = 50, min_stocks: int = 30) -> pd.Series:
    """Daily equal-weight Top-K long-only excess return over the cross-sectional universe mean.

    Decouples pure A-share long-side alpha from short-side crash detection without touching any backtest state.
    """
    if f.empty or y.empty or k < 1:
        return pd.Series(dtype=float)
    fw = f.astype(float).unstack(level=1)
    yw = y.astype(float).unstack(level=1)
    fw, yw = fw.align(yw, join="inner")
    valid = fw.notna() & yw.notna()
    keep = valid.sum(axis=1) >= min_stocks
    if not keep.any():
        return pd.Series(dtype=float)
    fw = fw.loc[keep].where(valid.loc[keep])
    yw = yw.loc[keep].where(valid.loc[keep])
    # Rank descending (1 = highest factor score); select top-k each day
    ranks = fw.rank(axis=1, ascending=False, method="first")
    in_top = ranks <= float(k)
    top_mean = yw.where(in_top).mean(axis=1)
    univ_mean = yw.mean(axis=1)
    out = (top_mean - univ_mean).dropna().sort_index()
    out.index.name = "datetime"
    return out


def top_k_summary(excess: pd.Series) -> Dict[str, float]:
    ex = excess.dropna()
    if ex.empty:
        return {"mean_daily": float("nan"), "ann_excess": float("nan"), "ir": float("nan"), "hit_rate": float("nan"), "n": 0}
    mu = float(ex.mean())
    std = float(ex.std())
    return {
        "mean_daily": mu,
        "ann_excess": mu * 252.0,
        "ir": float(mu / std) if std > 0 else float("nan"),
        "hit_rate": float((ex > 0).mean()),
        "n": int(len(ex)),
    }


def ic_by_year(ic: pd.Series) -> Dict[str, float]:
    ic = ic.dropna()
    if ic.empty:
        return {}
    return {str(k): round(float(v), 5) for k, v in ic.groupby(pd.DatetimeIndex(ic.index).year).mean().items()}


def factor_autocorr(f: pd.Series, lag: int = 1) -> float:
    """Mean cross-sectional rank autocorrelation between t and t-lag (turnover proxy; high = slow)."""
    if f.empty:
        return float("nan")
    wide = f.astype(float).unstack("instrument").sort_index().rank(axis=1, pct=True)
    if len(wide) <= lag:
        return float("nan")
    cur = wide.iloc[lag:]
    prev = wide.shift(lag).iloc[lag:]
    corrs = _row_corr(cur, prev, min_n=2).dropna()
    return float(corrs.mean()) if not corrs.empty else float("nan")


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
        self._label: Dict[tuple, pd.Series] = {}
        self._val_cache: Dict[tuple, pd.Series] = {}

    def _segment_key(self, seg: str) -> Any:
        if isinstance(self.data, DataAccess) or hasattr(self.data, "segment_identity"):
            return self.data.segment_identity(seg)
        dcfg_sig = json.dumps(self.cfg.get("data", {}), sort_keys=True, default=str)
        return ("mock_data", id(self.data), str(getattr(self.data, "market", "")), dcfg_sig, seg)

    def label(self, seg: str) -> pd.Series:
        lkey = (seg, self._segment_key(seg))
        if lkey not in self._label:
            if len(self._label) >= _LABEL_CACHE_MAX_ITEMS:
                self._label.pop(next(iter(self._label)))
            self._label[lkey] = self.data.label(seg)
        return self._label[lkey]

    def factor_values(self, expr: str, seg: str) -> pd.Series:
        prep_id = PreprocessIdentity.from_config(self.cfg)
        key = (expr, seg, self._segment_key(seg), prep_id)
        if key not in self._val_cache:
            if len(self._val_cache) >= _VAL_CACHE_MAX_ITEMS:
                self._val_cache.pop(next(iter(self._val_cache)))
            self._val_cache[key] = preprocess(self.data.load({"f": expr}, seg)["f"], self.cfg)
        return self._val_cache[key]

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
