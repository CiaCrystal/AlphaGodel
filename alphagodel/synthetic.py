"""Synthetic stand-ins for the Qlib-backed components (offline dev, CI and smoke tests; zero data/LLM cost).

Numbers are pseudo-random but deterministic in the expression text, so runs are reproducible.
NEVER use these for reported results.
"""
from __future__ import annotations

import hashlib
from typing import Dict, Tuple

import numpy as np
import pandas as pd

from alphagodel.core import dsl
from alphagodel.schemas import FactorCard, FactorReport
from alphagodel.tools.context import ToolContext

_SEG_DATES = {
    "factor_train": pd.bdate_range("2018-01-01", periods=240),
    "factor_valid": pd.bdate_range("2020-01-01", periods=160),
    "meta_valid": pd.bdate_range("2022-01-01", periods=240),
}
_INSTR = [f"SH600{i:03d}" for i in range(60)]


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16)


def synthetic_series(expr: str, seg: str) -> pd.Series:
    dates = _SEG_DATES[seg]
    rng = np.random.default_rng(_seed(expr, seg))
    idx = pd.MultiIndex.from_product([dates, _INSTR], names=["datetime", "instrument"])
    return pd.Series(rng.standard_normal(len(idx)), index=idx)


class SyntheticEvaluator:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    def evaluate(self, card: FactorCard, library_exprs: Dict[str, str] | None = None) -> FactorReport:
        chk = dsl.check_with_config(card.expression, self.cfg)
        rep = FactorReport(fid=card.fid, ast_depth=chk.depth, n_ops=chk.n_ops)
        if not chk.ok:
            rep.error = "; ".join(chk.errors)
            rep.causality_ok = not chk.lookahead
            return rep
        rng = np.random.default_rng(_seed(card.expression))
        base = rng.normal(0.0, 0.03)
        rep.rank_ic_train = base + rng.normal(0, 0.005)
        rep.rank_ic_valid = base + rng.normal(0, 0.01)
        rep.ic_train, rep.ic_valid = rep.rank_ic_train * 0.9, rep.rank_ic_valid * 0.9
        rep.icir_train = rep.rank_ic_train / 0.1
        rep.icir_valid = rep.rank_icir_valid = rep.rank_ic_valid / 0.1
        rep.ic_by_year = {"2018": round(rep.rank_ic_train, 4), "2020": round(rep.rank_ic_valid, 4)}
        rep.autocorr_1d = float(rng.uniform(0.3, 0.95))
        rep.max_corr_lib = max([dsl.subtree_similarity(card.expression, e) for e in (library_exprs or {}).values()] or [0.0])
        rep.sign_consistent = bool(np.sign(rep.rank_ic_valid) == np.sign(card.expected_sign) == np.sign(rep.rank_ic_train))
        return rep


def synthetic_tool_ctx_factory(expr: str, lib_exprs: Dict[str, str]) -> ToolContext:
    def bench(seg: str) -> pd.Series:
        rng = np.random.default_rng(_seed("bench", seg))
        return pd.Series(rng.normal(0, 0.01, len(_SEG_DATES[seg])), index=_SEG_DATES[seg])

    return ToolContext(synthetic_series, expr, lib_exprs, bench, None)


def synthetic_scorer(exprs: Dict[str, str]) -> Tuple[pd.Series, float]:
    """Daily 'RankIC' on a fake Meta-Valid: noise + a small deterministic contribution per factor."""
    dates = _SEG_DATES["meta_valid"]
    rng = np.random.default_rng(1234)
    ic = rng.normal(0.0, 0.08, len(dates))
    for e in exprs.values():
        r = np.random.default_rng(_seed("contrib", e))
        ic = ic + r.normal(r.normal(0.002, 0.004), 0.01, len(dates))
    return pd.Series(ic, index=dates), 0.8
