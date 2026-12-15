"""Compare Alpha158, standalone factors and Ours+ on Factor-Valid and Meta-Valid.

Run with --synthetic for a self-contained demonstration or supply --runs with
one or more research directories containing a library.json file.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.backtest import BacktestResult, attach_nav_columns, run_backtest  # noqa: E402
from alphagodel.core.composite import combine_linear, linear_icir_weights, train_lgbm  # noqa: E402
from alphagodel.core.data import AccessLevel, DataAccess, init_qlib  # noqa: E402
from alphagodel.core.evaluator import (  # noqa: E402
    daily_ic,
    factor_autocorr,
    ic_summary,
    preprocess,
    top_k_long_excess,
    top_k_summary,
)
from alphagodel.core.gate import paired_gate  # noqa: E402
from alphagodel.core.tracelog import write_json_atomic  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402

ALLOWED_SEGMENTS = ("factor_valid", "meta_valid")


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


def _lgbm_safe_df(df: pd.DataFrame, prefix: str) -> pd.DataFrame:
    out = df.copy()
    out.columns = [f"{prefix}_{i}" for i in range(len(out.columns))]
    return out


def _clean_dict(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _clean_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_dict(v) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    return obj


def _signal_stats(sig: pd.Series, y: pd.Series, topk: int, min_stocks: int) -> Tuple[Dict[str, Any], pd.Series, pd.Series]:
    sig_n = _norm_idx(sig.dropna().astype(float))
    y_n = _norm_idx(y)
    ric_s = daily_ic(sig_n, y_n, "spearman", min_stocks)
    ex_s = top_k_long_excess(sig_n, y_n, k=topk, min_stocks=min_stocks)
    stats = {
        "rank_ic": ic_summary(ric_s),
        "top_k_long_excess": top_k_summary(ex_s),
        "signal_autocorr_1d": factor_autocorr(sig_n),
    }
    return stats, ric_s, ex_s


def _eval_backtests(
    sig: pd.Series,
    cfg: dict,
    start: str,
    end: str,
    configs: Sequence[Tuple[int, int]],
    *,
    synthetic_y: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for topk, n_drop in configs:
        key = f"topk{topk}_drop{n_drop}"
        if synthetic_y is not None:
            ex = top_k_long_excess(sig, synthetic_y, k=topk, min_stocks=10)
            rep = pd.DataFrame(
                {"return": ex.to_numpy(dtype=float), "cost": np.zeros(len(ex)), "turnover": np.zeros(len(ex)), "bench": np.zeros(len(ex))},
                index=ex.index,
            )
            rep = attach_nav_columns(rep)
            out[key] = {
                "topk": topk,
                "n_drop": n_drop,
                "terminal_nav": {c: float(rep[c].iloc[-1]) for c in ("strategy_nav", "bench_nav", "excess_nav")} if not rep.empty else {},
                "metrics": {"annualized_return": float(ex.mean() * 252.0) if len(ex) else 0.0, "excess_annualized_return": float(ex.mean() * 252.0) if len(ex) else 0.0},
            }
        else:
            res: BacktestResult = run_backtest(sig, cfg, start, end, topk=topk, n_drop=n_drop)
            rep = res.report
            out[key] = {
                "topk": topk,
                "n_drop": n_drop,
                "n_days": len(rep),
                "terminal_nav": {c: float(rep[c].iloc[-1]) for c in ("strategy_nav", "bench_nav", "excess_nav")},
                "metrics": res.metrics,
            }
    return out


def evaluate_ours_plus_valid(
    cfg: dict,
    run_specs: Sequence[Tuple[str, Dict[str, str]]],
    *,
    bt_configs: Sequence[Tuple[int, int]] = ((50, 5), (50, 2)),
    synthetic: bool = False,
) -> Dict[str, Any]:
    """Controlled B1 vs Standalone vs Ours+ (Alpha158 + Discovered Factors) on Factor-Valid and Meta-Valid only."""
    min_stocks = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))
    topk_ref = int(cfg.get("backtest", {}).get("topk", 50))
    lgbm_params = dict(cfg["composite"]["lgbm_params"])
    lgbm_params.setdefault("seed", int(cfg.get("project", {}).get("seed", 2026)))
    lgbm_params.setdefault("deterministic", True)
    lgbm_params.setdefault("force_col_wise", True)

    if synthetic:
        from alphagodel.synthetic import synthetic_series

        min_stocks = 10
        # Plant a signal in independent feature noise for a deterministic pipeline check.
        y_by_seg = {seg: synthetic_series("label", seg) for seg in ("factor_train", "factor_valid", "meta_valid")}
        X_by_seg = {}
        for seg in ("factor_train", "factor_valid", "meta_valid"):
            cols = {f"a_{i}": synthetic_series(f"a158_{i}", seg) + (0.08 * y_by_seg[seg] if i < 2 else 0.0) for i in range(8)}
            X_by_seg[seg] = _norm_idx(pd.DataFrame(cols))
        seg_bounds = {seg: ("2020-01-01", "2020-06-01") for seg in ALLOWED_SEGMENTS}

        def load_factors(exprs: Dict[str, str], seg: str) -> pd.DataFrame:
            return _norm_idx(pd.DataFrame({
                k: preprocess(synthetic_series(v, seg) + 0.20 * y_by_seg[seg], cfg) for k, v in exprs.items()
            }))
    else:
        init_qlib(cfg)
        da = DataAccess(cfg, AccessLevel.GATE)
        from qlib.contrib.data.handler import Alpha158
        from qlib.data.dataset import DatasetH
        from qlib.data.dataset.handler import DataHandlerLP

        tr = da.segment("factor_train")
        va = da.segment("factor_valid")
        mv = da.segment("meta_valid")
        seg_bounds = {"factor_valid": va, "meta_valid": mv}
        handler = Alpha158(
            instruments=cfg["data"]["market"],
            start_time=tr[0],
            end_time=mv[1],
            fit_start_time=tr[0],
            fit_end_time=tr[1],
        )
        ds = DatasetH(handler, segments={"train": tr, "valid": va, "factor_valid": va, "meta_valid": mv})
        df_tr = ds.prepare("train", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
        df_va = ds.prepare("valid", col_set=["feature", "label"], data_key=DataHandlerLP.DK_L)
        X_by_seg = {
            "factor_train": _norm_idx(df_tr["feature"]),
            "factor_valid_train": _norm_idx(df_va["feature"]),
            "factor_valid": _norm_idx(ds.prepare("factor_valid", col_set="feature", data_key=DataHandlerLP.DK_I)),
            "meta_valid": _norm_idx(ds.prepare("meta_valid", col_set="feature", data_key=DataHandlerLP.DK_I)),
        }
        y_by_seg = {
            "factor_train": _norm_idx(df_tr["label"].iloc[:, 0]),
            "factor_valid_train": _norm_idx(df_va["label"].iloc[:, 0]),
            "factor_valid": _norm_idx(da.label("factor_valid")),
            "meta_valid": _norm_idx(da.label("meta_valid")),
        }

        def load_factors(exprs: Dict[str, str], seg: str) -> pd.DataFrame:
            raw = da.load(exprs, seg)
            return _norm_idx(pd.DataFrame({c: preprocess(raw[c], cfg) for c in exprs}))

    # 1) Controlled B1 (Alpha158 + train_lgbm with identical seed & params)
    X_tr_b1 = _lgbm_safe_df(X_by_seg["factor_train"], "a158")
    X_va_b1_fit = _lgbm_safe_df(X_by_seg.get("factor_valid_train", X_by_seg["factor_valid"]), "a158")
    y_tr_fit = y_by_seg["factor_train"]
    y_va_fit = y_by_seg.get("factor_valid_train", y_by_seg["factor_valid"])
    n_alpha = int(X_tr_b1.shape[1])

    booster_b1 = train_lgbm(X_tr_b1, y_tr_fit, X_va_b1_fit, y_va_fit, lgbm_params)
    b1_out: Dict[str, Any] = {"n_features": n_alpha, "segments": {}}
    b1_daily_ric: Dict[str, pd.Series] = {}
    b1_daily_ex: Dict[str, pd.Series] = {}
    for seg in ALLOWED_SEGMENTS:
        X_ev = _lgbm_safe_df(X_by_seg[seg], "a158")
        pred = pd.Series(booster_b1.predict(X_ev), index=X_ev.index, dtype=float).dropna()
        st, ric_s, ex_s = _signal_stats(pred, y_by_seg[seg], topk_ref, min_stocks)
        b1_daily_ric[seg] = ric_s
        b1_daily_ex[seg] = ex_s
        b1_out["segments"][seg] = {
            **st,
            "backtests": _eval_backtests(
                pred, cfg, seg_bounds[seg][0], seg_bounds[seg][1], bt_configs,
                synthetic_y=y_by_seg[seg] if synthetic else None,
            ),
        }

    # 2) Standalone + Ours+ (Alpha158 + discovered factors) for each run
    methods_out: Dict[str, Any] = {}
    for label, exprs in run_specs:
        if not exprs:
            methods_out[label] = {"n_factors": 0, "degenerates_to_b1": True}
            continue

        F_tr = load_factors(exprs, "factor_train")
        F_va = load_factors(exprs, "factor_valid")
        F_mv = load_factors(exprs, "meta_valid")
        F_map = {"factor_valid": F_va, "meta_valid": F_mv}

        # 2a) Standalone linear_icir
        w_lin = linear_icir_weights(F_tr, y_by_seg["factor_train"], min_stocks=min_stocks)
        standalone_lin: Dict[str, Any] = {"factor_weights": {k: float(v) for k, v in w_lin.items()}, "segments": {}}
        for seg in ALLOWED_SEGMENTS:
            sig_lin = combine_linear(F_map[seg], w_lin).dropna()
            st, ric_s, ex_s = _signal_stats(sig_lin, y_by_seg[seg], topk_ref, min_stocks)
            g_vs_b1 = paired_gate(ric_s, b1_daily_ric[seg], k=1, enabled=True)
            standalone_lin["segments"][seg] = {
                **st,
                "vs_b1_rank_ic_tstat": g_vs_b1.t_stat,
                "vs_b1_rank_ic_diff": g_vs_b1.mean_diff,
                "backtests": _eval_backtests(
                    sig_lin, cfg, seg_bounds[seg][0], seg_bounds[seg][1], bt_configs,
                    synthetic_y=y_by_seg[seg] if synthetic else None,
                ),
            }

        # 2b) Standalone LGBM (when >= 2 factors)
        standalone_lgbm: Optional[Dict[str, Any]] = None
        if len(exprs) >= 2:
            booster_sa = train_lgbm(
                _lgbm_safe_df(F_tr, "ag"), y_by_seg["factor_train"],
                _lgbm_safe_df(F_va, "ag"), y_by_seg["factor_valid"], lgbm_params,
            )
            standalone_lgbm = {"segments": {}}
            for seg in ALLOWED_SEGMENTS:
                F_ev_safe = _lgbm_safe_df(F_map[seg], "ag")
                sig_sa = pd.Series(booster_sa.predict(F_ev_safe), index=F_ev_safe.index, dtype=float).dropna()
                st, ric_s, ex_s = _signal_stats(sig_sa, y_by_seg[seg], topk_ref, min_stocks)
                standalone_lgbm["segments"][seg] = {
                    **st,
                    "backtests": _eval_backtests(
                        sig_sa, cfg, seg_bounds[seg][0], seg_bounds[seg][1], bt_configs,
                        synthetic_y=y_by_seg[seg] if synthetic else None,
                    ),
                }

        # 2c) Controlled Ours+ = Alpha158 + Discovered Factors (same train_lgbm & seed)
        F_tr_safe = _lgbm_safe_df(F_tr, "ag").reindex(X_tr_b1.index)
        F_va_safe = _lgbm_safe_df(F_va, "ag").reindex(X_va_b1_fit.index)
        X_tr_op = pd.concat([X_tr_b1, F_tr_safe], axis=1)
        X_va_op = pd.concat([X_va_b1_fit, F_va_safe], axis=1)
        booster_op = train_lgbm(X_tr_op, y_tr_fit, X_va_op, y_va_fit, lgbm_params)
        imp = booster_op.feature_importance(importance_type="gain")
        disc_imp = imp[n_alpha:]
        total_imp = float(np.sum(imp))
        eff_disc = int(np.sum(disc_imp > 0))
        disc_gain_share = float(np.sum(disc_imp) / total_imp) if total_imp > 0 else 0.0
        disc_gains = {fid: float(disc_imp[i]) for i, fid in enumerate(exprs.keys())}

        ours_plus: Dict[str, Any] = {
            "n_alpha158": n_alpha,
            "n_discovered": len(exprs),
            "effective_discovered": eff_disc,
            "discovered_gain_share": disc_gain_share,
            "discovered_feature_gains": disc_gains,
            "segments": {},
        }
        for seg in ALLOWED_SEGMENTS:
            X_ev_a = _lgbm_safe_df(X_by_seg[seg], "a158")
            F_ev_safe = _lgbm_safe_df(F_map[seg], "ag").reindex(X_ev_a.index)
            X_ev_op = pd.concat([X_ev_a, F_ev_safe], axis=1)
            pred_op = pd.Series(booster_op.predict(X_ev_op), index=X_ev_op.index, dtype=float).dropna()
            st, ric_s, ex_s = _signal_stats(pred_op, y_by_seg[seg], topk_ref, min_stocks)
            g_ric = paired_gate(ric_s, b1_daily_ric[seg], k=1, enabled=True)
            g_top = paired_gate(ex_s, b1_daily_ex[seg], k=1, enabled=True)
            ours_plus["segments"][seg] = {
                **st,
                "marginal_vs_b1": {
                    "delta_rank_ic": g_ric.mean_diff,
                    "rank_ic_nw_tstat": g_ric.t_stat,
                    "delta_top_k_daily_excess": g_top.mean_diff,
                    "delta_top_k_ann_excess": g_top.mean_diff * 252.0 if math.isfinite(g_top.mean_diff) else None,
                    "top_k_nw_tstat": g_top.t_stat,
                    "n_days": g_ric.n_days,
                },
                "backtests": _eval_backtests(
                    pred_op, cfg, seg_bounds[seg][0], seg_bounds[seg][1], bt_configs,
                    synthetic_y=y_by_seg[seg] if synthetic else None,
                ),
            }

        methods_out[label] = {
            "n_factors": len(exprs),
            "degenerates_to_b1": False,
            "standalone_linear_icir": standalone_lin,
            "standalone_lgbm": standalone_lgbm,
            "ours_plus": ours_plus,
        }

    return _clean_dict({
        "schema_version": "ours_plus_valid_v1",
        "access_level": "GATE",
        "segments_evaluated": list(ALLOWED_SEGMENTS),
        "final_test_touched": False,
        "synthetic": bool(synthetic),
        "b1_alpha158": b1_out,
        "methods": methods_out,
    })


def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default="configs/exp/main_rsi_v3.yaml")
    ap.add_argument("--runs", nargs="+", help="run directories containing library.json")
    ap.add_argument("--out", help="output JSON path (default: stdout)")
    ap.add_argument("--synthetic", action="store_true", help="use simulated features, labels and returns")
    args = ap.parse_args(argv)
    if not args.runs and not args.synthetic:
        ap.error("--runs is required unless --synthetic is set")

    specs: Dict[str, Dict[str, str]] = {}
    for run in args.runs or ():
        run_dir = resolve_path(run)
        library = run_dir / "library.json"
        if not library.is_file():
            ap.error(f"missing factor library: {library}")
        if run_dir.name in specs:
            ap.error(f"run directories must have distinct names: {run_dir.name}")
        specs[run_dir.name] = FactorLibrary.load(library).expressions()

    if not args.runs:
        # In synthetic mode the expression strings are deterministic random seeds.
        specs["demo"] = {"factor_a": "synthetic_a", "factor_b": "synthetic_b"}

    cfg = load_config(args.config)
    res = evaluate_ours_plus_valid(cfg, list(specs.items()), synthetic=args.synthetic)
    if args.out:
        out_path = resolve_path(args.out)
        write_json_atomic(out_path, res)
        print(f"wrote Ours+ valid comparison -> {out_path}")
    else:
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
