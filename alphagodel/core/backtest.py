"""Qlib portfolio backtest (TopkDropoutStrategy) + financial metrics.

Owner: P2. Verified against Qlib 0.9.7 on the local cn_data dataset.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import pandas as pd

from alphagodel.core.data import init_qlib


@dataclass
class BacktestResult:
    report: pd.DataFrame                           # Qlib report_normal (return, bench, cost, turnover, ...)
    metrics: Dict[str, float] = field(default_factory=dict)
    positions: Optional[Any] = None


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


def compute_metrics(report: pd.DataFrame) -> Dict[str, float]:
    """Annualised metrics from a Qlib daily report (252 trading days)."""
    from qlib.contrib.evaluate import risk_analysis

    out: Dict[str, float] = {}
    excess = report["return"] - report["bench"] - report["cost"]
    ra = risk_analysis(excess, freq="day")["risk"]
    out.update({
        "excess_annualized_return": float(ra["annualized_return"]),
        "information_ratio": float(ra["information_ratio"]),
        "excess_max_drawdown": float(ra["max_drawdown"]),
    })
    net = report["return"] - report["cost"]
    rn = risk_analysis(net, freq="day")["risk"]
    out.update({
        "annualized_return": float(rn["annualized_return"]),
        "sharpe": float(rn["information_ratio"]),   # risk-free ~ 0 convention, documented in report
        "max_drawdown": float(rn["max_drawdown"]),
        "annualized_turnover": float(report["turnover"].mean() * 252) if "turnover" in report else float("nan"),
        "win_rate_vs_bench": float((excess > 0).mean()),
    })
    return out


def run_backtest(signal: pd.Series, cfg: dict, start: str, end: str, topk: Optional[int] = None,
                 n_drop: Optional[int] = None, benchmark: Optional[str] = None) -> BacktestResult:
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
    return BacktestResult(report=report, metrics=compute_metrics(report), positions=positions)
