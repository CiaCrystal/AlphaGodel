"""Qlib portfolio backtest (TopkDropoutStrategy), PortfolioOrder execution & financial metrics.

Owner: P2 (extended with P1 in T04 for PortfolioOrder execution & constraint enforcement).
Verified against Qlib 0.9.7 on the local cn_data dataset.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from alphagodel.core.data import AccessLevel, DataAccess, init_qlib
from alphagodel.schemas import PortfolioOrder


class OrderConstraintError(ValueError):
    """Raised when a PortfolioOrder specifies unsupported or inconsistent execution constraints."""


@dataclass
class BacktestResult:
    report: pd.DataFrame                           # Qlib report_normal + cumulative NAV columns
    metrics: Dict[str, float] = field(default_factory=dict)
    positions: Optional[Any] = None
    no_trade: bool = False
    signal: Optional[pd.Series] = None
    factor_weights: Optional[Dict[str, float]] = None


def exchange_kwargs(cfg: dict) -> Dict[str, Any]:
    b = cfg["backtest"]
    lt = b["limit_threshold"]
    if isinstance(lt, (int, float)):
        th = float(lt)
        limit_threshold = (f"Gt(($close/Ref($close, 1)) - 1, {th})", f"Lt(($close/Ref($close, 1)) - 1, -{th})")
    else:
        limit_threshold = lt
    return {
        "limit_threshold": limit_threshold,
        "deal_price": b["deal_price"],
        "open_cost": b["open_cost"],
        "close_cost": b["close_cost"],
        "min_cost": b["min_cost"],
    }


def attach_nav_columns(report: pd.DataFrame) -> pd.DataFrame:
    """Return copy of daily report with cumulative ``strategy_nav``, ``bench_nav``, and ``excess_nav``."""
    rep = report.copy()
    net = rep["return"].astype(float) - rep["cost"].astype(float)
    bench = rep["bench"].astype(float)
    excess = net - bench
    rep["strategy_nav"] = (1.0 + net).cumprod()
    rep["bench_nav"] = (1.0 + bench).cumprod()
    rep["excess_nav"] = (1.0 + excess).cumprod()
    return rep


def _clean_metric(val: Any, zero_if_nan: bool = False) -> float:
    f = float(val)
    if not math.isfinite(f):
        return 0.0 if zero_if_nan else float("nan")
    return f


def compute_metrics(report: pd.DataFrame) -> Dict[str, float]:
    """Annualised metrics from a Qlib daily report (252 trading days)."""
    from qlib.contrib.evaluate import risk_analysis

    out: Dict[str, float] = {}
    net = report["return"].astype(float) - report["cost"].astype(float)
    excess = net - report["bench"].astype(float)
    ra = risk_analysis(excess, freq="day")["risk"]
    out.update({
        "excess_annualized_return": _clean_metric(ra["annualized_return"], zero_if_nan=True),
        "information_ratio": _clean_metric(ra["information_ratio"], zero_if_nan=True),
        "excess_max_drawdown": _clean_metric(ra["max_drawdown"], zero_if_nan=True),
    })
    if float(net.abs().max()) == 0.0:
        out.update({
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "annualized_turnover": 0.0,
            "win_rate_vs_bench": float((excess > 0).mean()) if len(excess) else 0.0,
        })
    else:
        rn = risk_analysis(net, freq="day")["risk"]
        out.update({
            "annualized_return": _clean_metric(rn["annualized_return"]),
            "sharpe": _clean_metric(rn["information_ratio"]),   # risk-free ~ 0 convention, documented in report
            "max_drawdown": _clean_metric(rn["max_drawdown"]),
            "annualized_turnover": float(report["turnover"].mean() * 252) if "turnover" in report else float("nan"),
            "win_rate_vs_bench": float((excess > 0).mean()),
        })
    return out


def run_backtest(
    signal: pd.Series,
    cfg: dict,
    start: str,
    end: str,
    topk: Optional[int] = None,
    n_drop: Optional[int] = None,
    benchmark: Optional[str] = None,
) -> BacktestResult:
    """Backtest a score signal indexed (datetime, instrument) over [start, end]."""
    init_qlib(cfg)
    from qlib.contrib.evaluate import backtest_daily
    from qlib.contrib.strategy import TopkDropoutStrategy

    b = cfg["backtest"]
    sig = signal.copy()
    if sig.index.names[0] != "datetime":
        sig = sig.swaplevel().sort_index()
    else:
        sig = sig.sort_index()
    sig.index.names = ["datetime", "instrument"]
    ex_kw = exchange_kwargs(cfg)
    ex_kw.setdefault("codes", sorted(sig.index.get_level_values("instrument").unique().tolist()))
    strategy = TopkDropoutStrategy(signal=sig.to_frame("score"), topk=topk or b["topk"], n_drop=n_drop or b["n_drop"])
    report, positions = backtest_daily(
        start_time=start, end_time=end, strategy=strategy, account=b["account"],
        benchmark=benchmark or cfg["data"]["benchmark"], exchange_kwargs=ex_kw,
    )
    report_nav = attach_nav_columns(report)
    return BacktestResult(report=report_nav, metrics=compute_metrics(report_nav), positions=positions, signal=sig)


def validate_executable_order(order: PortfolioOrder, available_exprs: Dict[str, str]) -> None:
    """Strictly validate PortfolioOrder before signal construction or Qlib execution.

    Qlib's ``TopkDropoutStrategy`` allocates equal target weight ``1 / topk`` per held stock and does
    not implement arbitrary dynamic single-stock weight capping below ``1 / topk``. Therefore any
    non-empty order with ``1 / topk > max_weight`` is explicitly rejected rather than silently ignored.
    """
    if order.combiner not in ("linear_icir", "lgbm"):
        raise OrderConstraintError(f"Unsupported combiner {order.combiner!r}; expected 'linear_icir' or 'lgbm'")
    if isinstance(order.topk, bool) or not isinstance(order.topk, int) or order.topk < 1:
        raise OrderConstraintError(f"Invalid topk={order.topk!r}; must be integer >= 1")
    if isinstance(order.n_drop, bool) or not isinstance(order.n_drop, int) or order.n_drop < 1 or order.n_drop > order.topk:
        raise OrderConstraintError(f"Invalid n_drop={order.n_drop!r}; must be integer in [1, topk={order.topk}]")
    if isinstance(order.max_weight, bool) or not isinstance(order.max_weight, (int, float)):
        raise OrderConstraintError(f"Invalid max_weight={order.max_weight!r}")
    mw = float(order.max_weight)
    if not math.isfinite(mw) or mw <= 0.0 or mw > 1.0:
        raise OrderConstraintError(f"Invalid max_weight={order.max_weight!r}; must be in (0, 1]")

    if not order.factors:
        return

    if len(set(order.factors)) != len(order.factors):
        raise OrderConstraintError(f"Duplicate factor IDs in PortfolioOrder.factors: {order.factors}")
    missing = [f for f in order.factors if f not in available_exprs]
    if missing:
        raise OrderConstraintError(f"PortfolioOrder references unknown factor IDs not in library: {missing}")

    equal_target_weight = 1.0 / float(order.topk)
    if equal_target_weight > mw + 1e-9:
        raise OrderConstraintError(
            f"Incompatible max_weight constraint: TopkDropoutStrategy uses equal target weight "
            f"1/topk={equal_target_weight:.4f} > max_weight={mw:.4f} (topk={order.topk}). "
            f"Increase topk >= {math.ceil(1.0 / mw)} or raise max_weight; refusing to silently ignore max_weight."
        )


def execute_portfolio_order(
    order: PortfolioOrder,
    library_exprs: Dict[str, str],
    cfg: dict,
    data: Optional[DataAccess] = None,
    eval_segment: str = "factor_valid",
) -> BacktestResult:
    """Build signal according to ``PortfolioOrder`` and run Qlib backtest (or flat cash when ``factors=[]``)."""
    from alphagodel.core.composite import combine_linear, linear_icir_weights, train_lgbm
    from alphagodel.core.evaluator import preprocess

    validate_executable_order(order, library_exprs)
    da = data or DataAccess(cfg, AccessLevel.INNER)
    start, end = da.segment(eval_segment)

    # Explicit no-trade contract when factors == []: 100% cash, 0 turnover, 0 arbitrary stock selection
    if not order.factors:
        bench = da.benchmark_return(eval_segment).astype(float)
        rep = pd.DataFrame(
            {
                "return": np.zeros(len(bench), dtype=float),
                "cost": np.zeros(len(bench), dtype=float),
                "turnover": np.zeros(len(bench), dtype=float),
                "bench": bench.to_numpy(dtype=float),
            },
            index=bench.index,
        )
        rep.index.name = "datetime"
        rep_nav = attach_nav_columns(rep)
        return BacktestResult(
            report=rep_nav,
            metrics=compute_metrics(rep_nav),
            positions={},
            no_trade=True,
            signal=pd.Series(dtype=float),
            factor_weights={},
        )

    selected = {fid: library_exprs[fid] for fid in order.factors}
    raw_tr = da.load(selected, "factor_train")
    raw_ev = da.load(selected, eval_segment)
    F_tr = pd.DataFrame({c: preprocess(raw_tr[c], cfg) for c in order.factors})
    F_ev = pd.DataFrame({c: preprocess(raw_ev[c], cfg) for c in order.factors})
    y_tr = da.label("factor_train")
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))

    if order.combiner == "linear_icir":
        w = linear_icir_weights(F_tr, y_tr, min_stocks=min_stocks)
        sig = combine_linear(F_ev, w).dropna()
        f_weights: Optional[Dict[str, float]] = {k: float(v) for k, v in w.items()}
    else:
        if eval_segment == "factor_valid":
            F_va = F_ev
        else:
            raw_va = da.load(selected, "factor_valid")
            F_va = pd.DataFrame({c: preprocess(raw_va[c], cfg) for c in order.factors})
        y_va = da.label("factor_valid")
        booster = train_lgbm(F_tr, y_tr, F_va, y_va, cfg["composite"]["lgbm_params"])
        sig = pd.Series(booster.predict(F_ev), index=F_ev.index, dtype=float).dropna()
        imp = booster.feature_importance(importance_type="gain")
        f_weights = {fid: float(imp[i]) for i, fid in enumerate(order.factors)}

    res = run_backtest(sig, cfg, start, end, topk=order.topk, n_drop=order.n_drop)
    res.factor_weights = f_weights
    return res
