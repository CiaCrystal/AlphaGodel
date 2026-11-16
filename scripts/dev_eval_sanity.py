"""Sanity & speed check for the real Qlib Evaluator, LGBM combiner & Factor-Valid backtest (INNER access only).

    python scripts/dev_eval_sanity.py

Evaluates 4 textbook A-share factors against a 5-factor reference library, trains LightGBM on
Factor-Train (early-stopped on Factor-Valid), and backtests the 5-day reversal z-score signal on
Factor-Valid (2020-2021). Never accesses Meta-Valid or Final-Test.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.backtest import run_backtest  # noqa: E402
from alphagodel.core.composite import train_lgbm  # noqa: E402
from alphagodel.core.data import AccessLevel, DataAccess  # noqa: E402
from alphagodel.core.evaluator import Evaluator, cs_zscore, daily_ic, ic_summary  # noqa: E402
from alphagodel.schemas import FactorCard  # noqa: E402

SANITY_FACTORS = [
    FactorCard(
        fid="rev_5d",
        hypothesis="Short-term 5-day return reversal driven by retail overreaction and liquidity provision.",
        mechanism="behavioral_overreaction",
        expression="-1 * ($close / Ref($close, 5) - 1)",
        expected_sign=1,
    ),
    FactorCard(
        fid="low_vol_20d",
        hypothesis="Low 20-day return volatility outperforms lottery-like high-volatility stocks under T+1 and short-sale constraints.",
        mechanism="lottery_preference",
        expression="-1 * Std($close / Ref($close, 1) - 1, 20)",
        expected_sign=1,
    ),
    FactorCard(
        fid="abn_vol_5_60",
        hypothesis="Abnormal 5d/60d volume surge reflects attention-driven buying pressure that subsequently mean-reverts.",
        mechanism="attention_turnover",
        expression="-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
        expected_sign=1,
    ),
    FactorCard(
        fid="close_vs_vwap",
        hypothesis="Intraday close relative to VWAP captures late-session price pressure that reverses over subsequent days.",
        mechanism="microstructure_reversal",
        expression="($close - $vwap) / $vwap",
        expected_sign=-1,
    ),
]

REFERENCE_LIBRARY = {
    "lib_mom20": "$close / Ref($close, 20) - 1",
    "lib_amt_ratio": "Mean($amount, 5) / (Mean($amount, 20) + 1e-12)",
    "lib_range20": "Mean(($high - $low) / ($close + 1e-12), 20)",
    "lib_pv_corr10": "-1 * Corr($close, $volume, 10)",
    "lib_vol10": "-1 * Std($close / Ref($close, 1) - 1, 10)",
}


def _fmt_report(rep, rank_icir_tr: float, cold_s: float, disk_hit_s: float, warm_s: float) -> str:
    return (
        f"[{rep.fid}] error={rep.error}\n"
        f"  Train : RankIC={rep.rank_ic_train:+.4f}  RankICIR={rank_icir_tr:+.4f}  "
        f"IC={rep.ic_train:+.4f}  ICIR={rep.icir_train:+.4f}\n"
        f"  Valid : RankIC={rep.rank_ic_valid:+.4f}  RankICIR={rep.rank_icir_valid:+.4f}  "
        f"IC={rep.ic_valid:+.4f}  ICIR={rep.icir_valid:+.4f}\n"
        f"  Checks: autocorr_1d={rep.autocorr_1d:.4f}  max_corr_lib={rep.max_corr_lib:.4f}  "
        f"causality_ok={rep.causality_ok}  sign_consistent={rep.sign_consistent}  "
        f"depth={rep.ast_depth}  n_ops={rep.n_ops}\n"
        f"  ByYear: {rep.ic_by_year}\n"
        f"  Timing: cold={cold_s:.2f}s | disk_cache_hit={disk_hit_s:.2f}s | warm_mem_hit={warm_s:.2f}s"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--cold-bench", action="store_true", help="Benchmark cold load in an isolated cache dir first")
    args = ap.parse_args()

    cfg = load_config(args.config)

    cold_times = {}
    cold_bench_total_s = None
    if args.cold_bench:
        cold_cfg = load_config(args.config)
        cold_dir = resolve_path("runs/_cache/dev_cold_bench")
        if cold_dir.exists():
            shutil.rmtree(cold_dir)
        cold_cfg["data"]["cache_dir"] = "runs/_cache/dev_cold_bench"
        t_cold_start = time.perf_counter()
        ev_cold = Evaluator(cold_cfg, DataAccess(cold_cfg, AccessLevel.INNER))
        # End-to-end cold timing: evaluate cards against reference library without pre-warming
        for card in SANITY_FACTORS:
            t0 = time.perf_counter()
            ev_cold.evaluate(card, library_exprs=REFERENCE_LIBRARY)
            cold_times[card.fid] = time.perf_counter() - t0
        cold_bench_total_s = time.perf_counter() - t_cold_start
        shutil.rmtree(cold_dir, ignore_errors=True)

    data = DataAccess(cfg, AccessLevel.INNER)
    ev_init = Evaluator(cfg, data)
    for card in SANITY_FACTORS:
        t0 = time.perf_counter()
        ev_init.evaluate(card, library_exprs=REFERENCE_LIBRARY)
        if card.fid not in cold_times:
            cold_times[card.fid] = time.perf_counter() - t0

    reports = []
    disk_times = {}
    for card in SANITY_FACTORS:
        ev_disk = Evaluator(cfg, DataAccess(cfg, AccessLevel.INNER))
        t0 = time.perf_counter()
        rep = ev_disk.evaluate(card, library_exprs=REFERENCE_LIBRARY)
        disk_times[card.fid] = time.perf_counter() - t0
        reports.append(rep)

    warm_times = {}
    rank_icir_train = {}
    ms = cfg["evaluator"].get("min_stocks_per_day", 30)
    for card in SANITY_FACTORS:
        t0 = time.perf_counter()
        ev_init.evaluate(card, library_exprs=REFERENCE_LIBRARY)
        warm_times[card.fid] = time.perf_counter() - t0
        ic_tr_s = daily_ic(ev_init.factor_values(card.expression, "factor_train"), ev_init.label("factor_train"), "spearman", ms)
        rank_icir_train[card.fid] = ic_summary(ic_tr_s)["ir"]

    print("=== 1. Evaluator Sanity Check (Factor-Train 2012-2019 / Factor-Valid 2020-2021) ===")
    for rep in reports:
        print(_fmt_report(rep, rank_icir_train[rep.fid], cold_times[rep.fid], disk_times[rep.fid], warm_times[rep.fid]))

    # 2. LightGBM combiner on the 4 factors (Factor-Train -> Factor-Valid early stopping)
    exprs_4 = {c.fid: c.expression for c in SANITY_FACTORS}
    F_tr = pd.DataFrame({k: ev_init.factor_values(v, "factor_train") for k, v in exprs_4.items()})
    F_va = pd.DataFrame({k: ev_init.factor_values(v, "factor_valid") for k, v in exprs_4.items()})
    y_tr, y_va = ev_init.label("factor_train"), ev_init.label("factor_valid")
    t0 = time.perf_counter()
    booster = train_lgbm(F_tr, y_tr, F_va, y_va, cfg["composite"]["lgbm_params"])
    lgbm_s = time.perf_counter() - t0
    pred_va = pd.Series(booster.predict(F_va), index=F_va.index)
    lgbm_ric = ic_summary(daily_ic(pred_va, y_va, "spearman", ms))
    print(f"\n=== 2. LightGBM 4-Factor Combiner (Factor-Valid) ===")
    print(f"  best_iteration={booster.best_iteration}  train_time={lgbm_s:.2f}s  "
          f"Valid_RankIC={lgbm_ric['mean']:+.4f}  Valid_RankICIR={lgbm_ric['ir']:+.4f}")

    # 3. Backtest 5-day reversal z-score signal on Factor-Valid ONLY
    va_start, va_end = data.segment("factor_valid")
    raw_rev = data.load({"rev": SANITY_FACTORS[0].expression}, "factor_valid")["rev"]
    sig_rev = cs_zscore(raw_rev.replace([float("inf"), float("-inf")], float("nan"))).dropna()
    t0 = time.perf_counter()
    bt = run_backtest(sig_rev, cfg, va_start, va_end)
    bt_s = time.perf_counter() - t0
    print(f"\n=== 3. Factor-Valid Backtest: rev_5d CS Z-Score ({va_start} .. {va_end}) [time={bt_s:.2f}s, days={len(bt.report)}] ===")
    for k, v in bt.metrics.items():
        print(f"  {k:28s}: {v:+.6f}")

    import resource
    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = max_rss / (1024 * 1024) if sys.platform == "darwin" else max_rss / 1024
    print(f"\n=== 4. Performance & Memory Summary ===")
    print(f"  Peak RSS: {rss_mb:.2f} MB")
    if cold_bench_total_s is not None:
        print(f"  Total Cold Benchmark Time: {cold_bench_total_s:.2f}s (<30s target: {'PASS' if cold_bench_total_s < 30 else 'FAIL'})")
    max_warm = max(warm_times.values()) if warm_times else 0.0
    print(f"  Max Warm Memory Hit Time: {max_warm:.4f}s (<10s target: {'PASS' if max_warm < 10 else 'FAIL'})")


if __name__ == "__main__":
    main()
