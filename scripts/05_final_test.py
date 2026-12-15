"""Evaluate frozen portfolio orders on the held-out segments after the `freeze` tag.

Pass --runs with directories containing the run manifest, library and saved order.
The evaluator makes no model requests. It writes the lock after validating the inputs
and requires --force-with-disclosure with a reason for repeat evaluations.
Use --synthetic with an isolated --out-dir to exercise the pipeline on generated data.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.audit.bloat import mean_pairwise_abs_corr  # noqa: E402
from alphagodel.audit.dsr_pbo import deflated_sharpe_ratio, pbo_cscv  # noqa: E402
from alphagodel.audit.gap_curves import generation_libraries  # noqa: E402
from alphagodel.config import PROJECT_ROOT, load_config, resolve_path  # noqa: E402
from alphagodel.core.backtest import (  # noqa: E402
    BacktestResult,
    attach_nav_columns,
    compute_metrics,
    execute_portfolio_order,
    run_backtest,
    validate_executable_order,
)
from alphagodel.core.composite import (  # noqa: E402
    combine_linear,
    composite_rank_ic,
    linear_icir_weights,
    train_lgbm,
)
from alphagodel.core.data import AccessLevel, DataAccess, init_qlib  # noqa: E402
from alphagodel.core.evaluator import daily_ic, ic_summary, preprocess  # noqa: E402
from alphagodel.core.integrity import sha256_file  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.runtime import git_head_info, preflight_integrity  # noqa: E402
from alphagodel.schemas import PortfolioOrder  # noqa: E402

ALL_SEGMENTS = ("factor_valid", "meta_valid", "test_a", "test_b", "final_test")
MAIN_SEGMENTS = ("meta_valid", "test_a", "test_b", "final_test")
E5_CORE_ORDER = ("B1", "Ours+", "E1", "B2", "B3", "E3a", "E3b", "E3c", "E3d")
E5_REQUIRED_CORE = ("B1", "B2", "B3", "E1", "E3b", "E3c")

CANONICAL_DIR_MAP: Dict[str, Tuple[str, str]] = {
    "exp_e1": ("E1", "e1"),
    "exp_b2": ("B2", "b2"),
    "exp_b3": ("B3", "b3"),
    "exp_e3a": ("E3a", "e3a"),
    "exp_e3b": ("E3b", "e3b"),
    "exp_e3c": ("E3c", "e3c"),
    "exp_e3d": ("E3d", "e3d"),
}
DEFAULT_RUNS = list(CANONICAL_DIR_MAP)
CANONICAL_EXP_MAP: Dict[str, Tuple[str, str]] = {
    "main_rsi": ("E1", "e1"),
    "main_rsi_v2": ("E1", "e1"),
    "main_rsi_v3": ("E1", "e1"),
    "baseline_fixed_v0": ("B2", "b2"),
    "abl_no_gate": ("E3a", "e3a"),
    "abl_no_debate": ("E3b", "e3b"),
    "abl_no_react": ("E3c", "e3c"),
    "abl_no_recursion": ("E3d", "e3d"),
}

RESULTS_COLUMNS = [
    "method",
    "run_name",
    "combiner_mode",
    "combiner",
    "segment",
    "library_size",
    "effective_factors",
    "ic",
    "icir",
    "rank_ic",
    "rank_icir",
    "mean_abs_corr",
    "no_trade",
    "n_days",
    "strategy_nav",
    "bench_nav",
    "excess_nav",
    "excess_annualized_return",
    "information_ratio",
    "excess_max_drawdown",
    "annualized_return",
    "sharpe",
    "max_drawdown",
    "annualized_turnover",
    "win_rate_vs_bench",
    "ours_plus_degenerates_to_b1",
    "note",
]

ROBUSTNESS_COLUMNS = [
    "method",
    "slice",
    "segment",
    "market",
    "benchmark",
    "open_cost",
    "close_cost",
    "topk",
    "n_drop",
    "max_weight",
    "no_trade",
    "n_days",
    "strategy_nav",
    "bench_nav",
    "excess_nav",
    "excess_annualized_return",
    "information_ratio",
    "excess_max_drawdown",
    "annualized_return",
    "sharpe",
    "max_drawdown",
    "annualized_turnover",
    "win_rate_vs_bench",
    "note",
]

SELECTION_GAP_COLUMNS = [
    "generation",
    "n_factors",
    "rank_ic_factor_valid",
    "rank_ic_meta_valid",
    "rank_ic_test_a",
    "status",
]


# ------------------------------------------------------------------ serialization helpers
def _clean_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _sanitize_json(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return obj
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    return obj


def _write_json_strict(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = _sanitize_json(obj)
    payload = json.dumps(cleaned, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def _csv_cell(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, np.integer)):
        return int(val)
    if isinstance(val, (float, np.floating)):
        f = float(val)
        return f if math.isfinite(f) else ""
    return val


def _write_csv(path: Path, fieldnames: Sequence[str], rows: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: _csv_cell(r.get(k)) for k in fieldnames})
    tmp.replace(path)


def _norm_idx(obj: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    if obj.empty:
        return obj
    if isinstance(obj.index, pd.MultiIndex) and obj.index.names[0] != "datetime":
        obj = obj.swaplevel().sort_index()
    else:
        obj = obj.sort_index()
    if isinstance(obj.index, pd.MultiIndex):
        obj.index.names = ["datetime", "instrument"]
    return obj


def _lgbm_safe_df(df: pd.DataFrame, prefix: str = "f") -> pd.DataFrame:
    """Rename columns to LightGBM-safe identifiers (no ':', '/', quotes, brackets)."""
    out = df.copy()
    out.columns = [f"{prefix}_{i}" for i in range(len(out.columns))]
    return out


# ------------------------------------------------------------------ run resolution & labeling
def _resolve_run_dir(raw: str, cfg: dict) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    if p.exists():
        return p.resolve()
    runs_dir = resolve_path(cfg.get("project", {}).get("runs_dir", "runs"))
    cand = runs_dir / raw
    if cand.exists():
        return cand.resolve()
    return resolve_path(raw)


def _assign_method_labels(
    run_infos: List[Dict[str, Any]],
) -> None:
    used_labels: set[str] = set()
    # First pass: canonical dir names and derived_inner_prefix
    for info in run_infos:
        name = info["run_name"]
        mode = info["manifest"].get("mode", "")
        if name in CANONICAL_DIR_MAP:
            label, slug = CANONICAL_DIR_MAP[name]
        elif mode == "derived_inner_prefix" and "B3" not in used_labels:
            label, slug = ("B3", "b3")
        else:
            short = name.removeprefix("exp_")
            short_map = {v[1]: v for v in CANONICAL_DIR_MAP.values()}
            if short.lower() in short_map and short_map[short.lower()][0] not in used_labels:
                label, slug = short_map[short.lower()]
            else:
                label, slug = ("", "")
        if label and label not in used_labels:
            info["label"] = label
            info["slug"] = slug
            used_labels.add(label)

    # Second pass: experiment name fallback or raw dir name
    for info in run_infos:
        if info.get("label"):
            continue
        exp_name = str(info["manifest"].get("config_resolved", {}).get("experiment", {}).get("name", ""))
        if exp_name in CANONICAL_EXP_MAP and CANONICAL_EXP_MAP[exp_name][0] not in used_labels:
            label, slug = CANONICAL_EXP_MAP[exp_name]
        else:
            label = info["run_name"]
            slug = re.sub(r"[^a-z0-9_]+", "_", info["run_name"].lower()).strip("_") or "run"
            if label in used_labels:
                label = f"{label}_{len(used_labels)}"
                slug = f"{slug}_{len(used_labels)}"
        info["label"] = label
        info["slug"] = slug
        used_labels.add(label)


# ------------------------------------------------------------------ synthetic offline engine
_SYN_DATES: Dict[str, pd.DatetimeIndex] = {
    "factor_train": pd.bdate_range("2018-01-01", periods=120),
    "factor_valid": pd.bdate_range("2020-01-02", periods=80),
    "meta_valid": pd.bdate_range("2022-01-04", periods=80),
    "test_a": pd.bdate_range("2024-01-02", periods=60),
    "test_b": pd.bdate_range("2025-01-02", periods=60),
}
_SYN_DATES["final_test"] = _SYN_DATES["test_a"].append(_SYN_DATES["test_b"])
_SYN_INSTRUMENTS: Dict[str, List[str]] = {
    "csi300": [f"SH600{i:03d}" for i in range(60)],
    "csi500": [f"SZ000{i:03d}" for i in range(60)],
}
_SYN_N_ALPHA_FEATURES = 16


def _syn_seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:8], 16)


def _syn_benchmark_series(market: str, benchmark: str, seg: str) -> pd.Series:
    if seg == "final_test":
        s_a = _syn_benchmark_series(market, benchmark, "test_a")
        s_b = _syn_benchmark_series(market, benchmark, "test_b")
        out = pd.concat([s_a, s_b]).sort_index()
        out.index.name = "datetime"
        out.name = "bench"
        return out
    dates = _SYN_DATES[seg]
    rng = np.random.default_rng(_syn_seed("syn_bench", market, benchmark, seg))
    s = pd.Series(rng.normal(0.0002, 0.011, len(dates)), index=dates, name="bench")
    s.index.name = "datetime"
    return s


def _syn_label_series(market: str, seg: str) -> pd.Series:
    if seg == "final_test":
        s = pd.concat([_syn_label_series(market, "test_a"), _syn_label_series(market, "test_b")]).sort_index()
        s.index.names = ["datetime", "instrument"]
        s.name = "label"
        return s
    dates = _SYN_DATES[seg]
    insts = _SYN_INSTRUMENTS.get(market, _SYN_INSTRUMENTS["csi300"])
    idx = pd.MultiIndex.from_product([dates, insts], names=["datetime", "instrument"])
    rng = np.random.default_rng(_syn_seed("syn_label", market, seg))
    return pd.Series(rng.normal(0.0, 0.02, len(idx)), index=idx, name="label")


def _syn_factor_panel(exprs: Dict[str, str], market: str, seg: str, cfg: dict) -> pd.DataFrame:
    if not exprs:
        return pd.DataFrame()
    if seg == "final_test":
        fa = _syn_factor_panel(exprs, market, "test_a", cfg)
        fb = _syn_factor_panel(exprs, market, "test_b", cfg)
        return pd.concat([fa, fb]).sort_index()
    y = _syn_label_series(market, seg)
    cols: Dict[str, pd.Series] = {}
    for fid, expr in exprs.items():
        rng = np.random.default_rng(_syn_seed("syn_factor", market, expr, seg))
        # Deterministic alpha tilt tied to expr so different expressions have reproducible distinct ICs
        tilt_rng = np.random.default_rng(_syn_seed("syn_tilt", expr))
        tilt = float(tilt_rng.uniform(0.08, 0.18) * (1.0 if tilt_rng.random() > 0.5 else -1.0))
        raw = pd.Series(tilt * (y.to_numpy() / 0.02) + rng.standard_normal(len(y)), index=y.index)
        cols[fid] = preprocess(raw, cfg)
    return pd.DataFrame(cols, index=y.index)


def _syn_alpha158_panel(market: str, seg: str, n_features: int = _SYN_N_ALPHA_FEATURES) -> pd.DataFrame:
    if seg == "final_test":
        return pd.concat(
            [_syn_alpha158_panel(market, "test_a", n_features), _syn_alpha158_panel(market, "test_b", n_features)]
        ).sort_index()
    y = _syn_label_series(market, seg)
    cols: Dict[str, pd.Series] = {}
    for j in range(n_features):
        rng = np.random.default_rng(_syn_seed("syn_alpha", market, str(j), seg))
        tilt = 0.06 if j % 2 == 0 else -0.04
        cols[f"ALPHA_{j:03d}"] = pd.Series(
            tilt * (y.to_numpy() / 0.02) + rng.standard_normal(len(y)),
            index=y.index,
            dtype=float,
        )
    return pd.DataFrame(cols, index=y.index)


def _compute_metrics_pure(report: pd.DataFrame) -> Dict[str, float]:
    """Pure-pandas/numpy equivalent of core.backtest.compute_metrics (238-day Qlib risk_analysis convention)."""
    net = report["return"].astype(float) - report["cost"].astype(float)
    excess = net - report["bench"].astype(float)
    n_scaler = 238.0

    def _ra(s: pd.Series) -> Tuple[float, float, float]:
        if len(s) == 0:
            return 0.0, 0.0, 0.0
        mean = float(s.mean())
        std = float(s.std(ddof=1)) if len(s) > 1 else 0.0
        ann_ret = mean * n_scaler
        ir = (mean / std * math.sqrt(n_scaler)) if std > 0 else 0.0
        csum = s.cumsum()
        mdd = float((csum - csum.cummax()).min())
        return ann_ret, ir, mdd

    ex_ann, ex_ir, ex_mdd = _ra(excess)
    out: Dict[str, float] = {
        "excess_annualized_return": ex_ann if math.isfinite(ex_ann) else 0.0,
        "information_ratio": ex_ir if math.isfinite(ex_ir) else 0.0,
        "excess_max_drawdown": ex_mdd if math.isfinite(ex_mdd) else 0.0,
    }
    if len(net) == 0 or float(net.abs().max()) == 0.0:
        out.update({
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "max_drawdown": 0.0,
            "annualized_turnover": 0.0,
            "win_rate_vs_bench": float((excess > 0).mean()) if len(excess) else 0.0,
        })
    else:
        n_ann, n_sharpe, n_mdd = _ra(net)
        out.update({
            "annualized_return": n_ann,
            "sharpe": n_sharpe,
            "max_drawdown": n_mdd,
            "annualized_turnover": float(report["turnover"].mean() * 252.0) if "turnover" in report else 0.0,
            "win_rate_vs_bench": float((excess > 0).mean()),
        })
    return out


def _syn_cash_backtest(market: str, benchmark: str, seg: str) -> BacktestResult:
    bench = _syn_benchmark_series(market, benchmark, seg).astype(float)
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
        metrics=_compute_metrics_pure(rep_nav),
        positions={},
        no_trade=True,
        signal=pd.Series(dtype=float),
        factor_weights={},
    )


def _syn_run_backtest(
    signal: pd.Series,
    cfg: dict,
    market: str,
    benchmark: str,
    seg: str,
    topk: int,
    n_drop: int,
) -> BacktestResult:
    bench = _syn_benchmark_series(market, benchmark, seg).astype(float)
    y = _syn_label_series(market, seg).astype(float)
    sig_w = _norm_idx(signal).unstack("instrument").sort_index()
    y_w = y.unstack("instrument").sort_index()
    dates = bench.index
    bcfg = cfg["backtest"]
    open_cost = float(bcfg["open_cost"])
    close_cost = float(bcfg["close_cost"])

    held: List[str] = []
    rets: List[float] = []
    costs: List[float] = []
    turnovers: List[float] = []

    for d in dates:
        if d not in sig_w.index or d not in y_w.index:
            rets.append(0.0)
            costs.append(0.0)
            turnovers.append(0.0)
            continue
        scores = sig_w.loc[d].dropna().sort_values(ascending=False)
        day_y = y_w.loc[d].dropna()
        valid_codes = [c for c in scores.index if c in day_y.index]
        if not valid_codes:
            rets.append(0.0)
            costs.append(0.0)
            turnovers.append(0.0)
            continue
        k_eff = min(topk, len(valid_codes))
        if not held:
            new_held = valid_codes[:k_eff]
            buy_frac = 1.0
            sell_frac = 0.0
        else:
            held_set = [c for c in held if c in day_y.index]
            rank_pos = {c: idx for idx, c in enumerate(valid_codes)}
            held_sorted = sorted(held_set, key=lambda c: rank_pos.get(c, 10**9))
            drop_n = min(n_drop, max(0, len(held_sorted)))
            kept = held_sorted[: max(0, k_eff - drop_n)]
            kept_set = set(kept)
            adds = [c for c in valid_codes if c not in kept_set][: max(0, k_eff - len(kept))]
            new_held = kept + adds
            old_set = set(held_set)
            new_set = set(new_held)
            n_sold = len(old_set - new_set)
            n_bought = len(new_set - old_set)
            denom = max(1, k_eff)
            sell_frac = n_sold / denom
            buy_frac = n_bought / denom

        held = new_held
        gross = float(day_y.loc[held].mean()) if held else 0.0
        turn = 0.5 * (buy_frac + sell_frac)
        cost = buy_frac * open_cost + sell_frac * close_cost
        rets.append(gross)
        costs.append(cost)
        turnovers.append(turn)

    rep = pd.DataFrame(
        {
            "return": np.array(rets, dtype=float),
            "cost": np.array(costs, dtype=float),
            "turnover": np.array(turnovers, dtype=float),
            "bench": bench.to_numpy(dtype=float),
        },
        index=dates,
    )
    rep.index.name = "datetime"
    rep_nav = attach_nav_columns(rep)
    return BacktestResult(
        report=rep_nav,
        metrics=_compute_metrics_pure(rep_nav),
        positions={},
        no_trade=False,
        signal=signal,
    )


# ------------------------------------------------------------------ factor & portfolio helpers
def _compute_ic_metrics(sig: pd.Series, y: pd.Series, min_stocks: int) -> Dict[str, Optional[float]]:
    if sig is None or sig.empty or y is None or y.empty:
        return {"ic": None, "icir": None, "rank_ic": None, "rank_icir": None}
    sig_n = _norm_idx(sig)
    y_n = _norm_idx(y)
    ic_p = daily_ic(sig_n, y_n, "pearson", min_stocks)
    ic_r = daily_ic(sig_n, y_n, "spearman", min_stocks)
    sp = ic_summary(ic_p)
    sr = ic_summary(ic_r)
    return {
        "ic": _clean_float(sp["mean"]),
        "icir": _clean_float(sp["ir"]),
        "rank_ic": _clean_float(sr["mean"]),
        "rank_icir": _clean_float(sr["ir"]),
    }


def _result_row(
    *,
    method: str,
    run_name: str,
    combiner_mode: str,
    combiner: str,
    segment: str,
    library_size: int,
    effective_factors: int,
    ic_metrics: Dict[str, Optional[float]],
    mean_abs_corr: Optional[float],
    res: BacktestResult,
    ours_plus_degenerates_to_b1: bool,
    note: str = "",
) -> Dict[str, Any]:
    rep = res.report
    return {
        "method": method,
        "run_name": run_name,
        "combiner_mode": combiner_mode,
        "combiner": combiner,
        "segment": segment,
        "library_size": int(library_size),
        "effective_factors": int(effective_factors),
        "ic": ic_metrics.get("ic"),
        "icir": ic_metrics.get("icir"),
        "rank_ic": ic_metrics.get("rank_ic"),
        "rank_icir": ic_metrics.get("rank_icir"),
        "mean_abs_corr": _clean_float(mean_abs_corr),
        "no_trade": bool(res.no_trade),
        "n_days": int(len(rep)),
        "strategy_nav": _clean_float(rep["strategy_nav"].iloc[-1]) if not rep.empty else None,
        "bench_nav": _clean_float(rep["bench_nav"].iloc[-1]) if not rep.empty else None,
        "excess_nav": _clean_float(rep["excess_nav"].iloc[-1]) if not rep.empty else None,
        "excess_annualized_return": _clean_float(res.metrics.get("excess_annualized_return")),
        "information_ratio": _clean_float(res.metrics.get("information_ratio")),
        "excess_max_drawdown": _clean_float(res.metrics.get("excess_max_drawdown")),
        "annualized_return": _clean_float(res.metrics.get("annualized_return")),
        "sharpe": _clean_float(res.metrics.get("sharpe")),
        "max_drawdown": _clean_float(res.metrics.get("max_drawdown")),
        "annualized_turnover": _clean_float(res.metrics.get("annualized_turnover")),
        "win_rate_vs_bench": _clean_float(res.metrics.get("win_rate_vs_bench")),
        "ours_plus_degenerates_to_b1": bool(ours_plus_degenerates_to_b1),
        "note": note,
    }


def _robustness_row(
    *,
    method: str,
    slice_name: str,
    segment: str,
    market: str,
    benchmark: str,
    open_cost: float,
    close_cost: float,
    topk: int,
    n_drop: int,
    max_weight: float,
    res: BacktestResult,
    note: str = "",
) -> Dict[str, Any]:
    rep = res.report
    return {
        "method": method,
        "slice": slice_name,
        "segment": segment,
        "market": market,
        "benchmark": benchmark,
        "open_cost": float(open_cost),
        "close_cost": float(close_cost),
        "topk": int(topk),
        "n_drop": int(n_drop),
        "max_weight": float(max_weight),
        "no_trade": bool(res.no_trade),
        "n_days": int(len(rep)),
        "strategy_nav": _clean_float(rep["strategy_nav"].iloc[-1]) if not rep.empty else None,
        "bench_nav": _clean_float(rep["bench_nav"].iloc[-1]) if not rep.empty else None,
        "excess_nav": _clean_float(rep["excess_nav"].iloc[-1]) if not rep.empty else None,
        "excess_annualized_return": _clean_float(res.metrics.get("excess_annualized_return")),
        "information_ratio": _clean_float(res.metrics.get("information_ratio")),
        "excess_max_drawdown": _clean_float(res.metrics.get("excess_max_drawdown")),
        "annualized_return": _clean_float(res.metrics.get("annualized_return")),
        "sharpe": _clean_float(res.metrics.get("sharpe")),
        "max_drawdown": _clean_float(res.metrics.get("max_drawdown")),
        "annualized_turnover": _clean_float(res.metrics.get("annualized_turnover")),
        "win_rate_vs_bench": _clean_float(res.metrics.get("win_rate_vs_bench")),
        "note": note,
    }


# ------------------------------------------------------------------ real/synthetic evaluators
def _fit_alpha158_b1_and_ours_plus(
    cfg: dict,
    da: Optional[DataAccess],
    e1_exprs: Dict[str, str],
    segments: Sequence[str],
    *,
    market: str,
    benchmark: str,
    synthetic: bool,
) -> Dict[str, Any]:
    """Fit controlled B1 (Alpha158 + LightGBM) and Ours+ (Alpha158 + E1) with fixed lgbm_params."""
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))
    lgbm_params = dict(cfg["composite"]["lgbm_params"])
    degenerates = len(e1_exprs) == 0

    b1_preds: Dict[str, pd.Series] = {}
    b1_res: Dict[str, BacktestResult] = {}
    b1_ic: Dict[str, Dict[str, Optional[float]]] = {}
    op_preds: Dict[str, pd.Series] = {}
    op_res: Dict[str, BacktestResult] = {}
    op_ic: Dict[str, Dict[str, Optional[float]]] = {}

    if synthetic:
        X_tr = _syn_alpha158_panel(market, "factor_train")
        X_va = _syn_alpha158_panel(market, "factor_valid")
        y_tr = _syn_label_series(market, "factor_train")
        y_va = _syn_label_series(market, "factor_valid")
        n_alpha = X_tr.shape[1]

        booster_b1 = train_lgbm(X_tr, y_tr, X_va, y_va, lgbm_params)
        for seg in segments:
            X_seg = _syn_alpha158_panel(market, seg)
            y_seg = _syn_label_series(market, seg)
            pred = pd.Series(booster_b1.predict(X_seg), index=X_seg.index, dtype=float).dropna()
            b1_preds[seg] = pred
            b1_ic[seg] = _compute_ic_metrics(pred, y_seg, min_stocks)
            b1_res[seg] = _syn_run_backtest(
                pred, cfg, market, benchmark, seg,
                topk=int(cfg["backtest"]["topk"]),
                n_drop=int(cfg["backtest"]["n_drop"]),
            )

        if degenerates:
            eff_e1 = 0
            op_preds = dict(b1_preds)
            op_res = dict(b1_res)
            op_ic = dict(b1_ic)
        else:
            F_tr = _lgbm_safe_df(_syn_factor_panel(e1_exprs, market, "factor_train", cfg), prefix="ag")
            F_va = _lgbm_safe_df(_syn_factor_panel(e1_exprs, market, "factor_valid", cfg), prefix="ag")
            X_tr_p = pd.concat([X_tr, F_tr.reindex(X_tr.index)], axis=1)
            X_va_p = pd.concat([X_va, F_va.reindex(X_va.index)], axis=1)
            booster_op = train_lgbm(X_tr_p, y_tr, X_va_p, y_va, lgbm_params)
            imp = booster_op.feature_importance(importance_type="gain")
            eff_e1 = int(np.sum(imp[n_alpha:] > 0))
            for seg in segments:
                X_seg = _syn_alpha158_panel(market, seg)
                F_seg = _lgbm_safe_df(_syn_factor_panel(e1_exprs, market, seg, cfg), prefix="ag")
                X_seg_p = pd.concat([X_seg, F_seg.reindex(X_seg.index)], axis=1)
                y_seg = _syn_label_series(market, seg)
                pred = pd.Series(booster_op.predict(X_seg_p), index=X_seg_p.index, dtype=float).dropna()
                op_preds[seg] = pred
                op_ic[seg] = _compute_ic_metrics(pred, y_seg, min_stocks)
                op_res[seg] = _syn_run_backtest(
                    pred, cfg, market, benchmark, seg,
                    topk=int(cfg["backtest"]["topk"]),
                    n_drop=int(cfg["backtest"]["n_drop"]),
                )

        return {
            "n_alpha": int(n_alpha),
            "eff_e1": int(eff_e1),
            "degenerates": degenerates,
            "b1": {"preds": b1_preds, "results": b1_res, "ic": b1_ic},
            "ours_plus": {"preds": op_preds, "results": op_res, "ic": op_ic},
        }

    # Real Qlib mode
    assert da is not None
    init_qlib(cfg)
    from qlib.contrib.data.handler import Alpha158
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP
    from qlib.workflow import R

    tr = da.segment("factor_train")
    va = da.segment("factor_valid")
    ft = da.segment("final_test")
    seg_bounds = {seg: da.segment(seg) for seg in segments}
    ds_segments: Dict[str, Tuple[str, str]] = {"train": tr, "valid": va}
    for seg, bounds in seg_bounds.items():
        ds_segments[seg] = bounds

    handler = Alpha158(
        instruments=market,
        start_time=tr[0],
        end_time=ft[1],
        fit_start_time=tr[0],
        fit_end_time=tr[1],
    )
    ds = DatasetH(handler, segments=ds_segments)
    p = dict(lgbm_params)
    model = LGBModel(
        loss="mse",
        learning_rate=p["learning_rate"],
        num_leaves=p["num_leaves"],
        max_depth=p["max_depth"],
        subsample=p["subsample"],
        subsample_freq=1,
        colsample_bytree=p["colsample_bytree"],
        lambda_l1=p["lambda_l1"],
        lambda_l2=p["lambda_l2"],
        num_boost_round=p["num_boost_round"],
        early_stopping_rounds=p["early_stopping_rounds"],
    )
    with R.start(experiment_name="final_test_b1", recorder_name=market):
        model.fit(ds)

    n_alpha = int(ds.prepare("train", col_set="feature", data_key=DataHandlerLP.DK_L).shape[1])
    for seg in segments:
        pred = _norm_idx(model.predict(ds, segment=seg))
        pred = pred.dropna().astype(float)
        y_seg = da.label(seg, market=market)
        b1_preds[seg] = pred
        b1_ic[seg] = _compute_ic_metrics(pred, y_seg, min_stocks)
        st, en = seg_bounds[seg]
        b1_res[seg] = run_backtest(
            pred, cfg, st, en,
            topk=int(cfg["backtest"]["topk"]),
            n_drop=int(cfg["backtest"]["n_drop"]),
            benchmark=benchmark,
        )

    if degenerates:
        eff_e1 = 0
        op_preds = dict(b1_preds)
        op_res = dict(b1_res)
        op_ic = dict(b1_ic)
    else:
        df_tr = ds.prepare("train", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
        df_va = ds.prepare("valid", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
        X_tr = _norm_idx(df_tr["feature"])
        y_tr_s = _norm_idx(df_tr["label"].iloc[:, 0])
        X_va = _norm_idx(df_va["feature"])
        y_va_s = _norm_idx(df_va["label"].iloc[:, 0])

        raw_tr_f = da.load(e1_exprs, "factor_train", market=market)
        raw_va_f = da.load(e1_exprs, "factor_valid", market=market)
        F_tr_f = _lgbm_safe_df(pd.DataFrame({c: preprocess(raw_tr_f[c], cfg) for c in e1_exprs}), prefix="ag")
        F_va_f = _lgbm_safe_df(pd.DataFrame({c: preprocess(raw_va_f[c], cfg) for c in e1_exprs}), prefix="ag")
        X_tr_p = pd.concat([_lgbm_safe_df(X_tr, prefix="a158"), F_tr_f.reindex(X_tr.index)], axis=1)
        X_va_p = pd.concat([_lgbm_safe_df(X_va, prefix="a158"), F_va_f.reindex(X_va.index)], axis=1)
        booster_op = train_lgbm(X_tr_p, y_tr_s, X_va_p, y_va_s, lgbm_params)
        imp = booster_op.feature_importance(importance_type="gain")
        eff_e1 = int(np.sum(imp[n_alpha:] > 0))
        for seg in segments:
            X_seg = _norm_idx(ds.prepare(seg, col_set="feature", data_key=DataHandlerLP.DK_I))
            raw_seg_f = da.load(e1_exprs, seg, market=market)
            F_seg_f = _lgbm_safe_df(pd.DataFrame({c: preprocess(raw_seg_f[c], cfg) for c in e1_exprs}), prefix="ag")
            X_seg_p = pd.concat([_lgbm_safe_df(X_seg, prefix="a158"), F_seg_f.reindex(X_seg.index)], axis=1)
            pred = pd.Series(booster_op.predict(X_seg_p), index=X_seg_p.index, dtype=float).dropna()
            y_seg = da.label(seg, market=market)
            op_preds[seg] = pred
            op_ic[seg] = _compute_ic_metrics(pred, y_seg, min_stocks)
            st, en = seg_bounds[seg]
            op_res[seg] = run_backtest(
                pred, cfg, st, en,
                topk=int(cfg["backtest"]["topk"]),
                n_drop=int(cfg["backtest"]["n_drop"]),
                benchmark=benchmark,
            )

    return {
        "n_alpha": int(n_alpha),
        "eff_e1": int(eff_e1),
        "degenerates": degenerates,
        "b1": {"preds": b1_preds, "results": b1_res, "ic": b1_ic},
        "ours_plus": {"preds": op_preds, "results": op_res, "ic": op_ic},
    }


def _evaluate_run_on_market(
    info: Dict[str, Any],
    cfg: dict,
    da: Optional[DataAccess],
    segments: Sequence[str],
    *,
    market: str,
    benchmark: str,
    synthetic: bool,
    combiner_modes: Sequence[str] = ("frozen_order", "linear_icir", "lgbm"),
) -> Dict[str, Any]:
    """Evaluate one run across segments and combiner modes on a single market."""
    lib: FactorLibrary = info["library"]
    lib_exprs = lib.expressions()
    order: PortfolioOrder = info["order"]
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))

    out: Dict[str, Any] = {
        "by_mode": {m: {} for m in combiner_modes},
        "signals": {},
    }

    if len(lib_exprs) == 0:
        # Empty library: ALL combiner modes route strictly through explicit no_trade=True cash contract
        for mode in combiner_modes:
            comb = order.combiner if mode == "frozen_order" else mode
            cash_order = PortfolioOrder(
                factors=[],
                combiner=comb,
                topk=order.topk,
                n_drop=order.n_drop,
                max_weight=order.max_weight,
                rationale="empty library cash contract",
            )
            for seg in segments:
                if synthetic:
                    res = _syn_cash_backtest(market, benchmark, seg)
                else:
                    assert da is not None
                    res = execute_portfolio_order(cash_order, {}, cfg, data=da, eval_segment=seg)
                out["by_mode"][mode][seg] = {
                    "combiner": comb,
                    "effective_factors": 0,
                    "ic_metrics": {"ic": None, "icir": None, "rank_ic": None, "rank_icir": None},
                    "mean_abs_corr": None,
                    "res": res,
                    "note": "empty library; no_trade=True cash contract",
                }
        return out

    # Non-empty library: load Train/Valid once, fit linear_icir & lgbm once per factor subset
    def _load_factor_mat(factors: List[str], seg: str) -> pd.DataFrame:
        sub = {fid: lib_exprs[fid] for fid in factors}
        if synthetic:
            return _syn_factor_panel(sub, market, seg, cfg)
        assert da is not None
        raw = da.load(sub, seg, market=market)
        return pd.DataFrame({c: preprocess(raw[c], cfg) for c in factors})

    def _load_y(seg: str) -> pd.Series:
        if synthetic:
            return _syn_label_series(market, seg)
        assert da is not None
        return da.label(seg, market=market)

    y_tr = _load_y("factor_train")
    y_va = _load_y("factor_valid")

    fitted_models: Dict[Tuple[Tuple[str, ...], str], Dict[str, Any]] = {}
    seg_mats: Dict[Tuple[Tuple[str, ...], str], pd.DataFrame] = {}

    def _get_mat(factors: List[str], seg: str) -> pd.DataFrame:
        key = (tuple(factors), seg)
        if key not in seg_mats:
            seg_mats[key] = _load_factor_mat(factors, seg)
        return seg_mats[key]

    def _get_model(factors: List[str], comb: str) -> Dict[str, Any]:
        mkey = (tuple(factors), comb)
        if mkey in fitted_models:
            return fitted_models[mkey]
        F_tr = _get_mat(factors, "factor_train")
        if comb == "linear_icir":
            w = linear_icir_weights(F_tr, y_tr, min_stocks=min_stocks)
            eff = int((w.abs() > 1e-12).sum())
            fitted_models[mkey] = {"kind": "linear_icir", "weights": w, "effective": eff}
        else:
            F_va = _get_mat(factors, "factor_valid")
            booster = train_lgbm(
                _lgbm_safe_df(F_tr), y_tr, _lgbm_safe_df(F_va), y_va, cfg["composite"]["lgbm_params"]
            )
            imp = booster.feature_importance(importance_type="gain")
            eff = int(np.sum(imp > 0))
            fitted_models[mkey] = {"kind": "lgbm", "booster": booster, "effective": eff}
        return fitted_models[mkey]

    all_factors = list(lib_exprs.keys())
    for mode in combiner_modes:
        if mode == "frozen_order":
            factors = list(order.factors)
            comb = order.combiner
            topk, n_drop = order.topk, order.n_drop
        else:
            factors = list(order.factors) if order.factors else all_factors
            comb = mode
            topk = int(cfg["backtest"]["topk"]) if mode != order.combiner else order.topk
            n_drop = int(cfg["backtest"]["n_drop"]) if mode != order.combiner else order.n_drop

        if not factors:
            cash_order = PortfolioOrder(
                factors=[],
                combiner=comb,
                topk=order.topk,
                n_drop=order.n_drop,
                max_weight=order.max_weight,
                rationale="empty factor selection cash contract",
            )
            for seg in segments:
                res = _syn_cash_backtest(market, benchmark, seg) if synthetic else execute_portfolio_order(
                    cash_order, lib_exprs, cfg, data=da, eval_segment=seg
                )
                out["by_mode"][mode][seg] = {
                    "combiner": comb,
                    "effective_factors": 0,
                    "ic_metrics": {"ic": None, "icir": None, "rank_ic": None, "rank_icir": None},
                    "mean_abs_corr": None,
                    "res": res,
                    "note": "empty order.factors; no_trade=True cash contract",
                }
            continue

        m_obj = _get_model(factors, comb)
        for seg in segments:
            F_seg = _get_mat(factors, seg)
            y_seg = _load_y(seg)
            if m_obj["kind"] == "linear_icir":
                sig = combine_linear(F_seg, m_obj["weights"]).dropna()
            else:
                sig = pd.Series(m_obj["booster"].predict(_lgbm_safe_df(F_seg)), index=F_seg.index, dtype=float).dropna()
            ic_m = _compute_ic_metrics(sig, y_seg, min_stocks)
            corr_val = mean_pairwise_abs_corr(F_seg, factors, {}) if len(factors) >= 2 else None
            if sig.empty:
                res = _syn_cash_backtest(market, benchmark, seg) if synthetic else execute_portfolio_order(
                    PortfolioOrder(factors=[], combiner=comb, topk=topk, n_drop=n_drop, max_weight=order.max_weight),
                    {}, cfg, data=da, eval_segment=seg,
                )
            elif synthetic:
                res = _syn_run_backtest(sig, cfg, market, benchmark, seg, topk=topk, n_drop=n_drop)
            else:
                assert da is not None
                st, en = da.segment(seg)
                res = run_backtest(sig, cfg, st, en, topk=topk, n_drop=n_drop, benchmark=benchmark)
                res.factor_weights = (
                    {k: float(v) for k, v in m_obj["weights"].items()}
                    if m_obj["kind"] == "linear_icir"
                    else {fid: float(g) for fid, g in zip(factors, m_obj["booster"].feature_importance("gain"))}
                )
            if mode == "frozen_order":
                out["signals"][seg] = sig
            out["by_mode"][mode][seg] = {
                "combiner": comb,
                "effective_factors": int(m_obj["effective"]),
                "ic_metrics": ic_m,
                "mean_abs_corr": _clean_float(corr_val),
                "res": res,
                "note": "",
            }
    return out


# ------------------------------------------------------------------ selection gap & audit
def _completed_generations_for_empty(run_dir: Path) -> List[int]:
    ck_path = run_dir / "checkpoint.json"
    if ck_path.is_file():
        try:
            ck = json.loads(ck_path.read_text(encoding="utf-8"))
        except Exception:
            ck = {}
        archive = ck.get("archive") or []
        gens = sorted({int(r["generation"]) for r in archive if int(r.get("generation", 0)) >= 1})
        if gens:
            return gens
        last_g = ck.get("last_generation")
        if isinstance(last_g, int) and last_g >= 1:
            return list(range(1, last_g + 1))
    return [0]


def _write_selection_gap_csvs(
    run_infos: List[Dict[str, Any]],
    cfg: dict,
    out_dir: Path,
    *,
    synthetic: bool,
) -> Dict[str, str]:
    """Emit selection_gap_<run>.csv for every outer-loop run without crashing on empty libraries."""
    gap_files: Dict[str, str] = {}
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))
    market = str(cfg["data"].get("market", "csi300"))
    segs = ("factor_valid", "meta_valid", "test_a")

    for info in run_infos:
        is_outer = (
            info["manifest"].get("mode") == "outer_rsi"
            or (info["run_dir"] / "checkpoint.json").is_file()
            and "archive" in info.get("checkpoint", {})
        )
        if not is_outer:
            continue
        run_name = info["run_name"]
        csv_path = out_dir / f"selection_gap_{run_name}.csv"
        lib: FactorLibrary = info["library"]

        if len(lib) == 0:
            rows = [
                {
                    "generation": g,
                    "n_factors": 0,
                    "rank_ic_factor_valid": None,
                    "rank_ic_meta_valid": None,
                    "rank_ic_test_a": None,
                    "status": "empty_library",
                }
                for g in _completed_generations_for_empty(info["run_dir"])
            ]
            _write_csv(csv_path, SELECTION_GAP_COLUMNS, rows)
            gap_files[run_name] = str(csv_path)
            continue

        libs = generation_libraries(lib.to_dict())
        if not synthetic:
            from alphagodel.audit.gap_curves import selection_gap_table

            df = selection_gap_table(cfg, libs, segments=list(segs)).reset_index()
            df["status"] = "ok"
            rows = df.to_dict(orient="records")
            _write_csv(csv_path, SELECTION_GAP_COLUMNS, rows)
        else:
            y_tr = _syn_label_series(market, "factor_train")
            y_segs = {s: _syn_label_series(market, s) for s in segs}
            rows = []
            for g, exprs in libs.items():
                F_tr = _syn_factor_panel(exprs, market, "factor_train", cfg)
                row: Dict[str, Any] = {"generation": int(g), "n_factors": len(exprs), "status": "ok"}
                for s in segs:
                    F_s = _syn_factor_panel(exprs, market, s, cfg)
                    ic_s, _ = composite_rank_ic(F_tr, y_tr, F_s, y_segs[s], min_stocks=min_stocks)
                    row[f"rank_ic_{s}"] = _clean_float(ic_s.mean())
                rows.append(row)
            _write_csv(csv_path, SELECTION_GAP_COLUMNS, rows)
        gap_files[run_name] = str(csv_path)
    return gap_files


def _aggregate_trials_and_interceptions(run_infos: List[Dict[str, Any]]) -> Tuple[int, Dict[str, Any], Dict[str, int]]:
    factor_by_run: Dict[str, Dict[str, int]] = {}
    outer_by_run: Dict[str, Dict[str, int]] = {}
    excluded_derived: List[str] = []

    dsl_error_rounds = 0
    static_lookahead_blocks = 0
    dynamic_causality_failures = 0

    for info in run_infos:
        name = info["run_name"]
        mode = info["manifest"].get("mode", "")
        if mode == "derived_inner_prefix":
            excluded_derived.append(name)
            continue

        trace_path = info["run_dir"] / "trace.jsonl"
        init_ev = 0
        rep_ev = 0
        if trace_path.is_file():
            has_round_complete = False
            round_end_dsl_fails = 0
            for ln in trace_path.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                try:
                    ev = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                kind = ev.get("event")
                if kind == "evaluated":
                    init_ev += 1
                    rep = ev.get("report") or {}
                    if rep.get("causality_ok") is False:
                        dynamic_causality_failures += 1
                elif kind == "repair":
                    after = ev.get("after") or {}
                    if not after.get("error"):
                        rep_ev += 1
                    if after.get("causality_ok") is False:
                        dynamic_causality_failures += 1
                elif kind == "round_complete":
                    has_round_complete = True
                    errs = (ev.get("log") or {}).get("dsl_errors") or []
                    if errs:
                        dsl_error_rounds += 1
                        static_lookahead_blocks += sum(1 for e in errs if "LOOKAHEAD" in str(e).upper())
                elif kind == "round_end":
                    if ev.get("reason") == "dsl failure":
                        round_end_dsl_fails += 1
                        errs = ev.get("errors") or []
                        static_lookahead_blocks += sum(1 for e in errs if "LOOKAHEAD" in str(e).upper())
            if not has_round_complete:
                dsl_error_rounds += round_end_dsl_fails

        factor_by_run[name] = {
            "initial_evaluated": init_ev,
            "repair_evaluated": rep_ev,
            "total": init_ev + rep_ev,
        }

        if mode == "outer_rsi":
            ck = info.get("checkpoint") or {}
            arch = ck.get("archive") or []
            ev_g = sum(1 for a in arch if a.get("status") == "evaluated")
            inv_g = sum(1 for a in arch if a.get("status") == "invalid")
            outer_by_run[name] = {
                "evaluated": ev_g,
                "invalid": inv_g,
                "total": ev_g + inv_g,
            }

    factor_total = sum(v["total"] for v in factor_by_run.values())
    outer_total = sum(v["total"] for v in outer_by_run.values())
    n_trials = max(1, factor_total + outer_total)
    breakdown = {
        "factor_evaluations_by_run": factor_by_run,
        "factor_evaluations_total": factor_total,
        "outer_genome_proposals_by_run": outer_by_run,
        "outer_genome_proposals_total": outer_total,
        "excluded_derived_runs": excluded_derived,
        "formula": "n_trials = max(1, sum(initial_evaluated + repair_evaluated across non-derived runs) + sum(outer_genome_proposals across outer runs))",
    }
    interceptions = {
        "dsl_error_rounds": dsl_error_rounds,
        "static_lookahead_blocks": static_lookahead_blocks,
        "dynamic_causality_failures": dynamic_causality_failures,
    }
    return n_trials, breakdown, interceptions


def _safe_dsr_block(returns: np.ndarray, n_trials: int, basis: str, no_trade: bool) -> Dict[str, Any]:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    T = int(len(r))
    if T < 10:
        return {
            "dsr": None,
            "status": "insufficient_samples",
            "return_basis": basis,
            "sr_daily": None,
            "sr_annual": None,
            "sr0_daily": None,
            "T": T,
            "n_trials": int(n_trials),
        }
    if float(np.std(r, ddof=1)) == 0.0:
        return {
            "dsr": None,
            "status": "zero_variance_cash" if no_trade else "zero_variance",
            "return_basis": basis,
            "sr_daily": None,
            "sr_annual": None,
            "sr0_daily": None,
            "T": T,
            "n_trials": int(n_trials),
        }
    res = deflated_sharpe_ratio(r, n_trials=int(n_trials))
    return {
        "dsr": _clean_float(res.get("dsr")),
        "status": "ok" if _clean_float(res.get("dsr")) is not None else "insufficient_samples",
        "return_basis": basis,
        "sr_daily": _clean_float(res.get("sr_daily")),
        "sr_annual": _clean_float(res.get("sr_annual")),
        "sr0_daily": _clean_float(res.get("sr0_daily")),
        "T": int(res.get("T", T)),
        "n_trials": int(n_trials),
    }


def _compute_pbo_for_outer(
    info: Dict[str, Any],
    cfg: dict,
    da: Optional[DataAccess],
    *,
    synthetic: bool,
) -> Dict[str, Any]:
    ck = info.get("checkpoint") or {}
    arch = ck.get("archive") or []
    variants = [a for a in arch if a.get("status") not in ("seed", "rolled_back")]
    n_total = len(variants)
    S = 16
    lib: FactorLibrary = info["library"]

    if len(lib) == 0:
        return {
            "pbo": None,
            "status": "degenerate_identical_variants",
            "n_variants_total": n_total,
            "n_distinct_nonzero_variants": 0,
            "S": S,
            "note": "All outer generations produced empty libraries (0 distinct non-zero-variance variants).",
        }

    # Build cumulative factor sets per generation and evaluate meta_valid daily net returns
    gen_libs = generation_libraries(lib.to_dict())
    market = str(cfg["data"].get("market", "csi300"))
    benchmark = str(cfg["data"].get("benchmark", "SH000300"))
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))

    distinct_series: List[np.ndarray] = []
    for exprs in gen_libs.values():
        if not exprs:
            continue
        if synthetic:
            F_tr = _syn_factor_panel(exprs, market, "factor_train", cfg)
            F_mv = _syn_factor_panel(exprs, market, "meta_valid", cfg)
            y_tr = _syn_label_series(market, "factor_train")
            w = linear_icir_weights(F_tr, y_tr, min_stocks=min_stocks)
            sig = combine_linear(F_mv, w).dropna()
            res = _syn_run_backtest(
                sig, cfg, market, benchmark, "meta_valid",
                topk=int(cfg["backtest"]["topk"]), n_drop=int(cfg["backtest"]["n_drop"]),
            )
        else:
            assert da is not None
            raw_tr = da.load(exprs, "factor_train", market=market)
            raw_mv = da.load(exprs, "meta_valid", market=market)
            F_tr = pd.DataFrame({c: preprocess(raw_tr[c], cfg) for c in exprs})
            F_mv = pd.DataFrame({c: preprocess(raw_mv[c], cfg) for c in exprs})
            w = linear_icir_weights(F_tr, da.label("factor_train", market=market), min_stocks=min_stocks)
            sig = combine_linear(F_mv, w).dropna()
            st, en = da.segment("meta_valid")
            res = run_backtest(
                sig, cfg, st, en,
                topk=int(cfg["backtest"]["topk"]), n_drop=int(cfg["backtest"]["n_drop"]), benchmark=benchmark,
            )
        arr = (res.report["return"].astype(float) - res.report["cost"].astype(float)).to_numpy()
        if len(arr) < S or float(np.std(arr, ddof=1)) == 0.0:
            continue
        if not any(np.allclose(arr, prev, atol=1e-12, rtol=1e-12) for prev in distinct_series):
            distinct_series.append(arr)

    if len(distinct_series) < 2:
        return {
            "pbo": None,
            "status": "degenerate_identical_variants",
            "n_variants_total": n_total,
            "n_distinct_nonzero_variants": len(distinct_series),
            "S": S,
            "note": "Fewer than 2 distinct non-zero-variance return variants on meta_valid.",
        }

    M = np.column_stack(distinct_series)
    pbo_res = pbo_cscv(M, S=S)
    return {
        "pbo": _clean_float(pbo_res.get("pbo")),
        "status": "ok",
        "n_variants_total": n_total,
        "n_distinct_nonzero_variants": len(distinct_series),
        "S": S,
        "n_combinations": int(pbo_res.get("n_combinations", 0)),
        "logit_median": _clean_float(pbo_res.get("logit_median")),
        "note": "Computed via CSCV on meta_valid daily net returns across distinct generation libraries.",
    }


# ------------------------------------------------------------------ main pipeline
def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--runs", nargs="+", default=list(DEFAULT_RUNS))
    ap.add_argument("--out-dir", default="runs/final")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--skip-freeze-tag-check", action="store_true", default=False)
    ap.add_argument("--force-with-disclosure", default=None)
    ap.add_argument("--replay", action="store_true", default=False)
    return ap.parse_args(argv)


def _check_freeze_tag() -> Optional[str]:
    r = subprocess.run(
        ["git", "tag", "-l", "freeze"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if r.returncode == 0 and "freeze" in [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]:
        return "freeze"
    return None


def _freeze_tag_for_evaluation(*, skip_check: bool) -> Optional[str]:
    """Require a freeze marker before any real-data evaluation or lock write."""
    freeze_tag = _check_freeze_tag()
    if not skip_check and freeze_tag != "freeze":
        sys.exit(
            "Refusing lockbox execution because the git tag 'freeze' is absent. "
            "Complete pre-freeze verification and run `git tag -a freeze` first."
        )
    return freeze_tag


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = _parse_args(argv)
    cfg = load_config(args.config)
    out_dir = resolve_path(args.out_dir)

    # ---- Step 1: Reject --synthetic pointing to real runs/final or runs/FINAL_TEST.lock
    if args.synthetic:
        forbidden_dirs = {resolve_path("runs/final").resolve(), resolve_path("runs").resolve()}
        if out_dir.resolve() in forbidden_dirs or (out_dir / "FINAL_TEST.lock").resolve() == resolve_path("runs/FINAL_TEST.lock").resolve():
            sys.exit("Refusing --synthetic execution targeting runs/final or runs/FINAL_TEST.lock; pass an isolated --out-dir.")

    # ---- Step 2: Validate all input runs, libraries, and frozen PortfolioOrders
    run_infos: List[Dict[str, Any]] = []
    for raw_run in args.runs:
        rdir = _resolve_run_dir(raw_run, cfg)
        if not rdir.is_dir():
            sys.exit(f"Input run directory does not exist: {rdir}")
        man_file = rdir / "run_manifest.json"
        lib_file = rdir / "library.json"
        po_file = rdir / "portfolio" / "portfolio_order.json"
        for req in (man_file, lib_file, po_file):
            if not req.is_file():
                sys.exit(f"Missing required artifact in {rdir}: {req}")
        try:
            manifest = json.loads(man_file.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("run_manifest.json must be a JSON object")
        except Exception as e:
            sys.exit(f"Invalid run_manifest.json in {rdir}: {e}")
        try:
            lib = FactorLibrary.load(lib_file)
        except Exception as e:
            sys.exit(f"Invalid library.json in {rdir}: {e}")
        try:
            order = PortfolioOrder.from_dict(json.loads(po_file.read_text(encoding="utf-8")))
            validate_executable_order(order, lib.expressions())
        except Exception as e:
            sys.exit(f"Invalid portfolio_order.json in {rdir}: {e}")
        ck_file = rdir / "checkpoint.json"
        ck: Dict[str, Any] = {}
        if ck_file.is_file():
            try:
                ck = json.loads(ck_file.read_text(encoding="utf-8"))
            except Exception as e:
                sys.exit(f"Invalid checkpoint.json in {rdir}: {e}")
        run_infos.append({
            "run_name": rdir.name,
            "run_dir": rdir,
            "manifest": manifest,
            "library": lib,
            "order": order,
            "checkpoint": ck,
        })
    _assign_method_labels(run_infos)

    # ---- Step 3: Kernel integrity preflight
    manifest_path = preflight_integrity(cfg)
    kernel_sha = sha256_file(manifest_path) if (manifest_path and manifest_path.is_file()) else ""

    # ---- Step 4: Enforce `freeze` git tag in non-synthetic mode
    freeze_tag = None if args.synthetic else _freeze_tag_for_evaluation(skip_check=args.skip_freeze_tag_check)

    # ---- Step 5 & 6: Resolve lock paths and check existing locks before touching disk
    if args.synthetic:
        lock_paths = [out_dir / "FINAL_TEST.lock"]
    else:
        raw_locks = [resolve_path("runs/FINAL_TEST.lock"), out_dir / "FINAL_TEST.lock"]
        lock_paths = []
        seen_locks: set[Path] = set()
        for lp in raw_locks:
            rlp = lp.resolve()
            if rlp not in seen_locks:
                seen_locks.add(rlp)
                lock_paths.append(lp)

    disclosure = args.force_with_disclosure.strip() if isinstance(args.force_with_disclosure, str) else ""
    existing = [lp for lp in lock_paths if lp.exists()]
    if existing and not disclosure:
        sys.exit(
            f"Final test already executed (lock exists at {existing[0]}). "
            f"Re-running requires --force-with-disclosure \"<reason>\"."
        )

    # ---- Step 7: All pre-lock safety gates passed; write lock & create output dirs
    out_dir.mkdir(parents=True, exist_ok=True)
    nav_dir = out_dir / "nav"
    nav_dir.mkdir(parents=True, exist_ok=True)
    ts_now = dt.datetime.now(dt.timezone.utc).isoformat()
    lock_line = f"{ts_now} runs={[r['run_name'] for r in run_infos]} out_dir={out_dir} reason={disclosure or 'first run'}\n"
    for lp in lock_paths:
        lp.parent.mkdir(parents=True, exist_ok=True)
        with lp.open("a", encoding="utf-8") as f:
            f.write(lock_line)

    # ---- Identify E1 library for Ours+
    e1_info = next((r for r in run_infos if r["label"] == "E1"), None)
    if e1_info is None:
        e1_info = next((r for r in run_infos if r["manifest"].get("mode") == "outer_rsi"), run_infos[0])
    e1_exprs = e1_info["library"].expressions()

    base_market = str(cfg["data"].get("market", "csi300"))
    base_bench = str(cfg["data"].get("benchmark", "SH000300"))
    da_base: Optional[DataAccess] = None if args.synthetic else DataAccess(cfg, AccessLevel.FINAL)

    # ---- Evaluate B1 & Ours+ on main market (csi300)
    b1_op_main = _fit_alpha158_b1_and_ours_plus(
        cfg, da_base, e1_exprs, MAIN_SEGMENTS,
        market=base_market, benchmark=base_bench, synthetic=args.synthetic,
    )
    ours_plus_degenerates = bool(b1_op_main["degenerates"])

    # ---- Evaluate all input runs on main market (csi300)
    run_evals_main: Dict[str, Dict[str, Any]] = {}
    for info in run_infos:
        run_evals_main[info["label"]] = _evaluate_run_on_market(
            info, cfg, da_base, ALL_SEGMENTS,
            market=base_market, benchmark=base_bench, synthetic=args.synthetic,
        )

    # ---- Write NAV CSVs
    for seg in MAIN_SEGMENTS:
        b1_op_main["b1"]["results"][seg].report.to_csv(nav_dir / f"b1_{seg}.csv")
        b1_op_main["ours_plus"]["results"][seg].report.to_csv(nav_dir / f"ours_plus_{seg}.csv")
    for info in run_infos:
        lbl = info["label"]
        slug = info["slug"]
        ev = run_evals_main[lbl]
        for seg in ALL_SEGMENTS:
            ev["by_mode"]["frozen_order"][seg]["res"].report.to_csv(nav_dir / f"{slug}_{seg}.csv")
            for ctrl in ("linear_icir", "lgbm"):
                ev["by_mode"][ctrl][seg]["res"].report.to_csv(nav_dir / f"{slug}_{ctrl}_{seg}.csv")

    # ---- Build main_results_table.csv & ablation_table.csv
    main_rows: List[Dict[str, Any]] = []
    ablation_rows: List[Dict[str, Any]] = []

    has_canonical_main = any(info["label"] in {"E1", "B2", "B3"} for info in run_infos)
    main_input_labels = {"E1", "B2", "B3"} if has_canonical_main else {info["label"] for info in run_infos}

    op_note = "0 incremental AlphaGodel factors; degenerates to B1" if ours_plus_degenerates else ""
    for seg in MAIN_SEGMENTS:
        main_rows.append(_result_row(
            method="B1", run_name="baseline_alpha158", combiner_mode="lgbm", combiner="lgbm",
            segment=seg, library_size=b1_op_main["n_alpha"], effective_factors=b1_op_main["n_alpha"],
            ic_metrics=b1_op_main["b1"]["ic"][seg], mean_abs_corr=None,
            res=b1_op_main["b1"]["results"][seg], ours_plus_degenerates_to_b1=False, note="",
        ))
        main_rows.append(_result_row(
            method="Ours+", run_name="ours_plus", combiner_mode="lgbm", combiner="lgbm",
            segment=seg, library_size=b1_op_main["n_alpha"] + len(e1_exprs),
            effective_factors=b1_op_main["n_alpha"] + b1_op_main["eff_e1"],
            ic_metrics=b1_op_main["ours_plus"]["ic"][seg], mean_abs_corr=None,
            res=b1_op_main["ours_plus"]["results"][seg], ours_plus_degenerates_to_b1=ours_plus_degenerates,
            note=op_note,
        ))

    for info in run_infos:
        lbl = info["label"]
        rname = info["run_name"]
        lib_sz = len(info["library"])
        ev = run_evals_main[lbl]
        for mode in ("frozen_order", "linear_icir", "lgbm"):
            for seg in ALL_SEGMENTS:
                item = ev["by_mode"][mode][seg]
                row = _result_row(
                    method=lbl, run_name=rname, combiner_mode=mode, combiner=item["combiner"],
                    segment=seg, library_size=lib_sz, effective_factors=item["effective_factors"],
                    ic_metrics=item["ic_metrics"], mean_abs_corr=item["mean_abs_corr"],
                    res=item["res"], ours_plus_degenerates_to_b1=False, note=item["note"],
                )
                ablation_rows.append(row)
                if lbl in main_input_labels and seg in MAIN_SEGMENTS:
                    main_rows.append(row)

    _write_csv(out_dir / "main_results_table.csv", RESULTS_COLUMNS, main_rows)
    _write_csv(out_dir / "ablation_table.csv", RESULTS_COLUMNS, ablation_rows)

    # ---- Selection gap CSVs
    gap_files = _write_selection_gap_csvs(run_infos, cfg, out_dir, synthetic=args.synthetic)

    # ---- Trials, interceptions, DSR, PBO (before switching to csi500)
    n_trials, n_trials_breakdown, interceptions = _aggregate_trials_and_interceptions(run_infos)

    dsr_map: Dict[str, Any] = {}
    method_ft_entries: List[Tuple[str, BacktestResult]] = [
        ("B1", b1_op_main["b1"]["results"]["final_test"]),
        ("Ours+", b1_op_main["ours_plus"]["results"]["final_test"]),
    ]
    for info in run_infos:
        lbl = info["label"]
        method_ft_entries.append((lbl, run_evals_main[lbl]["by_mode"]["frozen_order"]["final_test"]["res"]))

    for lbl, ft_res in method_ft_entries:
        rep = ft_res.report
        net = rep["return"].astype(float) - rep["cost"].astype(float)
        excess = net - rep["bench"].astype(float)
        ex_dsr = _safe_dsr_block(excess.to_numpy(), n_trials, "daily_excess_return", ft_res.no_trade)
        net_dsr = _safe_dsr_block(net.to_numpy(), n_trials, "daily_net_return", ft_res.no_trade)
        note = (
            "no_trade=True cash portfolio (net return zero variance; excess_return = -bench)"
            if ft_res.no_trade
            else "DSR computed on final_test daily excess returns and net returns."
        )
        dsr_map[lbl] = {**ex_dsr, "dsr_net_return": net_dsr, "note": note}

    pbo_map: Dict[str, Any] = {}
    for info in run_infos:
        if info["manifest"].get("mode") == "outer_rsi":
            pbo_map[info["run_name"]] = _compute_pbo_for_outer(info, cfg, da_base, synthetic=args.synthetic)

    audit_payload = {
        "schema_version": "audit_dsr_pbo_v1",
        "n_trials": n_trials,
        "n_trials_breakdown": n_trials_breakdown,
        "dsl_and_lookahead_interceptions": interceptions,
        "dsr": dsr_map,
        "pbo": pbo_map,
    }
    audit_path = out_dir / "audit_dsr_pbo.json"
    _write_json_strict(audit_path, audit_payload)

    # ---- E5 Robustness matrix (csi300, double_cost, topk_30, topk_50, csi500)
    e5_by_label: Dict[str, Dict[str, Any]] = {}
    info_by_label = {r["label"]: r for r in run_infos}
    e5_methods = [m for m in E5_CORE_ORDER if m in {"B1", "Ours+"} or m in info_by_label]
    for info in run_infos:
        if info["label"] not in e5_methods:
            e5_methods.append(info["label"])

    rob_rows: List[Dict[str, Any]] = []
    base_oc = float(cfg["backtest"]["open_cost"])
    base_cc = float(cfg["backtest"]["close_cost"])
    base_topk = int(cfg["backtest"]["topk"])
    base_ndrop = int(cfg["backtest"]["n_drop"])

    # Helper for csi300 slices reusing final_test signal
    def _ft_signal_and_order(method: str) -> Tuple[Optional[pd.Series], bool, int, int, float, BacktestResult]:
        if method == "B1":
            return (b1_op_main["b1"]["preds"]["final_test"], False, base_topk, base_ndrop, 1.0 / base_topk,
                    b1_op_main["b1"]["results"]["final_test"])
        if method == "Ours+":
            return (b1_op_main["ours_plus"]["preds"]["final_test"], False, base_topk, base_ndrop, 1.0 / base_topk,
                    b1_op_main["ours_plus"]["results"]["final_test"])
        info = info_by_label[method]
        ord_m = info["order"]
        ft_item = run_evals_main[method]["by_mode"]["frozen_order"]["final_test"]
        sig_m = run_evals_main[method]["signals"].get("final_test")
        return (sig_m, ft_item["res"].no_trade, ord_m.topk, ord_m.n_drop, float(ord_m.max_weight), ft_item["res"])

    for m in e5_methods:
        sig_m, no_trade_m, topk_m, ndrop_m, mw_m, ft_res_m = _ft_signal_and_order(m)
        # 1) csi300 baseline
        rob_rows.append(_robustness_row(
            method=m, slice_name="csi300", segment="final_test", market=base_market, benchmark=base_bench,
            open_cost=base_oc, close_cost=base_cc, topk=topk_m, n_drop=ndrop_m, max_weight=mw_m,
            res=ft_res_m, note="cash contract" if no_trade_m else "",
        ))
        # 2) double_cost
        cfg_dc = copy.deepcopy(cfg)
        cfg_dc["backtest"]["open_cost"] = 0.0010
        cfg_dc["backtest"]["close_cost"] = 0.0030
        if no_trade_m or sig_m is None or sig_m.empty:
            res_dc = ft_res_m
            note_dc = "no_trade=True cash contract (0 cost regardless of fee multiplier)"
        elif args.synthetic:
            res_dc = _syn_run_backtest(sig_m, cfg_dc, base_market, base_bench, "final_test", topk=topk_m, n_drop=ndrop_m)
            note_dc = ""
        else:
            assert da_base is not None
            st, en = da_base.segment("final_test")
            res_dc = run_backtest(sig_m, cfg_dc, st, en, topk=topk_m, n_drop=ndrop_m, benchmark=base_bench)
            note_dc = ""
        rob_rows.append(_robustness_row(
            method=m, slice_name="double_cost", segment="final_test", market=base_market, benchmark=base_bench,
            open_cost=0.0010, close_cost=0.0030, topk=topk_m, n_drop=ndrop_m, max_weight=mw_m,
            res=res_dc, note=note_dc,
        ))

        # 3) topk_30 and 4) topk_50
        for s_name, k_target in (("topk_30", 30), ("topk_50", 50)):
            nd_target = min(ndrop_m, k_target)
            mw_target = max(mw_m, 1.0 / float(k_target))
            if no_trade_m or sig_m is None or sig_m.empty:
                res_k = ft_res_m
                note_k = f"no_trade=True cash contract (max_weight={mw_target})"
            elif k_target == topk_m and nd_target == ndrop_m:
                res_k = ft_res_m
                note_k = f"unrounded 1/{k_target} compatibility checked (max_weight={mw_target})"
            elif args.synthetic:
                res_k = _syn_run_backtest(sig_m, cfg, base_market, base_bench, "final_test", topk=k_target, n_drop=nd_target)
                note_k = f"max_weight adjusted to max(order.max_weight, 1/{k_target})={mw_target} (unrounded)"
            else:
                assert da_base is not None
                st, en = da_base.segment("final_test")
                res_k = run_backtest(sig_m, cfg, st, en, topk=k_target, n_drop=nd_target, benchmark=base_bench)
                note_k = f"max_weight adjusted to max(order.max_weight, 1/{k_target})={mw_target} (unrounded)"
            rob_rows.append(_robustness_row(
                method=m, slice_name=s_name, segment="final_test", market=base_market, benchmark=base_bench,
                open_cost=base_oc, close_cost=base_cc, topk=k_target, n_drop=nd_target, max_weight=mw_target,
                res=res_k, note=note_k,
            ))

    # 5) csi500 universe switch (deep-copy cfg + init_qlib(cfg_csi500) in real mode)
    cfg_500 = copy.deepcopy(cfg)
    if args.synthetic:
        csi500_bm = "SH000905"
        csi500_fb = False
    else:
        feat_root = resolve_path(cfg["data"]["provider_uri"]).resolve() / "features"
        has_905 = (feat_root / "sh000905").is_dir() or (feat_root / "SH000905").is_dir()
        if has_905:
            csi500_bm = "SH000905"
            csi500_fb = False
        else:
            csi500_bm = base_bench
            csi500_fb = True
    cfg_500["data"]["market"] = "csi500"
    cfg_500["data"]["benchmark"] = csi500_bm

    da_500: Optional[DataAccess] = None
    if not args.synthetic:
        init_qlib(cfg_500)
        da_500 = DataAccess(cfg_500, AccessLevel.FINAL, market="csi500")

    b1_op_500 = _fit_alpha158_b1_and_ours_plus(
        cfg_500, da_500, e1_exprs, ("final_test",),
        market="csi500", benchmark=csi500_bm, synthetic=args.synthetic,
    )
    run_evals_500: Dict[str, Dict[str, Any]] = {}
    for info in run_infos:
        run_evals_500[info["label"]] = _evaluate_run_on_market(
            info, cfg_500, da_500, ("final_test",),
            market="csi500", benchmark=csi500_bm, synthetic=args.synthetic,
            combiner_modes=("frozen_order",),
        )

    fb_note = f"fallback benchmark {csi500_bm} (SH000905 missing)" if csi500_fb else ""
    for m in e5_methods:
        if m == "B1":
            res_500 = b1_op_500["b1"]["results"]["final_test"]
            topk_m, ndrop_m, mw_m = base_topk, base_ndrop, 1.0 / base_topk
        elif m == "Ours+":
            res_500 = b1_op_500["ours_plus"]["results"]["final_test"]
            topk_m, ndrop_m, mw_m = base_topk, base_ndrop, 1.0 / base_topk
        else:
            ord_m = info_by_label[m]["order"]
            res_500 = run_evals_500[m]["by_mode"]["frozen_order"]["final_test"]["res"]
            topk_m, ndrop_m, mw_m = ord_m.topk, ord_m.n_drop, float(ord_m.max_weight)
        note_500 = "; ".join(x for x in ("no_trade=True cash contract" if res_500.no_trade else "", fb_note) if x)
        rob_rows.append(_robustness_row(
            method=m, slice_name="csi500", segment="final_test", market="csi500", benchmark=csi500_bm,
            open_cost=base_oc, close_cost=base_cc, topk=topk_m, n_drop=ndrop_m, max_weight=mw_m,
            res=res_500, note=note_500,
        ))

    rob_csv = out_dir / "robustness_e5.csv"
    rob_json = out_dir / "robustness_e5.json"
    _write_csv(rob_csv, ROBUSTNESS_COLUMNS, rob_rows)
    _write_json_strict(
        rob_json,
        {
            "schema_version": "robustness_e5_v1",
            "slices": ["csi300", "csi500", "double_cost", "topk_30", "topk_50"],
            "csi500_benchmark_used": csi500_bm,
            "csi500_benchmark_fallback": csi500_fb,
            "rows": rob_rows,
        },
    )

    # ---- final_summary.json
    methods_summary: Dict[str, Any] = {}
    for row in main_rows:
        if row["segment"] != "final_test":
            continue
        lbl = row["method"]
        if lbl not in methods_summary or row["combiner_mode"] in ("lgbm", "frozen_order"):
            if lbl not in methods_summary:
                methods_summary[lbl] = row
            elif row["combiner_mode"] == "frozen_order":
                methods_summary[lbl] = row

    data_identity = (
        {"mode": "synthetic", "market": base_market, "benchmark": base_bench}
        if args.synthetic
        else da_base.data_identity().to_dict()  # type: ignore[union-attr]
    )
    summary_payload = {
        "schema_version": "final_summary_v1",
        "synthetic": bool(args.synthetic),
        "freeze_tag": freeze_tag,
        "git_commit": git_head_info().get("commit", "unknown"),
        "kernel_manifest_sha256": kernel_sha,
        "data_identity": data_identity,
        "ours_plus_degenerates_to_b1": ours_plus_degenerates,
        "paid_llm_calls_during_final": 0,
        "spent_rmb_during_final": 0.0,
        "methods": methods_summary,
        "selection_gap_files": gap_files,
        "robustness_e5_path": str(rob_csv),
        "audit_dsr_pbo_path": str(audit_path),
    }
    _write_json_strict(out_dir / "final_summary.json", summary_payload)
    print(f"lockbox outputs ({len(main_rows)} main rows, {len(rob_rows)} E5 rows) -> {out_dir}")


if __name__ == "__main__":
    main()
