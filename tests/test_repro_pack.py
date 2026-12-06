"""Offline unit tests for scripts/verify_reproducibility_pack.py (Owner: P3).

Uses isolated tmp_path synthetic ledgers, mock caches, manifest copies, and synthetic lockbox fixtures.
Zero paid API calls, zero Qlib data reads, zero modifications to repo artifacts.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from alphagodel.config import PROJECT_ROOT, resolve_path
from scripts import verify_reproducibility_pack as vrp


def _make_synthetic_macro_dir(base: Path) -> Path:
    """Copy real macro CSVs + macro_manifest.json or build valid synthetic macro fixtures."""
    macro_dir = base / "macro"
    macro_dir.mkdir(parents=True, exist_ok=True)
    real_macro = resolve_path("data/macro")
    if (real_macro / "macro_manifest.json").is_file():
        for fp in real_macro.iterdir():
            if fp.is_file() and (fp.suffix == ".csv" or fp.name == "macro_manifest.json"):
                shutil.copy2(fp, macro_dir / fp.name)
        return macro_dir
    raise RuntimeError("data/macro/macro_manifest.json expected in repo for macro test setup")


def _write_synthetic_ledger_and_cache(tmp_path: Path) -> tuple[Path, Path, Decimal]:
    """Create a synthetic LEDGER.jsonl + matching W2 mock caches in tmp_path."""
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = runs_dir / "LEDGER.jsonl"

    records = [
        # (task_key, budget_key, experiment, prompt_tokens, cached_tokens, completion_tokens)
        ("w2_e4", "audit", "honeypot_audit", 1000, 200, 150),
        ("w2_e4", "audit", "honeypot_audit", 1200, 600, 250),
        ("w2_b2_portfolio", "final", "b2_portfolio", 500, 0, 80),
    ]
    total_dec = Decimal("0")
    ledger_lines = []
    cache_by_task: dict[str, list[dict]] = {}

    for idx, (tkey, bkey, exp, pt, ct, ot) in enumerate(records):
        miss = pt - ct
        cost = (
            Decimal(ct) * Decimal("0.04")
            + Decimal(miss) * Decimal("2.00")
            + Decimal(ot) * Decimal("8.00")
        ) / Decimal("1000000")
        total_dec += cost
        ledger_lines.append(
            json.dumps(
                {
                    "ts": 1795850000.0 + idx,
                    "budget_key": bkey,
                    "experiment": exp,
                    "role": "meta",
                    "model": "mock-repro",
                    "prompt_tokens": pt,
                    "cached_tokens": ct,
                    "completion_tokens": ot,
                    "cost_rmb": float(cost),
                    "billing_status": "settled",
                    "task_key": tkey,
                    "meta": {"tag": f"{tkey}/{idx}", "task_key": tkey},
                }
            )
        )
        cache_by_task.setdefault(tkey, []).append(
            {
                "key": f"mockkey_{idx}",
                "key_version": "v2",
                "role": "meta",
                "tag": f"{tkey}/{idx}",
                "model": "mock-repro",
                "content": '{"ok": true}',
                "usage": {"prompt_tokens": pt, "cached_tokens": ct, "completion_tokens": ot},
            }
        )

    ledger_path.write_text("\n".join(ledger_lines) + "\n", encoding="utf-8")

    for tkey, items in cache_by_task.items():
        cpath = runs_dir / vrp.W2_TASK_TO_CACHE_REL[tkey]
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text("\n".join(json.dumps(it) for it in items) + "\n", encoding="utf-8")
        (cpath.parent / "run_manifest.json").write_text('{"mode": "mock"}\n', encoding="utf-8")

    return ledger_path, runs_dir, total_dec


def _make_valid_final_dir(final_dir: Path) -> None:
    """Create a minimal schema-compliant synthetic lockbox output directory in tmp_path."""
    final_dir.mkdir(parents=True, exist_ok=True)
    (final_dir / "FINAL_TEST.lock").write_text(
        f"2026-12-01T00:00:00Z runs=['w2_e1'] out_dir={final_dir} reason=synthetic_test\n",
        encoding="utf-8",
    )

    sample_row = [
        "E1", "w2_e1", "frozen_order", "linear_icir", "final_test",
        "0", "0", "", "", "", "", "", "True", "666",
        "1.0", "1.1", "0.9", "-0.05", "-0.2", "-0.2",
        "0.0", "0.0", "0.0", "0.0", "0.45", "False", "empty library cash",
    ]
    for fname in ("main_results_table.csv", "ablation_table.csv"):
        with (final_dir / fname).open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(vrp.MAIN_AND_ABLATION_COLUMNS)
            w.writerow(sample_row)

    with (final_dir / "robustness_e5.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(vrp.ROBUSTNESS_E5_COLUMNS)
        w.writerow([
            "E1", "csi300", "final_test", "csi300", "SH000300",
            "0.0005", "0.0015", "50", "5", "0.02", "True", "666",
            "1.0", "1.1", "0.9", "-0.05", "-0.2", "-0.2",
            "0.0", "0.0", "0.0", "0.0", "0.45", "cash",
        ])

    (final_dir / "robustness_e5.json").write_text(
        json.dumps(
            {
                "schema_version": "robustness_e5_v1",
                "slices": list(vrp.ROBUSTNESS_REQUIRED_SLICES),
                "csi500_benchmark_used": "SH000905",
                "csi500_benchmark_fallback": False,
                "rows": [{"method": "E1", "slice": "csi300"}],
            }
        ),
        encoding="utf-8",
    )

    (final_dir / "audit_dsr_pbo.json").write_text(
        json.dumps(
            {
                "schema_version": "audit_dsr_pbo_v1",
                "n_trials": 389,
                "dsr": {"E1": {"dsr": None, "status": "zero_variance_cash"}},
                "pbo": {"w2_e1": {"pbo": None, "status": "degenerate_identical_variants"}},
            }
        ),
        encoding="utf-8",
    )

    (final_dir / "final_summary.json").write_text(
        json.dumps(
            {
                "schema_version": "final_summary_v1",
                "synthetic": True,
                "freeze_tag": None,
                "git_commit": "deadbeef",
                "kernel_manifest_sha256": vrp.CANONICAL_MANIFEST_SHA256,
                "data_identity": {"mode": "synthetic"},
                "ours_plus_degenerates_to_b1": True,
                "paid_llm_calls_during_final": 0,
                "spent_rmb_during_final": 0.0,
                "methods": {"E1": {"library_size": 0}},
                "selection_gap_files": ["selection_gap_w2_e1.csv"],
                "robustness_e5_path": "robustness_e5.csv",
                "audit_dsr_pbo_path": "audit_dsr_pbo.json",
            }
        ),
        encoding="utf-8",
    )

    with (final_dir / "selection_gap_w2_e1.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(vrp.SELECTION_GAP_COLUMNS)
        w.writerow([1, 0, "", "", "", "empty_library"])

    nav_dir = final_dir / "nav"
    nav_dir.mkdir(parents=True, exist_ok=True)
    with (nav_dir / "e1_final_test.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datetime", *vrp.NAV_REQUIRED_COLUMNS])
        w.writerow(["2024-01-09", 0.0, 0.0, 0.0, 0.01, 1.0, 1.01, 0.99])


def test_decimal_ledger_recomputation_and_tamper_detection(tmp_path: Path) -> None:
    ledger_path, runs_dir, expected_total = _write_synthetic_ledger_and_cache(tmp_path)

    res = vrp.verify_ledger_and_caches(
        ledger_path=ledger_path,
        runs_dir=runs_dir,
        expected_rows=3,
        expected_total_rmb=expected_total,
        require_all_11_w2_caches=False,
    )
    assert res["ok"] is True, res["problems"]
    assert res["row_count"] == 3
    assert Decimal(res["total_rmb_decimal"]) == expected_total
    assert res["w2_cache_matched_count"] == 2

    # 1) Tamper cost_rmb in ledger -> caught
    tampered_ledger = tmp_path / "runs" / "LEDGER_tampered.jsonl"
    lines = ledger_path.read_text(encoding="utf-8").splitlines()
    row0 = json.loads(lines[0])
    row0["cost_rmb"] = 0.999999
    tampered_ledger.write_text("\n".join([json.dumps(row0), *lines[1:]]) + "\n", encoding="utf-8")

    bad_cost = vrp.verify_ledger_and_caches(
        ledger_path=tampered_ledger,
        runs_dir=runs_dir,
        require_all_11_w2_caches=False,
    )
    assert bad_cost["ok"] is False
    assert any("cost_rmb mismatch" in p for p in bad_cost["problems"])

    # 2) Tamper cache tokens -> 1:1 cache match fails
    cpath = runs_dir / vrp.W2_TASK_TO_CACHE_REL["w2_e4"]
    clines = cpath.read_text(encoding="utf-8").splitlines()
    c0 = json.loads(clines[0])
    c0["usage"]["completion_tokens"] = 999
    cpath.write_text("\n".join([json.dumps(c0), *clines[1:]]) + "\n", encoding="utf-8")

    bad_cache = vrp.verify_ledger_and_caches(
        ledger_path=ledger_path,
        runs_dir=runs_dir,
        require_all_11_w2_caches=False,
    )
    assert bad_cache["ok"] is False
    assert any("1:1 cache/ledger mismatch" in p for p in bad_cache["problems"])


def test_manifest_and_macro_tamper_detection(tmp_path: Path) -> None:
    real_man = resolve_path("alphagodel/core/MANIFEST.sha256.json")
    man_copy = tmp_path / "MANIFEST.sha256.json"
    man_data = json.loads(real_man.read_text(encoding="utf-8"))
    man_copy.write_text(json.dumps(man_data, indent=2, sort_keys=True), encoding="utf-8")

    assert vrp.check_kernel_manifest(man_copy)["ok"] is True

    # Tamper one hash
    first_key = next(iter(man_data))
    man_data[first_key] = "0" * 64
    man_copy.write_text(json.dumps(man_data, indent=2, sort_keys=True), encoding="utf-8")
    tampered_res = vrp.check_kernel_manifest(man_copy)
    assert tampered_res["ok"] is False
    assert any(first_key in p for p in tampered_res["problems"])

    # Macro copy passes then fails on tamper
    macro_dir = _make_synthetic_macro_dir(tmp_path)
    assert vrp.check_macro_manifest(macro_dir)["ok"] is True

    pmi_csv = macro_dir / "PMI.csv"
    pmi_csv.write_text(pmi_csv.read_text(encoding="utf-8") + "2099-01-01,50.0,2099-02,index\n", encoding="utf-8")
    macro_bad = vrp.check_macro_manifest(macro_dir)
    assert macro_bad["ok"] is False


def test_missing_cn_data_graceful_vs_required(tmp_path: Path) -> None:
    absent = tmp_path / "nonexistent_cn_data"
    skipped = vrp.check_data_manifest(require_cn_data=False, qlib_data_dir=absent)
    assert skipped["ok"] is True
    assert skipped["status"] == "skipped_missing_cn_data"

    required = vrp.check_data_manifest(require_cn_data=True, qlib_data_dir=absent)
    assert required["ok"] is False
    assert required["status"] == "missing_cn_data"


def test_check_final_schema_validation_and_tamper(tmp_path: Path) -> None:
    final_dir = tmp_path / "final_synth"
    _make_valid_final_dir(final_dir)
    ok_res = vrp.check_final_dir(final_dir)
    assert ok_res["ok"] is True, ok_res["problems"]

    # Missing FINAL_TEST.lock -> fails
    (final_dir / "FINAL_TEST.lock").unlink()
    no_lock = vrp.check_final_dir(final_dir)
    assert no_lock["ok"] is False
    assert any("FINAL_TEST.lock" in p for p in no_lock["problems"])
    _make_valid_final_dir(final_dir)

    # Non-zero paid calls in final_summary.json -> fails
    sum_path = final_dir / "final_summary.json"
    sdoc = json.loads(sum_path.read_text(encoding="utf-8"))
    sdoc["paid_llm_calls_during_final"] = 1
    sum_path.write_text(json.dumps(sdoc), encoding="utf-8")
    bad_spend = vrp.check_final_dir(final_dir)
    assert bad_spend["ok"] is False
    assert any("paid_llm_calls_during_final" in p for p in bad_spend["problems"])

    # NaN in audit_dsr_pbo.json -> fails strict allow_nan=False check
    _make_valid_final_dir(final_dir)
    (final_dir / "audit_dsr_pbo.json").write_text(
        '{"schema_version": "audit_dsr_pbo_v1", "n_trials": 10, "dsr": {"E1": {"dsr": NaN}}, "pbo": {}}',
        encoding="utf-8",
    )
    bad_nan = vrp.check_final_dir(final_dir)
    assert bad_nan["ok"] is False


def test_cli_bundle_manifest_and_isolated_overrides(tmp_path: Path) -> None:
    ledger_path, runs_dir, _ = _write_synthetic_ledger_and_cache(tmp_path)
    macro_dir = _make_synthetic_macro_dir(tmp_path)
    man_copy = tmp_path / "MANIFEST.sha256.json"
    man_copy.write_text(resolve_path("alphagodel/core/MANIFEST.sha256.json").read_text(encoding="utf-8"), encoding="utf-8")
    final_dir = tmp_path / "final_synth"
    _make_valid_final_dir(final_dir)
    report_out = tmp_path / "repro_report.json"

    # 1) --print-bundle-manifest standalone exits 0 and prints paths + bytes
    proc_bundle = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_reproducibility_pack.py"),
            "--print-bundle-manifest",
            "--ledger",
            str(ledger_path),
            "--runs-dir",
            str(runs_dir),
            "--macro-dir",
            str(macro_dir),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bundle.returncode == 0, proc_bundle.stderr
    assert "LEDGER.jsonl" in proc_bundle.stdout
    assert "llm_cache.jsonl" in proc_bundle.stdout

    # 2) Full isolated CLI verification (--skip-replay + --check-final)
    proc_cli = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "verify_reproducibility_pack.py"),
            "--mode",
            "quick",
            "--ledger",
            str(ledger_path),
            "--runs-dir",
            str(runs_dir),
            "--macro-dir",
            str(macro_dir),
            "--manifest",
            str(man_copy),
            "--check-final",
            str(final_dir),
            "--report-out",
            str(report_out),
            "--skip-replay",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_cli.returncode == 0, f"STDOUT:\n{proc_cli.stdout}\nSTDERR:\n{proc_cli.stderr}"
    rep = json.loads(report_out.read_text(encoding="utf-8"))
    assert rep["overall_ok"] is True
    assert rep["paid_llm_calls"] == 0
    assert rep["spent_rmb"] == 0.0
    assert rep["ledger_and_caches"]["ledger_unchanged_across_replay"] is True
    assert rep["final_lockbox_check"]["ok"] is True
