"""Factor combination + MetaScorer (the only component besides final_test that reads Meta-Valid).

- ``linear_icir_weights`` / ``combine_linear``: fast, hyper-parameter-free composite used in the gate.
- ``train_lgbm``: final-strategy combiner with fixed params (config), early-stopped on Factor-Valid.
- ``MetaScorer``: returns the *daily* composite RankIC series on Meta-Valid for the gate. The series is
  consumed by core.gate only; the Meta-Agent receives just the scalar result.

Owner: P2 (MetaScorer wiring with P1).
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

from alphagodel.core.data import AccessLevel, DataAccess
from alphagodel.core.evaluator import daily_ic, factor_autocorr, preprocess


def linear_icir_weights(F: pd.DataFrame, y: pd.Series, min_stocks: int = 30) -> pd.Series:
    """w_j = mean(RankIC_j) / std(RankIC_j) on the training segment (sign included)."""
    w = {}
    for c in F.columns:
        ic = daily_ic(F[c], y, "spearman", min_stocks).dropna()
        w[c] = float(ic.mean() / ic.std()) if len(ic) > 5 and ic.std() > 0 else 0.0
    return pd.Series(w)


def combine_linear(F: pd.DataFrame, w: pd.Series) -> pd.Series:
    cols = [c for c in F.columns if c in w.index]
    return (F[cols].fillna(0.0) * w[cols]).sum(axis=1)


def composite_rank_ic(F_train: pd.DataFrame, y_train: pd.Series, F_eval: pd.DataFrame, y_eval: pd.Series,
                      min_stocks: int = 30) -> Tuple[pd.Series, float]:
    """Daily RankIC of the linear-ICIR composite on the eval segment + signal autocorrelation."""
    w = linear_icir_weights(F_train, y_train, min_stocks)
    sig = combine_linear(F_eval, w)
    return daily_ic(sig, y_eval, "spearman", min_stocks), factor_autocorr(sig)


def train_lgbm(F_train: pd.DataFrame, y_train: pd.Series, F_valid: pd.DataFrame, y_valid: pd.Series, params: dict):
    """LightGBM regressor with fixed params; early stopping on Factor-Valid. Returns the booster."""
    import lightgbm as lgb

    p = dict(params)
    rounds = p.pop("num_boost_round", 1000)
    es = p.pop("early_stopping_rounds", 50)
    if "subsample" in p and "subsample_freq" not in p and "bagging_freq" not in p:
        p["subsample_freq"] = 1
    p.setdefault("verbosity", -1)
    tr = pd.concat([F_train, y_train.rename("y")], axis=1).dropna(subset=["y"])
    va = pd.concat([F_valid, y_valid.rename("y")], axis=1).dropna(subset=["y"])
    dtr = lgb.Dataset(tr.drop(columns="y"), tr["y"])
    dva = lgb.Dataset(va.drop(columns="y"), va["y"], reference=dtr)
    return lgb.train(p, dtr, num_boost_round=rounds, valid_sets=[dva], callbacks=[lgb.early_stopping(es, verbose=False)])


class MetaScorer:
    """Scores a factor library on Meta-Valid for the significance gate."""

    def __init__(self, cfg: dict, data: Optional[DataAccess] = None):
        self.cfg = cfg
        self.data = data or DataAccess(cfg, AccessLevel.GATE)
        assert self.data.level == AccessLevel.GATE, "MetaScorer requires GATE access"
        self.min_stocks = cfg["evaluator"].get("min_stocks_per_day", 30)

    def _matrix(self, exprs: Dict[str, str], seg: str) -> pd.DataFrame:
        raw = self.data.load(exprs, seg)
        return pd.DataFrame({c: preprocess(raw[c], self.cfg) for c in raw.columns})

    def _valid_meta_dates(self) -> pd.Index:
        y_mv = self.data.label("meta_valid")
        if y_mv.empty:
            idx = pd.Index([], name="datetime")
            return idx
        if isinstance(y_mv.index, pd.MultiIndex):
            yw = y_mv.astype(float).unstack(level=1)
            counts = yw.notna().sum(axis=1)
            dates = counts[counts >= self.min_stocks].index.sort_values()
        else:
            dates = y_mv.dropna().index.sort_values()
        dates.name = "datetime"
        return dates

    def score(self, exprs: Dict[str, str]) -> Tuple[pd.Series, float]:
        """Return (daily RankIC series on meta_valid, composite autocorrelation).

        When ``exprs`` is empty, returns a zero-baseline Series aligned to valid Meta-Valid trading dates
        and ``autocorr = 1.0`` (zero-turnover flat-cash baseline) so paired gating against a non-empty
        candidate produces a finite Newey-West t-statistic instead of an empty index intersection.
        """
        if not exprs:
            dates = self._valid_meta_dates()
            return pd.Series(0.0, index=dates, dtype=float), 1.0
        F_tr = self._matrix(exprs, "factor_train")
        F_mv = self._matrix(exprs, "meta_valid")
        return composite_rank_ic(F_tr, self.data.label("factor_train"), F_mv, self.data.label("meta_valid"), self.min_stocks)
