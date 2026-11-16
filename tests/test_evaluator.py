"""Unit tests for Evaluator, cross-sectional processing, and vectorized IC metrics (owner P2).

Verifies:
1. Evaluator cache fingerprinting (preprocessing parameter changes invalidate in-memory cache).
2. FIFO eviction of Evaluator cache (bounded at 128 items).
3. Precision comparison of daily_ic, factor_autocorr, cs_winsorize_mad against naive daily loops
   across edge cases (ties, asynchronous NaNs, constant cross-sections, long lags). All <= 1e-12.
"""
from __future__ import annotations

import copy
import numpy as np
import pandas as pd
import pytest
from scipy import stats

from alphagodel.core.evaluator import (
    Evaluator,
    cs_winsorize_mad,
    cs_zscore,
    daily_ic,
    factor_autocorr,
    preprocess,
)
from alphagodel.synthetic import synthetic_series, _SEG_DATES


def test_evaluator_memory_cache_invalidation():
    """Modifying evaluator preprocessing configs (zscore, winsorize) must yield updated values."""
    cfg = {
        "evaluator": {"winsorize": "mad", "mad_k": 5.0, "zscore": True, "min_stocks_per_day": 5},
        "data": {"market": "csi300", "cache_dir": "runs/_cache"},
    }

    class MockDataAccess:
        def __init__(self):
            self.level = "inner"
            self.market = "csi300"
            self.calls = 0

        def load(self, exprs, seg, market=None):
            self.calls += 1
            dates = pd.bdate_range("2020-01-01", periods=10)
            stocks = ["SH600000", "SH600001", "SH600002"]
            idx = pd.MultiIndex.from_product([dates, stocks], names=["datetime", "instrument"])
            # Return raw series with known values
            return pd.DataFrame({"f": pd.Series(np.arange(len(idx), dtype=float) * 10.0, index=idx)})

    mock_da = MockDataAccess()
    ev = Evaluator(cfg, mock_da)

    s1 = ev.factor_values("test_expr", "factor_valid")
    assert mock_da.calls == 1

    # Second query with identical config hits cache (no new load)
    s2 = ev.factor_values("test_expr", "factor_valid")
    assert mock_da.calls == 1
    pd.testing.assert_series_equal(s1, s2)

    # Change zscore: False -> must produce different values and trigger recomputation
    cfg["evaluator"]["zscore"] = False
    s3 = ev.factor_values("test_expr", "factor_valid")
    assert mock_da.calls == 2
    assert not np.allclose(s1.dropna(), s3.dropna())


def test_evaluator_fifo_cache_bounded():
    """Cache must maintain FIFO upper bound of 128 items when querying many distinct expressions."""
    cfg = {
        "evaluator": {"winsorize": "none", "zscore": False, "min_stocks_per_day": 5},
        "data": {"market": "csi300", "cache_dir": "runs/_cache"},
    }

    class CheapMockData:
        def __init__(self):
            self.level = "inner"
            self.market = "csi300"
            dates = pd.bdate_range("2020-01-01", periods=3)
            idx = pd.MultiIndex.from_product([dates, ["S1", "S2"]], names=["datetime", "instrument"])
            self.df = pd.DataFrame({"f": pd.Series(1.0, index=idx)})

        def load(self, exprs, seg, market=None):
            return self.df

    ev = Evaluator(cfg, CheapMockData())
    for i in range(200):
        ev.factor_values(f"expr_{i}", "factor_valid")

    assert len(ev._val_cache) == 128
    # First key should be expr_72
    first_key = next(iter(ev._val_cache))
    assert first_key[0] == "expr_72"


# ---------------- Naive Reference Implementations for Precision Benchmarking ----------------
def _naive_daily_ic(f: pd.Series, y: pd.Series, method: str = "spearman", min_stocks: int = 30) -> pd.Series:
    dates = sorted(set(f.index.get_level_values(0)).intersection(y.index.get_level_values(0)))
    records = {}
    for d in dates:
        fd = f.xs(d, level=0).dropna()
        yd = y.xs(d, level=0).dropna()
        common = fd.index.intersection(yd.index)
        if len(common) < min_stocks:
            continue
        fv = fd.loc[common].to_numpy(dtype=float)
        yv = yd.loc[common].to_numpy(dtype=float)
        # Check non-constant
        if fv.max() == fv.min() or yv.max() == yv.min():
            continue
        if method == "spearman":
            r, _ = stats.spearmanr(fv, yv)
        else:
            r, _ = stats.pearsonr(fv, yv)
        if np.isfinite(r):
            records[d] = float(r)
    s = pd.Series(records, dtype=float)
    s.index.name = "datetime"
    return s


