"""Tests for M1 PortfolioOrder constraints, empty-order flat-cash contract, and Valid Qlib backtest (T04)."""
from __future__ import annotations

import copy
import numpy as np
import pytest

from alphagodel.agents.portfolio_manager import PortfolioManager
from alphagodel.config import load_config, resolve_path
from alphagodel.core.backtest import (
    OrderConstraintError,
    execute_portfolio_order,
    validate_executable_order,
)
from alphagodel.core.data import AccessLevel, DataAccess, SegmentPermissionError
from alphagodel.core.llm import build_client
from alphagodel.schemas import PortfolioOrder

PRESET_EXPRS = {
    "rev_5d": "-1 * ($close / Ref($close, 5) - 1)",
    "low_vol_20d": "-1 * Std($close / Ref($close, 1) - 1, 20)",
    "abn_vol_5_60": "-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
    "close_vs_vwap": "($close - $vwap) / $vwap",
}


def test_order_constraint_validation_rejects_unsupported_instructions():
    # Compatible equal-weight Top50: 1/50 = 0.02 <= 0.05
    validate_executable_order(
        PortfolioOrder(factors=["rev_5d"], combiner="linear_icir", topk=50, n_drop=5, max_weight=0.05),
        PRESET_EXPRS,
    )

    # Incompatible max_weight: 1/20 = 0.05 > 0.02 -> must raise OrderConstraintError (not silently ignored!)
    with pytest.raises(OrderConstraintError, match="Incompatible max_weight"):
        validate_executable_order(
            PortfolioOrder(factors=["rev_5d"], combiner="linear_icir", topk=20, n_drop=2, max_weight=0.02),
            PRESET_EXPRS,
        )

    # Unknown factor ID -> rejected
    with pytest.raises(OrderConstraintError, match="unknown factor"):
        validate_executable_order(
            PortfolioOrder(factors=["nonexistent_factor"], combiner="linear_icir", topk=50, n_drop=5, max_weight=0.05),
            PRESET_EXPRS,
        )

    # Unsupported combiner -> rejected
    with pytest.raises(OrderConstraintError, match="Unsupported combiner"):
        validate_executable_order(
            PortfolioOrder(factors=["rev_5d"], combiner="magic_weights", topk=50, n_drop=5, max_weight=0.05),
            PRESET_EXPRS,
        )

    # Invalid n_drop > topk -> rejected
    with pytest.raises(OrderConstraintError, match="Invalid n_drop"):
        validate_executable_order(
            PortfolioOrder(factors=["rev_5d"], combiner="linear_icir", topk=30, n_drop=35, max_weight=0.05),
            PRESET_EXPRS,
        )


def test_mock_pm_selects_available_factors_when_library_nonempty(cfg, tmp_path):
    llm = build_client(cfg, tmp_path / "pm.jsonl", None, None, mock=True)
    pm = PortfolioManager(llm)
    lib_stats = [
        {"fid": "rev_5d", "mechanism": "reversal", "expression": PRESET_EXPRS["rev_5d"], "rank_ic_valid": 0.0212},
        {"fid": "close_vs_vwap", "mechanism": "micro", "expression": PRESET_EXPRS["close_vs_vwap"], "rank_ic_valid": -0.0142},
    ]
    order = pm.decide(lib_stats, call_tag="test/pm_nonempty")
    assert order.factors == ["rev_5d", "close_vs_vwap"]
    assert order.combiner == "linear_icir"
    assert order.topk == 50 and order.n_drop == 5 and order.max_weight == 0.05


@pytest.mark.qlib
def test_execute_portfolio_order_empty_notrade_and_nonempty_valid_backtest(tmp_path):
    pytest.importorskip("qlib")
    cfg = load_config("configs/base.yaml")
    if not resolve_path(cfg["data"]["provider_uri"]).is_dir():
        pytest.skip("cn_data missing")

    c = copy.deepcopy(cfg)
    da = DataAccess(c, AccessLevel.INNER)

    # 1) Restricted segment rejected before execution
    with pytest.raises(SegmentPermissionError):
        execute_portfolio_order(
            PortfolioOrder(factors=["rev_5d"], combiner="linear_icir", topk=50, n_drop=5, max_weight=0.05),
            PRESET_EXPRS,
            c,
            data=da,
            eval_segment="meta_valid",
        )

    # 2) Empty factors=[] -> explicit no-trade cash result (0 return, 0 turnover, strategy_nav == 1.0)
    res_empty = execute_portfolio_order(
        PortfolioOrder(factors=[], combiner="linear_icir", topk=50, n_drop=5, max_weight=0.05),
        PRESET_EXPRS,
        c,
        data=da,
        eval_segment="factor_valid",
    )
    assert res_empty.no_trade is True
    assert len(res_empty.report) == 481
    assert res_empty.metrics["annualized_return"] == 0.0
    assert res_empty.metrics["annualized_turnover"] == 0.0
    assert np.allclose(res_empty.report["strategy_nav"].to_numpy(), 1.0)

    # 3) Non-empty Mock PM order -> signal -> Valid Qlib backtest -> NAV & 8 metrics
    llm = build_client(c, tmp_path / "pm_qlib.jsonl", None, None, mock=True)
    pm = PortfolioManager(llm)
    order = pm.decide(
        [{"fid": k, "mechanism": "m", "expression": v, "rank_ic_valid": 0.02} for k, v in PRESET_EXPRS.items()],
        call_tag="m1/pm",
    )
    assert order.factors == list(PRESET_EXPRS.keys())
    res_bt = execute_portfolio_order(order, PRESET_EXPRS, c, data=da, eval_segment="factor_valid")
    assert res_bt.no_trade is False
    assert len(res_bt.report) == 481
    for col in ("strategy_nav", "bench_nav", "excess_nav"):
        assert col in res_bt.report.columns
        assert res_bt.report[col].notna().all()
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
    assert set(res_bt.metrics.keys()) == expected_keys
    assert all(np.isfinite(v) for v in res_bt.metrics.values())
