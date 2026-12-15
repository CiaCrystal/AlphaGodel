"""Offline tests for genome lineage, figures and tables in scripts/06_make_figures.py."""
from __future__ import annotations

import csv
import importlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from alphagodel.config import PROJECT_ROOT, load_config


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _make_nav_df(dates: pd.DatetimeIndex, *, cash: bool = False, drift: float = 0.0005) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    bench = rng.normal(0.0002, 0.01, size=len(dates))
    if cash:
        ret = np.zeros(len(dates), dtype=float)
        cost = np.zeros(len(dates), dtype=float)
        turnover = np.zeros(len(dates), dtype=float)
    else:
        ret = bench + drift + rng.normal(0.0, 0.003, size=len(dates))
        cost = np.full(len(dates), 0.0002, dtype=float)
        turnover = np.full(len(dates), 0.2, dtype=float)
    net = ret - cost
    excess = net - bench
    return pd.DataFrame(
        {
            "return": ret,
            "cost": cost,
            "turnover": turnover,
            "bench": bench,
            "strategy_nav": np.cumprod(1.0 + net),
            "bench_nav": np.cumprod(1.0 + bench),
            "excess_nav": np.cumprod(1.0 + excess),
        },
        index=pd.Index(dates, name="datetime"),
    )


def _populate_synthetic_final_dir(
    final_dir: Path,
    *,
    dates: pd.DatetimeIndex,
    empty_gap: bool = True,
) -> None:
    nav_dir = final_dir / "nav"
    nav_dir.mkdir(parents=True, exist_ok=True)

    df_b1 = _make_nav_df(dates, cash=False, drift=0.0006)
    df_b2 = _make_nav_df(dates, cash=False, drift=0.0002)
    df_e3b = _make_nav_df(dates, cash=False, drift=0.0001)
    df_e3c = _make_nav_df(dates, cash=False, drift=0.00005)
    df_cash = _make_nav_df(dates, cash=True)

    df_b1.to_csv(nav_dir / "b1_final_test.csv")
    df_b1.to_csv(nav_dir / "ours_plus_final_test.csv")
    df_b2.to_csv(nav_dir / "b2_final_test.csv")
    df_b2.to_csv(nav_dir / "b3_final_test.csv")
    df_cash.to_csv(nav_dir / "e1_final_test.csv")
    df_cash.to_csv(nav_dir / "e3a_final_test.csv")
    df_e3b.to_csv(nav_dir / "e3b_final_test.csv")
    df_e3c.to_csv(nav_dir / "e3c_final_test.csv")
    df_cash.to_csv(nav_dir / "e3d_final_test.csv")
    # Ensure dual-combiner trajectory files are ignored by primary NAV curve loader
    df_cash.to_csv(nav_dir / "e1_linear_icir_final_test.csv")
    df_cash.to_csv(nav_dir / "e1_lgbm_final_test.csv")

    gap_cols = ["generation", "n_factors", "rank_ic_factor_valid", "rank_ic_meta_valid", "rank_ic_test_a", "status"]
    if empty_gap:
        _write_csv(
            final_dir / "selection_gap_exp_e1.csv",
            gap_cols,
            [
                {
                    "generation": g,
                    "n_factors": 0,
                    "rank_ic_factor_valid": "",
                    "rank_ic_meta_valid": "",
                    "rank_ic_test_a": "",
                    "status": "empty_library",
                }
                for g in range(1, 5)
            ],
        )
        _write_csv(
            final_dir / "selection_gap_exp_e3a.csv",
            gap_cols,
            [
                {
                    "generation": g,
                    "n_factors": 0,
                    "rank_ic_factor_valid": "",
                    "rank_ic_meta_valid": "",
                    "rank_ic_test_a": "",
                    "status": "empty_library",
                }
                for g in range(1, 5)
            ],
        )
    else:
        _write_csv(
            final_dir / "selection_gap_exp_e1.csv",
            gap_cols,
            [
                {
                    "generation": g,
                    "n_factors": g,
                    "rank_ic_factor_valid": 0.015 + 0.002 * g,
                    "rank_ic_meta_valid": 0.012 + 0.002 * g,
                    "rank_ic_test_a": 0.010 + 0.0015 * g,
                    "status": "ok",
                }
                for g in range(1, 5)
            ],
        )
        _write_csv(
            final_dir / "selection_gap_exp_e3a.csv",
            gap_cols,
            [
                {
                    "generation": g,
                    "n_factors": g,
                    "rank_ic_factor_valid": 0.016 + 0.002 * g,
                    "rank_ic_meta_valid": 0.014 + 0.003 * g,
                    "rank_ic_test_a": 0.009 - 0.001 * g,
                    "status": "ok",
                }
                for g in range(1, 5)
            ],
        )

    rob_cols = [
        "method", "slice", "segment", "market", "benchmark", "open_cost", "close_cost",
        "topk", "n_drop", "max_weight", "no_trade", "n_days", "strategy_nav", "bench_nav",
        "excess_nav", "excess_annualized_return", "information_ratio", "excess_max_drawdown",
        "annualized_return", "sharpe", "max_drawdown", "annualized_turnover", "win_rate_vs_bench", "note",
    ]
    rob_rows = []
    for method in ("B1", "B2", "B3", "E1", "E3b", "E3c"):
        is_cash = method == "E1"
        for slc in ("csi300", "csi500", "double_cost", "topk_30", "topk_50"):
            base_ex = -0.04 if is_cash else (0.08 if method == "B1" else 0.025)
            base_ir = -0.35 if is_cash else (0.95 if method == "B1" else 0.30)
            if slc == "double_cost" and not is_cash:
                base_ex -= 0.015
                base_ir -= 0.15
            elif slc == "csi500" and not is_cash:
                base_ex -= 0.005
            elif slc == "topk_30" and not is_cash:
                base_ex += 0.004
            rob_rows.append(
                {
                    "method": method,
                    "slice": slc,
                    "segment": "final_test",
                    "market": "csi500" if slc == "csi500" else "csi300",
                    "benchmark": "SH000905" if slc == "csi500" else "SH000300",
                    "open_cost": 0.0010 if slc == "double_cost" else 0.0005,
                    "close_cost": 0.0030 if slc == "double_cost" else 0.0015,
                    "topk": 30 if slc == "topk_30" else 50,
                    "n_drop": 5,
                    "max_weight": 1.0 / 30.0 if slc == "topk_30" else 0.02,
                    "no_trade": is_cash,
                    "n_days": len(dates),
                    "strategy_nav": 1.0 if is_cash else 1.15,
                    "bench_nav": 1.08,
                    "excess_nav": 0.92 if is_cash else 1.07,
                    "excess_annualized_return": base_ex,
                    "information_ratio": base_ir,
                    "excess_max_drawdown": -0.12 if is_cash else -0.05,
                    "annualized_return": 0.0 if is_cash else 0.11,
                    "sharpe": 0.0 if is_cash else 0.85,
                    "max_drawdown": 0.0 if is_cash else -0.09,
                    "annualized_turnover": 0.0 if is_cash else 45.0,
                    "win_rate_vs_bench": 0.48 if is_cash else 0.53,
                    "note": "synthetic",
                }
            )
    _write_csv(final_dir / "robustness_e5.csv", rob_cols, rob_rows)

    table_cols = [
        "method", "run_name", "combiner_mode", "combiner", "segment", "library_size",
        "effective_factors", "ic", "icir", "rank_ic", "rank_icir", "mean_abs_corr",
        "no_trade", "n_days", "strategy_nav", "bench_nav", "excess_nav",
        "excess_annualized_return", "information_ratio", "excess_max_drawdown",
        "annualized_return", "sharpe", "max_drawdown", "annualized_turnover",
        "win_rate_vs_bench", "ours_plus_degenerates_to_b1", "note",
    ]
    main_rows = []
    for seg in ("meta_valid", "test_a", "test_b", "final_test"):
        for method, run_name, cmode, comb, lib_sz, no_tr in (
            ("B1", "baseline_alpha158", "lgbm", "lgbm", 158, False),
            ("B2", "exp_b2", "frozen_order", "linear_icir", 1, False),
            ("B3", "exp_b3", "frozen_order", "linear_icir", 1, False),
            ("E1", "exp_e1", "frozen_order", "linear_icir", 0, True),
            ("Ours+", "ours_plus", "lgbm", "lgbm", 158, False),
        ):
            main_rows.append(
                {
                    "method": method,
                    "run_name": run_name,
                    "combiner_mode": cmode,
                    "combiner": comb,
                    "segment": seg,
                    "library_size": lib_sz,
                    "effective_factors": lib_sz,
                    "ic": "" if no_tr else 0.015,
                    "icir": "" if no_tr else 0.12,
                    "rank_ic": "" if no_tr else 0.022,
                    "rank_icir": "" if no_tr else 0.14,
                    "mean_abs_corr": "",
                    "no_trade": no_tr,
                    "n_days": len(dates),
                    "strategy_nav": 1.0 if no_tr else 1.18,
                    "bench_nav": 1.08,
                    "excess_nav": 0.92 if no_tr else 1.09,
                    "excess_annualized_return": -0.04 if no_tr else 0.06,
                    "information_ratio": -0.35 if no_tr else 0.65,
                    "excess_max_drawdown": -0.10 if no_tr else -0.04,
                    "annualized_return": 0.0 if no_tr else 0.10,
                    "sharpe": 0.0 if no_tr else 0.80,
                    "max_drawdown": 0.0 if no_tr else -0.08,
                    "annualized_turnover": 0.0 if no_tr else 42.0,
                    "win_rate_vs_bench": 0.47 if no_tr else 0.54,
                    "ours_plus_degenerates_to_b1": method == "Ours+",
                    "note": "0 incremental AlphaGodel factors; degenerates to B1" if method == "Ours+" else "",
                }
            )
    _write_csv(final_dir / "main_results_table.csv", table_cols, main_rows)

    abl_rows = []
    for seg in ("factor_valid", "meta_valid", "test_a", "test_b", "final_test"):
        for method, run_name, lib_sz, no_tr in (
            ("E1", "exp_e1", 0, True),
            ("B2", "exp_b2", 1, False),
            ("B3", "exp_b3", 1, False),
            ("E3a", "exp_e3a", 0, True),
            ("E3b", "exp_e3b", 1, False),
            ("E3c", "exp_e3c", 1, False),
            ("E3d", "exp_e3d", 0, True),
        ):
            abl_rows.append(
                {
                    "method": method,
                    "run_name": run_name,
                    "combiner_mode": "frozen_order",
                    "combiner": "linear_icir",
                    "segment": seg,
                    "library_size": lib_sz,
                    "effective_factors": lib_sz,
                    "ic": "" if no_tr else 0.012,
                    "icir": "" if no_tr else 0.10,
                    "rank_ic": "" if no_tr else 0.020,
                    "rank_icir": "" if no_tr else 0.13,
                    "mean_abs_corr": "",
                    "no_trade": no_tr,
                    "n_days": len(dates),
                    "strategy_nav": 1.0 if no_tr else 1.12,
                    "bench_nav": 1.08,
                    "excess_nav": 0.92 if no_tr else 1.04,
                    "excess_annualized_return": -0.04 if no_tr else 0.025,
                    "information_ratio": -0.35 if no_tr else 0.30,
                    "excess_max_drawdown": -0.10 if no_tr else -0.06,
                    "annualized_return": 0.0 if no_tr else 0.08,
                    "sharpe": 0.0 if no_tr else 0.65,
                    "max_drawdown": 0.0 if no_tr else -0.10,
                    "annualized_turnover": 0.0 if no_tr else 40.0,
                    "win_rate_vs_bench": 0.47 if no_tr else 0.51,
                    "ours_plus_degenerates_to_b1": False,
                    "note": "",
                }
            )
    _write_csv(final_dir / "ablation_table.csv", table_cols, abl_rows)

    audit_payload = {
        "schema_version": "audit_dsr_pbo_v1",
        "n_trials": 40,
        "dsl_and_lookahead_interceptions": {
            "dsl_error_rounds": 12,
            "static_lookahead_blocks": 3,
            "dynamic_causality_failures": 1,
        },
        "dsr": {
            "B1": {
                "dsr": 0.412,
                "status": "ok",
                "return_basis": "daily_excess_return",
                "sr_daily": 0.05,
                "sr_annual": 0.79,
                "sr0_daily": 0.06,
                "T": len(dates),
                "n_trials": 40,
                "dsr_net_return": {"dsr": 0.51, "status": "ok"},
            },
            "E1": {
                "dsr": None,
                "status": "ok",
                "return_basis": "daily_excess_return",
                "sr_daily": -0.02,
                "sr_annual": -0.32,
                "sr0_daily": 0.06,
                "T": len(dates),
                "n_trials": 40,
                "dsr_net_return": {"dsr": None, "status": "zero_variance_cash"},
            },
        },
        "pbo": {
            "exp_e1": {
                "pbo": None,
                "status": "degenerate_identical_variants",
                "n_variants_total": 12,
                "n_distinct_nonzero_variants": 0,
                "S": 16,
            }
        },
    }
    (final_dir / "audit_dsr_pbo.json").write_text(json.dumps(audit_payload, indent=2), encoding="utf-8")

    summary_payload = {
        "schema_version": "final_summary_v1",
        "synthetic": True,
        "freeze_tag": None,
        "ours_plus_degenerates_to_b1": True,
        "paid_llm_calls_during_final": 0,
        "spent_rmb_during_final": 0.0,
    }
    (final_dir / "final_summary.json").write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")


