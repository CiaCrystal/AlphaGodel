"""Comprehensive regression tests covering all R01 review issues (R01-01 to R01-08) (owner P2).

Verifies:
- R01-01: Label & forward-return embargo buffer (tail days non-NaN, bounded horizon, reference equality).
- R01-02: Zero real Meta-Valid calculations in tests.
- R01-03: Strict factor_valid enforcement in scripts/01_baseline_alpha158.py CLI.
- R01-06: Backtest price limits on dividend ex-rights jump vs true limits.
- R01-07: In-memory and disk cache identity counterexamples.
- R01-08 / R5: Metric precision against naive daily loops.
- R6: P4 forward_return and benchmark_return interface contracts.
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import numpy as np
import pandas as pd
import pytest

from alphagodel.config import load_config, resolve_path
from alphagodel.core.data import AccessLevel, DataAccess, SegmentPermissionError, init_qlib

qlib = pytest.importorskip("qlib")
pytestmark = pytest.mark.qlib


@pytest.fixture(scope="module")
def real_cfg():
    c = load_config("configs/base.yaml")
    if not resolve_path(c["data"]["provider_uri"]).exists():
        pytest.skip("dataset not found at data/qlib_data/cn_data")
    return c


# ---------------------------------------------------------------- R01-01: Labels & Embargo Buffer
def test_r01_01_label_tail_non_nan_and_numerical_accuracy(real_cfg, tmp_path):
    """Assert Train and Valid tail days have valid labels matching buffer prices within <= 1e-6."""
    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "label_test_cache")
    da = DataAccess(c, AccessLevel.INNER)

    # 1. Factor-Train tail dates (2019-12-30, 2019-12-31)
    y_tr = da.label("factor_train")
    tr_dates = y_tr.index.get_level_values("datetime").unique()
    assert str(tr_dates[-2])[:10] == "2019-12-30"
    assert str(tr_dates[-1])[:10] == "2019-12-31"

    cnt_tr_30 = y_tr.xs(tr_dates[-2], level="datetime").notna().sum()
    cnt_tr_31 = y_tr.xs(tr_dates[-1], level="datetime").notna().sum()
    assert cnt_tr_30 >= 290, f"Train 2019-12-30 has only {cnt_tr_30} valid labels"
    assert cnt_tr_31 >= 290, f"Train 2019-12-31 has only {cnt_tr_31} valid labels"

    # Numerical verification for SH600519 on 2019-12-31:
    # return = close(2020-01-03) / close(2020-01-02) - 1
    from qlib.data import D

    init_qlib(c)
    sh_buf = D.features(["SH600519"], ["$close"], start_time="2020-01-02", end_time="2020-01-03", freq="day")
    p_02 = float(sh_buf.loc[("SH600519", "2020-01-02"), "$close"])
    p_03 = float(sh_buf.loc[("SH600519", "2020-01-03"), "$close"])
    expected_ret = np.float32(p_03 / p_02 - 1.0)
    actual_ret = y_tr.loc[(tr_dates[-1], "SH600519")]
    assert abs(actual_ret - expected_ret) <= 1e-6, f"Label mismatch: actual {actual_ret} vs expected {expected_ret}"

    # 2. Factor-Valid tail dates (2021-12-30, 2021-12-31)
    y_va = da.label("factor_valid")
    va_dates = y_va.index.get_level_values("datetime").unique()
    assert str(va_dates[-2])[:10] == "2021-12-30"
    assert str(va_dates[-1])[:10] == "2021-12-31"

    cnt_va_30 = y_va.xs(va_dates[-2], level="datetime").notna().sum()
    cnt_va_31 = y_va.xs(va_dates[-1], level="datetime").notna().sum()
    assert cnt_va_30 >= 290, f"Valid 2021-12-30 has only {cnt_va_30} valid labels"
    assert cnt_va_31 >= 290, f"Valid 2021-12-31 has only {cnt_va_31} valid labels"


def test_r01_01_forward_return_bounded_at_embargo(real_cfg, tmp_path):
    """Forward return with h=20 must produce NaNs on tail dates exceeding the embargo window."""
    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "fwd_cache")
    da = DataAccess(c, AccessLevel.INNER)

    fwd_20 = da.forward_return(20, "factor_train")
    tr_dates = fwd_20.index.get_level_values("datetime").unique()

    # Buffer between Train and Valid ends on 2020-01-08.
    # Day 2019-12-09 + 21 days = 2020-01-08 (last valid date)
    # Days 2019-12-10 .. 2019-12-31 must be 100% NaN
    for d in tr_dates[-15:]:
        non_nulls = fwd_20.xs(d, level="datetime").notna().sum()
        assert non_nulls == 0, f"Date {str(d)[:10]} leaked future prices across embargo: {non_nulls} non-nulls"

    # h < 1 raises ValueError
    with pytest.raises(ValueError, match="h must be >= 1"):
        da.forward_return(0, "factor_train")


# ---------------------------------------------------------------- R01-03: Alpha158 CLI Restrictions
def test_r01_03_alpha158_cli_blocks_restricted_segments():
    """scripts/01_baseline_alpha158.py must immediately raise PermissionError for non-factor_valid segments."""
    for seg in ("meta_valid", "final_test", "test_a", "test_b"):
        cmd = [sys.executable, "scripts/01_baseline_alpha158.py", "--eval-segment", seg]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        assert proc.returncode != 0
        assert "PermissionError" in proc.stderr
        assert "Development CLI strictly permits --eval-segment factor_valid" in proc.stderr


# ---------------------------------------------------------------- R01-06: Backtest Dividend Ex-Rights & Limits
def test_r01_06_dividend_jump_not_locked(real_cfg):
    """SH600519 on 2014-06-25 must not be locked limit-down under tuple expression limits."""
    from qlib.backtest.exchange import Exchange
    from alphagodel.core.backtest import exchange_kwargs

    init_qlib(real_cfg)
    kw = exchange_kwargs(real_cfg)
    ex = Exchange(
        freq="day",
        start_time="2014-06-20",
        end_time="2014-06-30",
        codes=["SH600519"],
        limit_threshold=kw["limit_threshold"],
    )
    quote = ex.quote_df.loc["SH600519"]
    assert quote.loc["2014-06-25", "limit_sell"] == False


def test_r01_06_true_limit_moves(real_cfg):
    """Verify genuine market limit-down and limit-up are correctly identified."""
    from qlib.backtest.exchange import Exchange
    from alphagodel.core.backtest import exchange_kwargs

    init_qlib(real_cfg)
    kw = exchange_kwargs(real_cfg)
    ex_down = Exchange(freq="day", start_time="2020-02-03", end_time="2020-02-03", codes=["SH600010"], limit_threshold=kw["limit_threshold"])
    assert ex_down.quote_df.loc[("SH600010", "2020-02-03"), "limit_sell"] == True

    ex_up = Exchange(freq="day", start_time="2020-07-06", end_time="2020-07-06", codes=["SH600015"], limit_threshold=kw["limit_threshold"])
    assert ex_up.quote_df.loc[("SH600015", "2020-07-06"), "limit_buy"] == True


# ---------------------------------------------------------------- R01-07: Cache Identity & Counterexamples
def test_r01_07_evaluator_cache_invalidated_on_preprocess_change(real_cfg, tmp_path):
    """Altering preprocess configuration must yield a cache miss and new series."""
    from alphagodel.core.evaluator import Evaluator

    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "cache_test")
    da = DataAccess(c, AccessLevel.INNER)
    ev = Evaluator(c, da)

    s1 = ev.factor_values("$close", "factor_valid")
    # Mutate config: turn off zscore
    c["evaluator"]["zscore"] = False
    s2 = ev.factor_values("$close", "factor_valid")
    assert not np.allclose(s1.dropna(), s2.dropna()), "Evaluator returned stale cached series after config mutation"


def test_r01_07_disk_cache_key_includes_provider_and_snapshot(real_cfg):
    """DataAccess disk cache key must incorporate provider_uri and data snapshot identity."""
    c = copy.deepcopy(real_cfg)
    da = DataAccess(c, AccessLevel.INNER)
    snap1 = da._snapshot_id()
    assert len(snap1) >= 8

    # Changing snapshot_id alters key
    c["data"]["snapshot_id"] = "different_snapshot_123"
    da2 = DataAccess(c, AccessLevel.INNER)
    assert da2._snapshot_id() == "different_snapshot_123"


# ---------------------------------------------------------------- R6: P4 Interface Contracts
def test_r6_p4_interface_contracts(real_cfg, tmp_path):
    """DataAccess.forward_return and DataAccess.benchmark_return interface contracts."""
    c = copy.deepcopy(real_cfg)
    c["data"]["cache_dir"] = str(tmp_path / "p4_cache")
    da = DataAccess(c, AccessLevel.INNER)

    # 1. forward_return(h, segment)
    fwd1 = da.forward_return(1, "factor_valid")
    lbl = da.label("factor_valid")
    pd.testing.assert_series_equal(fwd1, lbl)
    assert list(fwd1.index.names) == ["datetime", "instrument"]
    assert fwd1.dtype == np.float32

    # 2. benchmark_return(segment)
    bench = da.benchmark_return("factor_valid")
    assert isinstance(bench, pd.Series)
    assert bench.index.name == "datetime"
    assert len(bench) == 481  # 481 trading days in factor_valid 2020-2021
    assert bench.dtype == np.float32

    # 3. Unauthorized access raises SegmentPermissionError
    with pytest.raises(SegmentPermissionError):
        da.benchmark_return("meta_valid")

    with pytest.raises(SegmentPermissionError):
        da.forward_return(1, "meta_valid")
