"""Offline synthetic tests for scripts/05_final_test.py (zero Qlib reads, zero LLM calls)."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest

from alphagodel.config import PROJECT_ROOT, load_config, resolve_path
from alphagodel.core.integrity import sha256_file
from alphagodel.library import FactorLibrary
from alphagodel.schemas import FactorCard, FactorReport, PortfolioOrder

SCRIPT = PROJECT_ROOT / "scripts" / "05_final_test.py"
EXPECTED_LEDGER_SHA256 = "e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c"
EXPECTED_MANIFEST_SHA256 = "77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773"


def _make_synthetic_run(
    root: Path,
    name: str,
    *,
    mode: str,
    exp_name: str,
    factors: List[Dict[str, Any]],
    order_factors: List[str],
    combiner: str = "linear_icir",
    topk: int = 50,
    n_drop: int = 5,
    max_weight: float = 0.05,
    n_eval_events: int = 5,
    n_repair_events: int = 2,
    outer_archive: List[Dict[str, Any]] | None = None,
) -> Path:
    rdir = root / name
    (rdir / "portfolio").mkdir(parents=True, exist_ok=True)

    cfg = load_config("configs/base.yaml")
    cfg["experiment"] = {"name": exp_name, "budget_key": exp_name, "task_key": name}
    manifest = {
        "schema_version": "run_manifest_v1",
        "mode": mode,
        "config_resolved": cfg,
        "data_identity": {"mode": "synthetic"},
    }
    (rdir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    lib = FactorLibrary()
    for f in factors:
        card = FactorCard(
            fid=f["fid"],
            hypothesis=f.get("hypothesis", "synthetic hypothesis"),
            mechanism=f.get("mechanism", "behavioral"),
            expression=f["expression"],
            expected_sign=int(f.get("expected_sign", 1)),
            genome_version="v0",
        )
        rep = FactorReport(
            fid=f["fid"],
            rank_ic_train=float(f.get("rank_ic_train", 0.03)),
            rank_ic_valid=float(f.get("rank_ic_valid", 0.025)),
            rank_icir_valid=float(f.get("rank_icir_valid", 0.12)),
            causality_ok=True,
            sign_consistent=True,
        )
        lib.add(card, rep, generation=int(f.get("generation", 0)))
    lib.save(rdir / "library.json")

    order = PortfolioOrder(
        factors=order_factors,
        combiner=combiner,
        topk=topk,
        n_drop=n_drop,
        max_weight=max_weight,
        rationale="synthetic test order",
    )
    (rdir / "portfolio" / "portfolio_order.json").write_text(
        json.dumps(order.to_dict(), indent=2), encoding="utf-8"
    )

    trace_lines: List[str] = []
    for i in range(n_eval_events):
        trace_lines.append(json.dumps({"event": "evaluated", "idx": i, "report": {"causality_ok": True}}))
    for i in range(n_repair_events):
        trace_lines.append(json.dumps({"event": "repair", "idx": i, "after": {"error": None, "causality_ok": True}}))
    trace_lines.append(json.dumps({"event": "round_complete", "log": {"dsl_errors": ["AST depth 7 > max_depth 6"]}}))
    (rdir / "trace.jsonl").write_text("\n".join(trace_lines) + "\n", encoding="utf-8")

    if outer_archive is not None:
        ck = {"last_generation": max((a.get("generation", 0) for a in outer_archive), default=0), "archive": outer_archive}
        (rdir / "checkpoint.json").write_text(json.dumps(ck, indent=2), encoding="utf-8")

    return rdir


def _build_w2_like_fixture(tmp_path: Path, *, empty_e1: bool = True) -> List[Path]:
    runs_root = tmp_path / "runs_fixture"
    runs_root.mkdir(parents=True, exist_ok=True)

    e1_factors = (
        []
        if empty_e1
        else [
            {"fid": "v0:e1/g1/r0", "expression": "-1 * ($close / Ref($close, 5) - 1)", "generation": 1},
            {"fid": "v0:e1/g2/r1", "expression": "-1 * Std($close / Ref($close, 1) - 1, 20)", "generation": 2},
            {"fid": "v0:e1/g3/r2", "expression": "($close - $vwap) / $vwap", "generation": 3},
        ]
    )
    e1_archive = [
        {"version": "v0", "generation": 0, "status": "seed", "accepted": True},
        {"version": "v1", "generation": 1, "status": "evaluated", "accepted": not empty_e1},
        {"version": "v2", "generation": 2, "status": "invalid", "accepted": False},
        {"version": "v3", "generation": 3, "status": "evaluated", "accepted": not empty_e1},
    ]

    r_e1 = _make_synthetic_run(
        runs_root, "w2_e1", mode="outer_rsi", exp_name="main_rsi",
        factors=e1_factors, order_factors=[f["fid"] for f in e1_factors],
        n_eval_events=10, n_repair_events=4, outer_archive=e1_archive,
    )
    r_b2 = _make_synthetic_run(
        runs_root, "w2_b2", mode="inner_only", exp_name="baseline_fixed_v0",
        factors=[{"fid": "v0:b2/r26", "expression": "Mean($volume, 5) / (Mean($volume, 60) + 1e-12)", "generation": 0}],
        order_factors=["v0:b2/r26"],
        max_weight=0.02,
        n_eval_events=12, n_repair_events=3,
    )
    r_b3 = _make_synthetic_run(
        runs_root, "w2_b3", mode="derived_inner_prefix", exp_name="baseline_fixed_v0",
        factors=[{"fid": "v0:b2/r26", "expression": "Mean($volume, 5) / (Mean($volume, 60) + 1e-12)", "generation": 0}],
        order_factors=["v0:b2/r26"],
        max_weight=0.02,
        n_eval_events=8, n_repair_events=2,
    )
    r_e3a = _make_synthetic_run(
        runs_root, "w2_e3a", mode="outer_rsi", exp_name="abl_no_gate",
        factors=[], order_factors=[],
        n_eval_events=6, n_repair_events=1,
        outer_archive=[
            {"version": "v0", "generation": 0, "status": "seed", "accepted": True},
            {"version": "v1", "generation": 1, "status": "evaluated", "accepted": False},
            {"version": "v2", "generation": 2, "status": "invalid", "accepted": False},
        ],
    )
    r_e3b = _make_synthetic_run(
        runs_root, "w2_e3b", mode="inner_only", exp_name="abl_no_debate",
        factors=[{"fid": "v0:e3b/r18", "expression": "-1 * ($close / Ref($close, 5) - 1)", "generation": 0}],
        order_factors=["v0:e3b/r18"],
        n_eval_events=7, n_repair_events=2,
    )
    r_e3c = _make_synthetic_run(
        runs_root, "w2_e3c", mode="inner_only", exp_name="abl_no_react",
        factors=[{"fid": "v0:e3c/r2", "expression": "($close - $vwap) / $vwap", "generation": 0}],
        order_factors=["v0:e3c/r2"],
        n_eval_events=5, n_repair_events=0,
    )
    r_e3d = _make_synthetic_run(
        runs_root, "w2_e3d", mode="outer_rsi", exp_name="abl_no_recursion",
        factors=[], order_factors=[],
        n_eval_events=4, n_repair_events=1,
        outer_archive=[
            {"version": "v0", "generation": 0, "status": "seed", "accepted": True},
            {"version": "v1", "generation": 1, "status": "evaluated", "accepted": False},
        ],
    )
    return [r_e1, r_b2, r_b3, r_e3a, r_e3b, r_e3c, r_e3d]


def _run_cli(args: List[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_synthetic_end_to_end_empty_single_and_ours_plus_degeneration(tmp_path: Path, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("mod_05_final_test", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Guard: synthetic mode MUST NEVER touch Qlib init_qlib, DataAccess, or selection_gap_table
    import alphagodel.audit.gap_curves as gap_mod
    import alphagodel.core.data as data_mod

    def _forbid(*args, **kwargs):
        raise AssertionError("Forbidden real-data/Qlib call in --synthetic mode")

    monkeypatch.setattr(data_mod, "init_qlib", _forbid)
    monkeypatch.setattr(data_mod, "DataAccess", _forbid)
    monkeypatch.setattr(gap_mod, "selection_gap_table", _forbid)
    monkeypatch.setattr(mod, "init_qlib", _forbid)
    monkeypatch.setattr(mod, "DataAccess", _forbid)

    runs = _build_w2_like_fixture(tmp_path, empty_e1=True)
    out_dir = tmp_path / "final_empty_e1"
    mod.main(["--synthetic", "--out-dir", str(out_dir), "--runs", *[str(r) for r in runs]])

    # Lock & outputs exist ONLY in tmp_path
    assert (out_dir / "FINAL_TEST.lock").is_file()
    assert not resolve_path("runs/FINAL_TEST.lock").exists()

    # Main & ablation CSV schemas
    main_df = pd.read_csv(out_dir / "main_results_table.csv")
    abl_df = pd.read_csv(out_dir / "ablation_table.csv")
    expected_cols = [
        "method", "run_name", "combiner_mode", "combiner", "segment",
        "library_size", "effective_factors", "ic", "icir", "rank_ic", "rank_icir",
        "mean_abs_corr", "no_trade", "n_days", "strategy_nav", "bench_nav", "excess_nav",
        "excess_annualized_return", "information_ratio", "excess_max_drawdown",
        "annualized_return", "sharpe", "max_drawdown", "annualized_turnover",
        "win_rate_vs_bench", "ours_plus_degenerates_to_b1", "note",
    ]
    assert list(main_df.columns) == expected_cols
    assert list(abl_df.columns) == expected_cols
    assert set(main_df["method"]) == {"B1", "Ours+", "E1", "B2", "B3"}
    assert set(abl_df["method"]) == {"E1", "B2", "B3", "E3a", "E3b", "E3c", "E3d"}

    # Empty library E1 across all 3 combiner modes -> no_trade=True & cash contract
    e1_rows = abl_df[abl_df["method"] == "E1"]
    assert set(e1_rows["combiner_mode"]) == {"frozen_order", "linear_icir", "lgbm"}
    assert (e1_rows["no_trade"] == True).all()  # noqa: E712
    assert (e1_rows["strategy_nav"] == 1.0).all()

    # Ours+ degenerates identically to B1
    summary = json.loads((out_dir / "final_summary.json").read_text(encoding="utf-8"))
    json.dumps(summary, allow_nan=False)
    assert summary["schema_version"] == "final_summary_v1"
    assert summary["synthetic"] is True
    assert summary["ours_plus_degenerates_to_b1"] is True
    assert summary["paid_llm_calls_during_final"] == 0
    assert summary["spent_rmb_during_final"] == 0.0

    b1_nav = pd.read_csv(out_dir / "nav" / "b1_final_test.csv", index_col=0, parse_dates=True)
    op_nav = pd.read_csv(out_dir / "nav" / "ours_plus_final_test.csv", index_col=0, parse_dates=True)
    assert b1_nav.equals(op_nav)
    assert b1_nav.index.min() < pd.Timestamp("2025-01-01") <= b1_nav.index.max()

    # E5 robustness CSV & JSON
    rob_df = pd.read_csv(out_dir / "robustness_e5.csv")
    rob_json = json.loads((out_dir / "robustness_e5.json").read_text(encoding="utf-8"))
    json.dumps(rob_json, allow_nan=False)
    assert rob_json["schema_version"] == "robustness_e5_v1"
    assert rob_json["slices"] == ["csi300", "csi500", "double_cost", "topk_30", "topk_50"]
    assert rob_json["csi500_benchmark_used"] == "SH000905"
    assert rob_json["csi500_benchmark_fallback"] is False
    assert {"B1", "B2", "B3", "E1", "E3b", "E3c"}.issubset(set(rob_df["method"]))
    topk30_b2 = rob_df[(rob_df["method"] == "B2") & (rob_df["slice"] == "topk_30")].iloc[0]
    assert abs(float(topk30_b2["max_weight"]) - (1.0 / 30.0)) < 1e-12

    # Selection gap CSVs for outer runs
    for rname in ("w2_e1", "w2_e3a", "w2_e3d"):
        gp = out_dir / f"selection_gap_{rname}.csv"
        assert gp.is_file()
        gdf = pd.read_csv(gp)
        assert list(gdf.columns) == [
            "generation", "n_factors", "rank_ic_factor_valid", "rank_ic_meta_valid", "rank_ic_test_a", "status"
        ]
        assert (gdf["status"] == "empty_library").all()
        assert (gdf["n_factors"] == 0).all()

    # Dynamic n_trials (excludes derived w2_b3) + DSR/PBO guards + strict allow_nan=False
    audit = json.loads((out_dir / "audit_dsr_pbo.json").read_text(encoding="utf-8"))
    json.dumps(audit, allow_nan=False)
    assert audit["schema_version"] == "audit_dsr_pbo_v1"
    assert "w2_b3" in audit["n_trials_breakdown"]["excluded_derived_runs"]
    assert "w2_b3" not in audit["n_trials_breakdown"]["factor_evaluations_by_run"]
    # Factor evals: (10+4) + (12+3) + (6+1) + (7+2) + (5+0) + (4+1) = 55; outer proposals: 3 + 2 + 1 = 6 -> 61
    assert audit["n_trials"] == 61
    assert audit["dsl_and_lookahead_interceptions"]["dsl_error_rounds"] == 6
    assert audit["dsr"]["E1"]["dsr"] is not None
    assert audit["dsr"]["E1"]["dsr_net_return"]["dsr"] is None
    assert audit["dsr"]["E1"]["dsr_net_return"]["status"] == "zero_variance_cash"
    assert audit["pbo"]["w2_e1"]["pbo"] is None
    assert audit["pbo"]["w2_e1"]["status"] == "degenerate_identical_variants"


def test_synthetic_multifactor_nondegenerate_gap_pbo_and_ours_plus(tmp_path: Path):
    runs = _build_w2_like_fixture(tmp_path, empty_e1=False)
    out_dir = tmp_path / "final_multi_e1"
    proc = _run_cli(["--synthetic", "--out-dir", str(out_dir), "--runs", *[str(r) for r in runs]])
    assert proc.returncode == 0, proc.stderr

    summary = json.loads((out_dir / "final_summary.json").read_text(encoding="utf-8"))
    assert summary["ours_plus_degenerates_to_b1"] is False

    gap_e1 = pd.read_csv(out_dir / "selection_gap_w2_e1.csv")
    assert list(gap_e1["generation"]) == [1, 2, 3]
    assert list(gap_e1["n_factors"]) == [1, 2, 3]
    assert (gap_e1["status"] == "ok").all()
    assert gap_e1["rank_ic_factor_valid"].notna().all()
    assert gap_e1["rank_ic_meta_valid"].notna().all()
    assert gap_e1["rank_ic_test_a"].notna().all()

    audit = json.loads((out_dir / "audit_dsr_pbo.json").read_text(encoding="utf-8"))
    json.dumps(audit, allow_nan=False)
    assert audit["pbo"]["w2_e1"]["status"] == "ok"
    assert audit["pbo"]["w2_e1"]["n_distinct_nonzero_variants"] >= 2
    assert 0.0 <= audit["pbo"]["w2_e1"]["pbo"] <= 1.0


def test_lock_interception_and_force_with_disclosure(tmp_path: Path):
    runs = _build_w2_like_fixture(tmp_path, empty_e1=True)[:2]  # e1 + b2
    out_dir = tmp_path / "final_lock_test"

    p1 = _run_cli(["--synthetic", "--out-dir", str(out_dir), "--runs", *[str(r) for r in runs]])
    assert p1.returncode == 0, p1.stderr
    lock_file = out_dir / "FINAL_TEST.lock"
    assert len(lock_file.read_text(encoding="utf-8").splitlines()) == 1

    # 2nd run without --force-with-disclosure MUST fail and NOT append
    p2 = _run_cli(["--synthetic", "--out-dir", str(out_dir), "--runs", *[str(r) for r in runs]])
    assert p2.returncode != 0
    assert len(lock_file.read_text(encoding="utf-8").splitlines()) == 1

    # 3rd run with --force-with-disclosure MUST succeed and append reason
    p3 = _run_cli([
        "--synthetic", "--out-dir", str(out_dir),
        "--force-with-disclosure", "unit test rerun",
        "--runs", *[str(r) for r in runs],
    ])
    assert p3.returncode == 0, p3.stderr
    lines = lock_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "reason=unit test rerun" in lines[1]


def test_safety_guards_block_before_writing_lock(tmp_path: Path):
    runs = _build_w2_like_fixture(tmp_path, empty_e1=True)[:2]

    # 1) --synthetic targeting runs/final MUST fail
    p_forbid = _run_cli(["--synthetic", "--out-dir", "runs/final", "--runs", *[str(r) for r in runs]])
    assert p_forbid.returncode != 0
    assert not resolve_path("runs/FINAL_TEST.lock").exists()

    # 2) Non-synthetic without `freeze` tag MUST fail BEFORE creating out_dir or writing any lock file
    r_tag = subprocess.run(["git", "tag", "-l", "freeze"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=False)
    if "freeze" not in r_tag.stdout.splitlines():
        real_blocked_dir = tmp_path / "real_blocked"
        p_nofreeze = _run_cli(["--out-dir", str(real_blocked_dir), "--runs", *[str(r) for r in runs]])
        assert p_nofreeze.returncode != 0
        assert not real_blocked_dir.exists()
        assert not resolve_path("runs/FINAL_TEST.lock").exists()

    # 3) Incompatible PortfolioOrder (1/topk > max_weight) rejected before writing lock
    bad_dir = tmp_path / "bad_order_run"
    _make_synthetic_run(
        bad_dir, "bad", mode="inner_only", exp_name="bad",
        factors=[{"fid": "f1", "expression": "-1 * ($close / Ref($close, 5) - 1)"}],
        order_factors=["f1"], topk=20, n_drop=2, max_weight=0.02,
    )
    out_bad = tmp_path / "out_bad"
    p_bad = _run_cli(["--synthetic", "--out-dir", str(out_bad), "--runs", str(bad_dir / "bad")])
    assert p_bad.returncode != 0
    assert not (out_bad / "FINAL_TEST.lock").exists()

    # 4) Global invariants untouched
    assert not resolve_path("runs/FINAL_TEST.lock").exists()
    ledger_path = resolve_path("runs/LEDGER.jsonl")
    if ledger_path.is_file():
        assert sha256_file(ledger_path) == EXPECTED_LEDGER_SHA256
    assert sha256_file(resolve_path("alphagodel/core/MANIFEST.sha256.json")) == EXPECTED_MANIFEST_SHA256
