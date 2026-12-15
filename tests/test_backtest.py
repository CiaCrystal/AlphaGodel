"""Backtest metrics, exchange configuration and Qlib price-limit checks."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from alphagodel.core.backtest import compute_metrics, exchange_kwargs
from alphagodel.core.data import init_qlib


def test_exchange_kwargs_tuple_conversion(cfg):
    cfg["backtest"]["limit_threshold"] = 0.095
    kw = exchange_kwargs(cfg)
    assert isinstance(kw["limit_threshold"], tuple)
    assert len(kw["limit_threshold"]) == 2
    assert "Gt(($close/Ref($close, 1)) - 1, 0.095)" in kw["limit_threshold"][0]
    assert "Lt(($close/Ref($close, 1)) - 1, -0.095)" in kw["limit_threshold"][1]
    assert kw["deal_price"] == "close"
    assert kw["open_cost"] == 0.0005
    assert kw["close_cost"] == 0.0015
    assert kw["min_cost"] == 5


@pytest.mark.qlib
def test_dividend_jump_not_locked_limit_down(real_cfg):
    """An ex-rights price jump should not block sales on adjusted returns."""
    from qlib.backtest.exchange import Exchange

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
    # 2014-06-25 ex-rights date
    row_ex = quote.loc["2014-06-25"]
    assert row_ex["limit_sell"] == False, "ex-rights price jump falsely triggered limit-down sell block"
    assert row_ex["limit_buy"] == False


@pytest.mark.qlib
def test_true_limit_up_down(real_cfg):
    """Verify genuine market limit-down and limit-up flags."""
    from qlib.backtest.exchange import Exchange

    init_qlib(real_cfg)
    kw = exchange_kwargs(real_cfg)

    # True limit down: SH600010 on 2020-02-03 (COVID market reopening, -9.6%)
    ex_down = Exchange(
        freq="day",
        start_time="2020-02-03",
        end_time="2020-02-03",
        codes=["SH600010"],
        limit_threshold=kw["limit_threshold"],
    )
    assert ex_down.quote_df.loc[("SH600010", "2020-02-03"), "limit_sell"] == True
    assert ex_down.quote_df.loc[("SH600010", "2020-02-03"), "limit_buy"] == False

    # True limit up: SH600015 on 2020-07-06 (+9.7%)
    ex_up = Exchange(
        freq="day",
        start_time="2020-07-06",
        end_time="2020-07-06",
        codes=["SH600015"],
        limit_threshold=kw["limit_threshold"],
    )
    assert ex_up.quote_df.loc[("SH600015", "2020-07-06"), "limit_buy"] == True
    assert ex_up.quote_df.loc[("SH600015", "2020-07-06"), "limit_sell"] == False


@pytest.mark.qlib
def test_compute_metrics_keys():
    """Verify compute_metrics produces required 8 financial metric keys from a synthetic daily report."""
    pytest.importorskip("qlib")
    dates = pd.bdate_range("2020-01-01", periods=100)
    rng = np.random.default_rng(42)
    ret = pd.Series(rng.normal(0.001, 0.01, len(dates)), index=dates)
    bench = pd.Series(rng.normal(0.0005, 0.008, len(dates)), index=dates)
    cost = pd.Series(0.0001, index=dates)
    turnover = pd.Series(0.1, index=dates)
    report = pd.DataFrame({"return": ret, "bench": bench, "cost": cost, "turnover": turnover}, index=dates)

    metrics = compute_metrics(report)
    expected_keys = {
        "excess_annualized_return",
        "information_ratio",
        "excess_max_drawdown",
        "annualized_return",
        "sharpe",
        "max_drawdown",
        "annualized_turnover",
        "win_rate_vs_bench",
    }
    assert expected_keys.issubset(set(metrics.keys()))
    assert np.isfinite(metrics["excess_annualized_return"])
    assert np.isfinite(metrics["annualized_turnover"])