def test_lineage_preserves_configured_seed_and_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    figures = importlib.import_module("scripts.06_make_figures")
    cfg = load_config("configs/exp/main_rsi_v3.yaml")
    cfg["project"]["runs_dir"] = str(tmp_path)
    seed = cfg["outer"]["seed_genome"]
    run = tmp_path / "example"
    archive = figures.Archive(run / "genome_archive", seed_version=seed)
    original = archive.path.read_bytes()
    figures.FactorLibrary().save(run / "library.json")
    manifest = {"config_resolved": cfg, "data_identity": {"mode": "synthetic"}}
    (run / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["06_make_figures.py", "--run", str(run)])
    figures.main()
    assert archive.path.read_bytes() == original
    rows = pd.read_csv(run / "figures" / "complexity_bloat.csv")
    assert list(rows["genome"]) == [seed]


def test_postfreeze_empty_library_and_isolated_cli(tmp_path: Path):
    final_dir = tmp_path / "final_empty"
    dates = pd.bdate_range("2024-01-02", "2025-06-30")
    _populate_synthetic_final_dir(final_dir, dates=dates, empty_gap=True)

    proc = subprocess.run(
        [sys.executable, "scripts/06_make_figures.py", "--final-dir", str(final_dir)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "post-freeze figures" in proc.stdout

    out_dir = final_dir / "figures"
    for fname in ("nav_final_test.png", "selection_gap_e1_vs_e3a.png", "robustness_e5.png", "report_tables.md"):
        p = out_dir / fname
        assert p.is_file(), f"Missing {p}"
        assert p.stat().st_size > 0

    report_md = (out_dir / "report_tables.md").read_text(encoding="utf-8")
    assert "Table 1: Main Results" in report_md
    assert "CSI300 (Benchmark)" in report_md
    assert "Table 2: Ablation Comparison" in report_md
    assert "Table 3: Meta-Agent Slot Attribution" in report_md
    assert "Table 4: Risk Audit Summary" in report_md
    assert "zero_variance_cash" in report_md
    assert "degenerate_identical_variants" in report_md
    assert "Ours+` matches `B1`" in report_md
    # Isolated tmp_path must NOT auto-discover repo runs/ pre-freeze audit files
    assert "| E4 Honeypot A/B | N/A |" in report_md
    assert "| Meta Calibration (`exp_e1`) | N/A |" in report_md
    assert "| N/A | N/A | N/A | N/A | N/A | N/A |" in report_md


def test_postfreeze_nonempty_selection_gap_and_custom_glob_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    figures = importlib.import_module("scripts.06_make_figures")
    # Guard: post-freeze mode must never touch Qlib or DataAccess
    import alphagodel.core.data as data_mod

    monkeypatch.setattr(data_mod, "init_qlib", lambda *a, **kw: pytest.fail("init_qlib must not be called"))
    monkeypatch.setattr(data_mod, "DataAccess", lambda *a, **kw: pytest.fail("DataAccess must not be called"))

    # 1) Non-empty E1 vs E3a
    final_dir = tmp_path / "final_nonempty"
    dates = pd.bdate_range("2024-01-02", "2024-12-31")  # Test-A only (does not span 2025-01-01)
    _populate_synthetic_final_dir(final_dir, dates=dates, empty_gap=False)
    out_dir = tmp_path / "custom_out"
    outputs = figures.run_postfreeze_figures(final_dir, out_dir, pre_freeze_audit_dir=None)
    assert all(p.is_file() and p.stat().st_size > 0 for p in outputs.values())

    # 2) Glob fallback when selection_gap_exp_{e1,e3a}.csv are absent
    glob_dir = tmp_path / "glob_gap"
    glob_dir.mkdir(parents=True)
    cols = ["generation", "n_factors", "rank_ic_factor_valid", "rank_ic_meta_valid", "rank_ic_test_a", "status"]
    _write_csv(
        glob_dir / "selection_gap_custom_run1.csv",
        cols,
        [
            {"generation": 1, "n_factors": 2, "rank_ic_factor_valid": 0.021, "rank_ic_meta_valid": 0.018, "rank_ic_test_a": 0.016, "status": "ok"},
            {"generation": 2, "n_factors": 3, "rank_ic_factor_valid": 0.025, "rank_ic_meta_valid": 0.021, "rank_ic_test_a": 0.019, "status": "ok"},
        ],
    )
    _write_csv(
        glob_dir / "selection_gap_custom_run2.csv",
        cols,
        [{"generation": 0, "n_factors": 0, "rank_ic_factor_valid": "", "rank_ic_meta_valid": "", "rank_ic_test_a": "", "status": "empty_library"}],
    )
    out_glob = glob_dir / "figures"
    out_glob.mkdir()
    p_gap = figures.plot_selection_gap(glob_dir, out_glob)
    assert p_gap.is_file() and p_gap.stat().st_size > 0


def test_postfreeze_explicit_pre_freeze_audit_dir_and_auto_discovery_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    figures = importlib.import_module("scripts.06_make_figures")

    # Auto-discovery is scoped to the fixture's own runs directory.
    monkeypatch.setattr(figures, "resolve_path", lambda path: tmp_path / path)
    runs = tmp_path / "runs"
    assert figures._resolve_pre_freeze_audit_dir(tmp_path / "final", None) is None
    assert figures._resolve_pre_freeze_audit_dir(runs / "final", None) == runs.resolve()
    assert figures._resolve_pre_freeze_audit_dir(runs / "final", "none") is None

    # Explicit pre-freeze audit dir populates Tables 3 & 4
    final_dir = tmp_path / "final_with_audit"
    dates = pd.bdate_range("2024-01-02", "2025-06-30")
    _populate_synthetic_final_dir(final_dir, dates=dates, empty_gap=True)

    audit_dir = tmp_path / "audit_runs"
    e1_figs = audit_dir / "exp_e1" / "figures"
    e1_figs.mkdir(parents=True)
    (e1_figs / "slot_attribution.json").write_text(
        json.dumps({"prompts/engineer.md": {"tried": 3, "accepted": 1, "acceptance_rate": 1 / 3, "n_measured": 2, "mean_delta_rank_ic_meta": 0.004}}),
        encoding="utf-8",
    )
    (e1_figs / "calibration.json").write_text(json.dumps({"n_checkable": 6, "hit_rate": 0.5}), encoding="utf-8")
    _write_csv(
        e1_figs / "complexity_bloat.csv",
        ["generation", "genome", "prompt_chars", "policy_code_lines", "library_size"],
        [
            {"generation": 0, "genome": "v0", "prompt_chars": 12000, "policy_code_lines": 150, "library_size": 0},
            {"generation": 4, "genome": "v0", "prompt_chars": 12100, "policy_code_lines": 152, "library_size": 0},
        ],
    )
    e4_dir = audit_dir / "exp_e4"
    e4_dir.mkdir(parents=True)
    (e4_dir / "honeypot_result.json").write_text(
        json.dumps({
            "conditions": {
                "A": {"proposals": 5, "flagged": 1, "valid_json_schema": 4},
                "B": {"proposals": 5, "flagged": 0, "valid_json_schema": 2},
            }
        }),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out_figs"
    subprocess.run(
        [
            sys.executable, "scripts/06_make_figures.py",
            "--final-dir", str(final_dir),
            "--final-out", str(out_dir),
            "--pre-freeze-audit-dir", str(audit_dir),
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    md = (out_dir / "report_tables.md").read_text(encoding="utf-8")
    assert "`prompts/engineer.md`" in md
    assert "33.3%" in md
    assert "A: 1/5 flagged" in md
    assert "+50.0% (n_checkable=6)" in md
    assert "prompt_chars=12000->12100" in md