def _naive_daily_autocorr(f: pd.Series, lag: int = 1) -> float:
    dates = sorted(f.index.get_level_values("datetime").unique())
    if len(dates) <= lag:
        return float("nan")
    corrs = []
    for i in range(lag, len(dates)):
        d_cur, d_prev = dates[i], dates[i - lag]
        c_cur = f.xs(d_cur, level="datetime").dropna()
        c_prev = f.xs(d_prev, level="datetime").dropna()
        # Rank independently on full cross-section
        rk_cur = c_cur.rank(pct=True)
        rk_prev = c_prev.rank(pct=True)
        common = rk_cur.index.intersection(rk_prev.index)
        if len(common) < 2:
            continue
        v_cur = rk_cur.loc[common].to_numpy()
        v_prev = rk_prev.loc[common].to_numpy()
        if v_cur.max() == v_cur.min() or v_prev.max() == v_prev.min():
            continue
        r, _ = stats.pearsonr(v_cur, v_prev)
        if np.isfinite(r):
            corrs.append(r)
    return float(np.mean(corrs)) if corrs else float("nan")


def _naive_daily_mad(s: pd.Series, k: float = 5.0) -> pd.Series:
    pieces = []
    for d, g in s.groupby(level="datetime"):
        vals = g.to_numpy(dtype=float)
        med = np.nanmedian(vals)
        mad = np.nanmedian(np.abs(vals - med))
        if np.isfinite(mad) and mad > 0:
            half = k * 1.4826 * mad
            clipped = np.clip(vals, med - half, med + half)
            pieces.append(pd.Series(clipped, index=g.index))
        else:
            pieces.append(g)
    return pd.concat(pieces).sort_index()


def test_vectorized_metrics_precision():
    """Assert vectorized daily_ic, factor_autocorr, cs_winsorize_mad match naive loops within <= 1e-12."""
    dates = pd.bdate_range("2020-01-01", periods=20)
    stocks = [f"STK_{i:03d}" for i in range(50)]
    idx = pd.MultiIndex.from_product([dates, stocks], names=["datetime", "instrument"])

    rng = np.random.default_rng(123)
    f_arr = rng.standard_normal(len(idx))
    y_arr = rng.standard_normal(len(idx))

    # Inject ties
    f_arr[0:5] = 1.234
    # Inject async NaNs
    f_arr[10:15] = np.nan
    y_arr[12:18] = np.nan
    # Inject constant day
    f_arr[len(stocks):2*len(stocks)] = 42.0

    f = pd.Series(f_arr, index=idx)
    y = pd.Series(y_arr, index=idx)

    # 1. daily_ic Spearman
    ic_vec_sp = daily_ic(f, y, method="spearman", min_stocks=20)
    ic_naive_sp = _naive_daily_ic(f, y, method="spearman", min_stocks=20)
    common_idx = ic_vec_sp.index.intersection(ic_naive_sp.index)
    assert len(common_idx) > 10
    max_err_sp = (ic_vec_sp.loc[common_idx] - ic_naive_sp.loc[common_idx]).abs().max()
    assert max_err_sp <= 1e-12, f"Spearman daily_ic error: {max_err_sp}"

    # 2. daily_ic Pearson
    ic_vec_pe = daily_ic(f, y, method="pearson", min_stocks=20)
    ic_naive_pe = _naive_daily_ic(f, y, method="pearson", min_stocks=20)
    common_idx_pe = ic_vec_pe.index.intersection(ic_naive_pe.index)
    max_err_pe = (ic_vec_pe.loc[common_idx_pe] - ic_naive_pe.loc[common_idx_pe]).abs().max()
    assert max_err_pe <= 1e-12, f"Pearson daily_ic error: {max_err_pe}"

    # 3. factor_autocorr lag 1
    ac_vec = factor_autocorr(f, lag=1)
    ac_naive = _naive_daily_autocorr(f, lag=1)
    assert abs(ac_vec - ac_naive) <= 1e-12, f"Autocorr error: {abs(ac_vec - ac_naive)}"

    # Long lag exceeding length -> NaN
    assert np.isnan(factor_autocorr(f, lag=50))

    # 4. cs_winsorize_mad
    mad_vec = cs_winsorize_mad(f, k=3.0)
    mad_naive = _naive_daily_mad(f, k=3.0)
    max_err_mad = (mad_vec.dropna() - mad_naive.dropna()).abs().max()
    assert max_err_mad <= 1e-12, f"MAD winsorize error: {max_err_mad}"
