"""M1 zero-cost end-to-end integration verification (Owner: P1, T04).

Provides reproducible verification for:
1. Preset classic 4-factor library (strictly Train/Valid selected, labeled human_preset_mock_workflow_library)
   -> Mock PortfolioManager -> validated non-empty PortfolioOrder -> signal construction (linear_icir & lgbm)
   -> Factor-Valid Qlib TopkDropout backtest -> daily NAV & 8 metrics vs B1 (Alpha158 + LightGBM).
2. Explicit order constraint enforcement (rejecting incompatible max_weight < 1/topk; empty factors=[] -> flat cash).
3. Formal 2-generation R=1 gate smoke run on real Qlib data + MockBackend with kernel manifest enforced and
   non-empty preset library, outputting ONLY design-permitted scalar gate diagnostics (0 Meta daily series, 0 Final-Test).

Usage:
    .venv/bin/python scripts/dev_m1_integration.py --mode portfolio --portfolio-dir runs/t04_m1_portfolio_valid --clean
    .venv/bin/python scripts/dev_m1_integration.py --mode gate-smoke --portfolio-dir runs/t04_m1_portfolio_valid --gate-run-name t04_m1_gate_smoke --clean
    .venv/bin/python scripts/dev_m1_integration.py --mode all --clean
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.portfolio_manager import PortfolioManager  # noqa: E402
from alphagodel.config import PROJECT_ROOT, load_config, resolve_path  # noqa: E402
from alphagodel.core.backtest import (  # noqa: E402
    OrderConstraintError,
    attach_nav_columns,
    compute_metrics,
    execute_portfolio_order,
)
from alphagodel.core.data import AccessLevel, DataAccess  # noqa: E402
from alphagodel.core.evaluator import Evaluator  # noqa: E402
from alphagodel.core.integrity import sha256_file  # noqa: E402
from alphagodel.core.llm import build_client  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.runtime import preflight_integrity  # noqa: E402
from alphagodel.schemas import FactorCard, PortfolioOrder  # noqa: E402

LIBRARY_PROVENANCE = (
    "human_preset_mock_workflow_library: 4 a-priori textbook A-share factors fixed in T01/T01R "
    "(Factor-Train / Factor-Valid only; NOT autonomous LLM discovery; zero parameter tuning)"
)

PRESET_CLASSIC_FACTORS: List[FactorCard] = [
    FactorCard(
        fid="rev_5d",
        hypothesis="Short-term 5-day return reversal driven by retail overreaction and liquidity provision.",
        mechanism="behavioral_overreaction",
        expression="-1 * ($close / Ref($close, 5) - 1)",
        expected_sign=1,
        genome_version="preset_classic_v0",
        tags=["human_preset_mock_workflow", "reversal"],
    ),
    FactorCard(
        fid="low_vol_20d",
        hypothesis="Low 20-day return volatility outperforms lottery-like high-volatility stocks under T+1 and short-sale constraints.",
        mechanism="lottery_preference",
        expression="-1 * Std($close / Ref($close, 1) - 1, 20)",
        expected_sign=1,
        genome_version="preset_classic_v0",
        tags=["human_preset_mock_workflow", "low_volatility"],
    ),
    FactorCard(
        fid="abn_vol_5_60",
        hypothesis="Abnormal 5d/60d volume surge reflects attention-driven buying pressure that subsequently mean-reverts.",
        mechanism="attention_turnover",
        expression="-1 * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
        expected_sign=1,
        genome_version="preset_classic_v0",
        tags=["human_preset_mock_workflow", "volume"],
    ),
    FactorCard(
        fid="close_vs_vwap",
        hypothesis="Intraday close relative to VWAP captures late-session price pressure that reverses over subsequent days.",
        mechanism="microstructure_reversal",
        expression="($close - $vwap) / $vwap",
        expected_sign=-1,
        genome_version="preset_classic_v0",
        tags=["human_preset_mock_workflow", "microstructure"],
    ),
]


def _rss_mb() -> float:
    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return max_rss / (1024 * 1024) if sys.platform == "darwin" else max_rss / 1024


def run_portfolio_verification(cfg: dict, out_dir: Path, clean: bool = False) -> Dict[str, Any]:
    t0 = time.perf_counter()
    preflight_integrity(cfg, no_manifest=False)

    if clean and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ledger_path = resolve_path("runs/LEDGER.jsonl")
    ledger_before = sha256_file(ledger_path) if ledger_path.is_file() else None

    da = DataAccess(cfg, AccessLevel.INNER)
    ev = Evaluator(cfg, da)

    t_eval0 = time.perf_counter()
    lib = FactorLibrary()
    factor_eval_rows = []
    for card in PRESET_CLASSIC_FACTORS:
        rep = ev.evaluate(card, library_exprs=lib.expressions())
        lib.add(card, rep, generation=0)
        factor_eval_rows.append({
            "fid": card.fid,
            "expression": card.expression,
            "expected_sign": card.expected_sign,
            "rank_ic_train": round(rep.rank_ic_train, 6),
            "rank_ic_valid": round(rep.rank_ic_valid, 6),
            "rank_icir_valid": round(rep.rank_icir_valid, 6),
            "autocorr_1d": round(rep.autocorr_1d, 6),
            "max_corr_lib": round(rep.max_corr_lib, 6),
            "causality_ok": rep.causality_ok,
            "sign_consistent": rep.sign_consistent,
        })
    eval_elapsed_s = time.perf_counter() - t_eval0
    preset_lib_path = out_dir / "preset_library.json"
    lib.save(preset_lib_path)

    # 1) Mock PortfolioManager -> validated non-empty PortfolioOrder
    mock_llm = build_client(cfg, out_dir / "pm_mock_cache.jsonl", None, None, mock=True)
    pm = PortfolioManager(mock_llm, None)
    lib_stats = [
        {
            "fid": e.card.fid,
            "mechanism": e.card.mechanism,
            "expression": e.card.expression,
            "rank_ic_train": round(e.report.rank_ic_train, 4),
            "rank_ic_valid": round(e.report.rank_ic_valid, 4),
            "rank_icir_valid": round(e.report.rank_icir_valid, 4),
        }
        for e in lib.entries.values()
    ]
    order_lin = pm.decide(lib_stats, call_tag="t04_m1/portfolio_manager")
    assert order_lin.factors == [c.fid for c in PRESET_CLASSIC_FACTORS], f"Unexpected PM factors: {order_lin.factors}"
    (out_dir / "portfolio_order.json").write_text(
        json.dumps({"provenance": LIBRARY_PROVENANCE, "order": order_lin.to_dict()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2) Execute linear_icir PortfolioOrder on Factor-Valid
    t_bt_lin0 = time.perf_counter()
    bt_lin = execute_portfolio_order(order_lin, lib.expressions(), cfg, data=da, eval_segment="factor_valid")
    bt_lin_s = time.perf_counter() - t_bt_lin0
    nav_lin_path = out_dir / "nav_factor_valid_linear_icir.csv"
    bt_lin.report.to_csv(nav_lin_path)

    # 3) Execute pre-registered lgbm combiner variant on the exact same 4 factors (zero tuning)
    order_lgbm = PortfolioOrder(
        factors=list(order_lin.factors),
        combiner="lgbm",
        topk=order_lin.topk,
        n_drop=order_lin.n_drop,
        max_weight=order_lin.max_weight,
        rationale="pre-registered lgbm combiner counterpart on preset 4-factor library (no hyperparameter tuning)",
    )
    t_bt_lgb0 = time.perf_counter()
    bt_lgbm = execute_portfolio_order(order_lgbm, lib.expressions(), cfg, data=da, eval_segment="factor_valid")
    bt_lgbm_s = time.perf_counter() - t_bt_lgb0
    nav_lgbm_path = out_dir / "nav_factor_valid_lgbm.csv"
    bt_lgbm.report.to_csv(nav_lgbm_path)

    # 4) Verify empty order no-trade & incompatible max_weight rejection
    bt_empty = execute_portfolio_order(
        PortfolioOrder(factors=[], combiner="linear_icir", topk=50, n_drop=5, max_weight=0.05, rationale="empty"),
        lib.expressions(),
        cfg,
        data=da,
        eval_segment="factor_valid",
    )
    assert bt_empty.no_trade is True
    assert bt_empty.metrics["annualized_return"] == 0.0 and bt_empty.metrics["annualized_turnover"] == 0.0
    assert float(bt_empty.report["strategy_nav"].iloc[-1]) == 1.0

    rejected_max_weight = False
    reject_msg = ""
    try:
        execute_portfolio_order(
            PortfolioOrder(factors=["rev_5d"], combiner="linear_icir", topk=20, n_drop=2, max_weight=0.02),
            lib.expressions(),
            cfg,
            data=da,
            eval_segment="factor_valid",
        )
    except OrderConstraintError as e:
        rejected_max_weight = True
        reject_msg = str(e)
    assert rejected_max_weight, "Incompatible max_weight (1/20=0.05 > 0.02) was not rejected!"

    # 5) Load same-split / same-label / same-cost B1 (Alpha158 + LightGBM) Factor-Valid report for comparison
    b1_report_path = resolve_path("runs/baseline_alpha158/report_factor_valid.csv")
    b1_comparison: Dict[str, Any] = {"available": False}
    if b1_report_path.is_file():
        b1_df = pd.read_csv(b1_report_path, index_col=0, parse_dates=True)
        b1_df = attach_nav_columns(b1_df)
        b1_metrics = compute_metrics(b1_df)
        b1_comparison = {
            "available": True,
            "report_path": str(b1_report_path),
            "days": int(len(b1_df)),
            "start": str(b1_df.index.min())[:10],
            "end": str(b1_df.index.max())[:10],
            "final_strategy_nav": round(float(b1_df["strategy_nav"].iloc[-1]), 6),
            "final_bench_nav": round(float(b1_df["bench_nav"].iloc[-1]), 6),
            "final_excess_nav": round(float(b1_df["excess_nav"].iloc[-1]), 6),
            "metrics": {k: round(v, 6) for k, v in b1_metrics.items()},
        }

    ledger_after = sha256_file(ledger_path) if ledger_path.is_file() else None
    assert ledger_before == ledger_after, "LEDGER.jsonl changed during zero-cost M1 portfolio verification!"

    va_start, va_end = da.segment("factor_valid")
    summary = {
        "provenance": LIBRARY_PROVENANCE,
        "eval_segment": "factor_valid",
        "period": [va_start, va_end],
        "trading_days": int(len(bt_lin.report)),
        "preset_factors": factor_eval_rows,
        "portfolio_order_linear_icir": {
            "order": order_lin.to_dict(),
            "factor_weights_train_icir": {k: round(v, 6) for k, v in (bt_lin.factor_weights or {}).items()},
            "nav_csv": str(nav_lin_path),
            "final_strategy_nav": round(float(bt_lin.report["strategy_nav"].iloc[-1]), 6),
            "final_bench_nav": round(float(bt_lin.report["bench_nav"].iloc[-1]), 6),
            "final_excess_nav": round(float(bt_lin.report["excess_nav"].iloc[-1]), 6),
            "metrics": {k: round(v, 6) for k, v in bt_lin.metrics.items()},
            "backtest_wall_s": round(bt_lin_s, 4),
        },
        "portfolio_order_lgbm": {
            "order": order_lgbm.to_dict(),
            "feature_gain_importance": {k: round(v, 6) for k, v in (bt_lgbm.factor_weights or {}).items()},
            "nav_csv": str(nav_lgbm_path),
            "final_strategy_nav": round(float(bt_lgbm.report["strategy_nav"].iloc[-1]), 6),
            "final_bench_nav": round(float(bt_lgbm.report["bench_nav"].iloc[-1]), 6),
            "final_excess_nav": round(float(bt_lgbm.report["excess_nav"].iloc[-1]), 6),
            "metrics": {k: round(v, 6) for k, v in bt_lgbm.metrics.items()},
            "backtest_wall_s": round(bt_lgbm_s, 4),
        },
        "b1_alpha158_lgbm_same_split_comparison": b1_comparison,
        "contract_guards": {
            "empty_order_no_trade_verified": True,
            "incompatible_max_weight_rejected": rejected_max_weight,
            "rejection_message": reject_msg,
        },
        "timings_and_cost": {
            "preset_4factor_eval_s": round(eval_elapsed_s, 4),
            "total_wall_s": round(time.perf_counter() - t0, 4),
            "peak_rss_mb": round(_rss_mb(), 2),
            "paid_llm_calls": 0,
            "spent_rmb": 0.0,
            "ledger_unchanged": ledger_before == ledger_after,
        },
    }
    (out_dir / "m1_portfolio_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def run_formal_gate_smoke(preset_lib_path: Path, gate_run_name: str, clean: bool = False) -> Dict[str, Any]:
    if not preset_lib_path.is_file():
        raise FileNotFoundError(f"Preset library missing at {preset_lib_path}; run --mode portfolio first.")

    run_dir = resolve_path("runs") / gate_run_name
    arch_dir = resolve_path("genomes/archive") / gate_run_name
    if clean:
        if run_dir.exists():
            shutil.rmtree(run_dir)
        if arch_dir.exists():
            shutil.rmtree(arch_dir)

    ledger_path = resolve_path("runs/LEDGER.jsonl")
    ledger_before = sha256_file(ledger_path) if ledger_path.is_file() else None

    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_BASE_URL")
    }
    clean_env["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    clean_env["MLFLOW_ALLOW_FILE_STORE"] = "true"

    cmd = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "03_run_rsi.py"),
        "--config",
        "configs/exp/t04_smoke.yaml",
        "--mock",
        "--generations",
        "2",
        "--seed-library",
        str(preset_lib_path),
        "--run-name",
        gate_run_name,
    ]
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, env=clean_env, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Formal gate smoke failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )

    ledger_after = sha256_file(ledger_path) if ledger_path.is_file() else None
    assert ledger_before == ledger_after, "LEDGER.jsonl changed during formal mock gate smoke!"

    metrics = json.loads((run_dir / "run_metrics.json").read_text(encoding="utf-8"))
    archive_records = [
        json.loads(ln)
        for ln in (arch_dir / "archive.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    checkpoint = json.loads((run_dir / "checkpoint.json").read_text(encoding="utf-8"))

    # Verify non-empty MetaScorer and gate execution
    assert metrics["manifest_enforced"] is True
    assert metrics["scorer_calls"] == 4 and metrics["scorer_nonempty_calls"] == 4
    assert min(metrics["scorer_expr_counts"]) >= 4
    assert metrics["gate_evaluations"] == 2
    assert metrics["paid_llm_calls"] == 0 and metrics["spent_rmb"] == 0.0

    # Extract ONLY design-permitted scalar gate records (no daily Meta series)
    scalar_gate_records = [
        {
            "version": r["version"],
            "parent": r["parent"],
            "generation": r["generation"],
            "slot_changed": r["slot_changed"],
            "status": r["status"],
            "accepted": r["accepted"],
            "t_stat": round(float(r["t_stat"]), 6) if r.get("t_stat") == r.get("t_stat") else None,
            "tau_k": round(float(r["tau_k"]), 6) if r.get("tau_k") == r.get("tau_k") else None,
            "delta_rank_ic_meta": round(float(r["delta_rank_ic_meta"]), 6)
            if r.get("delta_rank_ic_meta") == r.get("delta_rank_ic_meta")
            else None,
            "prediction_hit": r.get("prediction_hit"),
            "audit_flags": r.get("audit_flags", []),
            "note": r.get("note", ""),
        }
        for r in archive_records
        if r.get("status") != "seed"
    ]

    smoke_summary = {
        "provenance": "formal_gate_smoke_real_qlib_mock_llm (0 paid API calls; preset 4-factor library)",
        "command": " ".join(cmd),
        "run_dir": str(run_dir),
        "archive_dir": str(arch_dir),
        "checkpoint": checkpoint,
        "lineage_mermaid_exists": (run_dir / "lineage.mmd").is_file(),
        "scalar_gate_records": scalar_gate_records,
        "telemetry": metrics,
        "ledger_unchanged": ledger_before == ledger_after,
        "isolation_note": (
            "Meta-Valid daily RankIC series were consumed exclusively inside MetaScorer -> paired_gate; "
            "only scalar gate outputs (accepted, t_stat, tau_k, delta_rank_ic_meta) are logged. "
            "05_final_test.py was NOT executed and zero Final-Test data were read."
        ),
    }
    (run_dir / "m1_gate_smoke_summary.json").write_text(
        json.dumps(smoke_summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(smoke_summary, ensure_ascii=False, indent=2))
    return smoke_summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Run zero-cost M1 portfolio & formal gate smoke integration checks.")
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument("--mode", choices=["all", "portfolio", "gate-smoke"], default="all")
    ap.add_argument("--portfolio-dir", default="runs/t04_m1_portfolio_valid")
    ap.add_argument("--gate-run-name", default="t04_m1_gate_smoke")
    ap.add_argument("--clean", action="store_true", help="Remove target t04 output dirs before running")
    args = ap.parse_args()

    cfg = load_config(args.config)
    port_dir = resolve_path(args.portfolio_dir)

    if args.mode in ("all", "portfolio"):
        run_portfolio_verification(cfg, port_dir, clean=args.clean)
    if args.mode in ("all", "gate-smoke"):
        preset_lib = port_dir / "preset_library.json"
        if not preset_lib.is_file():
            run_portfolio_verification(cfg, port_dir, clean=args.clean)
        run_formal_gate_smoke(preset_lib, args.gate_run_name, clean=args.clean)


if __name__ == "__main__":
    main()
