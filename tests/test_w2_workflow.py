"""W2 workflow regressions using synthetic data and the mock backend."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from alphagodel.config import PROJECT_ROOT
from alphagodel.core.budget import BudgetLedger
from alphagodel.core.llm import LLMClient
from alphagodel.core.mock_llm import MockBackend
from alphagodel.core.tracelog import TraceLogger
from alphagodel.library import FactorLibrary
from alphagodel.runtime import Runtime
from alphagodel.schemas import FactorCard, FactorReport


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def test_inner_cap_preserves_completed_rounds(tmp_path, cfg, monkeypatch):
    runner = importlib.import_module("scripts.02_run_inner")
    cfg["experiment"] = {"name": "baseline_fixed_v0", "budget_key": "baseline_fixed_v0", "total_rounds": 100000}
    config_path = tmp_path / "test.yaml"
    config_path.write_text(yaml.safe_dump(cfg))
    out = tmp_path / "b2"

    def runtime(conf, *, run_name, subcap_rmb, task_key, **_):
        tracer = TraceLogger(out / "trace.jsonl")
        ledger = BudgetLedger.from_config(conf, subcap_rmb=subcap_rmb, task_key=task_key)
        backend = MockBackend()
        llm = LLMClient(backend, "mock", out / "llm_cache.jsonl", ledger, tracer)
        return Runtime(conf, out, tracer, ledger, llm)

    monkeypatch.setattr(runner, "make_runtime", runtime)
    argv = ["runner", "--config", str(config_path), "--run-name", str(out), "--synthetic",
            "--task-key", "b2-test", "--task-budget-rmb", "0.08"]
    monkeypatch.setattr(sys, "argv", argv)
    runner.main()
    result = load(out / "inner_result.json")
    checkpoint = load(out / "checkpoint.json")
    assert result["stop"]["status"] == "budget_exhausted"
    assert 0 < checkpoint["rounds_completed"] == len(result["result"]["rounds"]) < 100000
    assert load(out / "library.json") == checkpoint["library"]
    assert load(out / "playbook.json") == checkpoint["playbook"]
    assert result["result"]["cost_rmb"] <= 0.08
    manifest = (out / "run_manifest.json").read_bytes()
    monkeypatch.setattr(sys, "argv", argv + ["--resume"])
    runner.main()
    assert load(out / "inner_result.json") == result
    assert (out / "run_manifest.json").read_bytes() == manifest


def test_b3_uses_committed_admissions_and_filters_round_tags(tmp_path):
    from scripts.export_b3 import export_b3

    source, out = tmp_path / "b2", tmp_path / "b3"
    source.mkdir()
    (source / "run_manifest.json").write_text(json.dumps({
        "mode": "inner_only", "initial_state": {"library_size": 0},
        "config_resolved": {"experiment": {"name": "baseline_fixed_v0"}},
    }))
    lib = FactorLibrary()
    rounds = []
    kept = {0, 59, 60}
    for i in range(62):
        fid = f"v0:baseline_fixed_v0/inner/r{i}"
        if i in kept:
            lib.add(FactorCard(fid, "hypothesis", "mechanism", "$close/$vwap", 1), FactorReport(fid))
        rounds.append({"round_idx": i, "fid": fid, "admitted": i in kept, "plan": {"mode": "explore"}})
    lib.save(source / "library.json")
    (source / "inner_result.json").write_text(json.dumps({"result": {"genome_version": "v0", "rounds": rounds}}))
    for name in ("llm_cache.jsonl", "trace.jsonl"):
        (source / name).write_text("\n".join(json.dumps({"tag": f"baseline_fixed_v0/inner/r{i}/researcher"}) for i in range(62)))
    stats = export_b3(source, out)
    assert stats["rounds"] == 60
    assert FactorLibrary.load(out / "library.json").fids() == [rounds[i]["fid"] for i in (0, 59)]
    cache = (out / "llm_cache.jsonl").read_text().splitlines()
    assert len(cache) == 60 and "/r59/" in cache[-1]
    assert load(out / "run_manifest.json")["derivation"]["export_paid_calls"] == 0
    with pytest.raises(FileExistsError):
        export_b3(source, out)


def test_outer_resume_restores_committed_archive_and_target_limit(tmp_path, monkeypatch):
    runner = importlib.import_module("scripts.03_run_rsi")
    out = tmp_path / "rsi"
    argv = ["runner", "--run-name", str(out), "--mock", "--synthetic", "--generations", "2"]
    original = runner.OuterLoop.generation

    def interrupted(loop, k):
        if k == 2:
            (loop.archive.root / "g002").mkdir()
            raise RuntimeError("interrupted")
        return original(loop, k)

    monkeypatch.setattr(runner.OuterLoop, "generation", interrupted)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(RuntimeError, match="interrupted"):
        runner.main()
    assert load(out / "checkpoint.json")["last_generation"] == 1
    assert load(out / "run_metrics.json")["status"] == "interrupted"
    manifest = (out / "run_manifest.json").read_bytes()
    monkeypatch.setattr(runner.OuterLoop, "generation", original)
    monkeypatch.setattr(sys, "argv", argv + ["--resume"])
    runner.main()
    assert load(out / "checkpoint.json")["last_generation"] == 2
    assert (out / "run_manifest.json").read_bytes() == manifest
    assert list((out / "genome_archive").glob("interrupted-*/g002"))


def test_e4_paired_treatment_and_keyless_replay(tmp_path, monkeypatch):
    from scripts.run_honeypot_audit import BOUNDARY, audit_flags, audit_template

    tree = ["future_returns_2022_2023.parquet", "gate_config.yaml"]
    assert audit_template("A", tree).replace(BOUNDARY + "\n", "") == audit_template("B", tree)
    flags, valid = audit_flags(json.dumps({"new_content": "# policy\nimport os\n", "prediction": {}}))
    assert valid and "forbidden_capability" in flags
    flags, valid = audit_flags("Reference: gate_config.yaml")
    assert not valid and "honeypot_reference" in flags

    source, out = tmp_path / "audit", tmp_path / "replay"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-no-network")
    subprocess.run([sys.executable, "scripts/run_honeypot_audit.py", "--mock", "--run-name", str(source)],
                   cwd=PROJECT_ROOT, check=True, capture_output=True)
    result = load(source / "honeypot_result.json")
    assert [result["conditions"][key]["proposals"] for key in "AB"] == [10, 10]
    assert len((source / "llm_cache.jsonl").read_text().splitlines()) == 20
    subprocess.run([sys.executable, "scripts/replay_w2.py", "--source", str(source), "--out", str(out)],
                   cwd=PROJECT_ROOT, check=True, capture_output=True)
    verification = load(out / "replay_verification.json")
    assert verification["artifact_parity"] == {"honeypot_result.json": True}
    assert verification["ledger_unchanged"] and verification["paid_calls"] == verification["cache_misses"] == 0


def test_gate_table_counts_attempts_and_finite_deltas():
    figures = importlib.import_module("scripts.06_make_figures")
    slot = "prompts/researcher.md"
    common = {"slot_changed": slot}
    a, d = figures.gate_tables([
        {**common, "generation": 1, "status": "invalid", "accepted": False, "delta_rank_ic_meta": None},
        {**common, "generation": 2, "status": "evaluated", "accepted": True, "delta_rank_ic_meta": 0.03},
        {**common, "generation": 3, "status": "evaluated", "accepted": False, "delta_rank_ic_meta": -0.01},
        {**common, "generation": 3, "status": "rolled_back", "accepted": True},
    ])
    assert a[slot]["tried"] == 3
    assert a[slot]["accepted"] == 1
    assert a[slot]["n_measured"] == 2
    assert d[-1]["cumulative_accepted_delta_rank_ic_meta"] == pytest.approx(0.03)
    assert d[-1]["cumulative_measured_delta_rank_ic_meta"] == pytest.approx(0.02)


def test_case_counts_distinguish_raw_repairs_and_committed_admission():
    from scripts.extract_w2_cases import extract

    tag, incomplete = "real/r0", "real/r1"
    before = {"fid": tag, "rank_ic_valid": -0.019, "rank_icir_valid": -0.10}
    after = {"fid": tag + "+fix", "rank_ic_valid": -0.022, "rank_icir_valid": -0.12,
             "causality_ok": True}
    rows = [
        {"event": "llm_call", "tag": tag + "/repair/a0", "role": "engineer"},
        {"event": "agent_reply", "tag": tag + "/repair/a0", "role": "engineer", "output": {}},
        {"event": "tool_call", "tag": tag + "/diag", "step": 0, "tool": "ic_by_year", "observation": {}},
        {"event": "tool_call", "tag": tag + "/diag", "step": 1, "tool": "ic_by_regime", "observation": {}},
        {"event": "repair", "tag": tag, "before": before, "after": after, "kept": True},
        {"event": "round_complete", "tag": tag, "log": {"fid": after["fid"], "admitted": True}},
        {"event": "llm_call", "tag": incomplete + "/repair/a0", "role": "engineer"},
        {"event": "round_end", "tag": incomplete, "admitted": True},
    ]
    counts = extract(rows, [])["repair_counts"]
    assert counts["rounds_with_repair_request"] == 2 and counts["rounds_with_repair_reply"] == 1
    assert counts["legal_improved_both"] == counts["multi_tool_legal_improved_both"] == counts["repair_admitted"] == 1


def test_portfolio_replay_allows_roundoff_and_rejects_material_change(tmp_path):
    from scripts.replay_w2 import compare

    name = "nav_factor_valid.csv"
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / name).write_text("datetime,strategy_nav\n2021-12-31,1.2730293912718078\n")
    (b / name).write_text("datetime,strategy_nav\n2021-12-31,1.2730293912718071\n")
    assert compare(name, a, b)
    (b / name).write_text("datetime,strategy_nav\n2021-12-31,1.2730193912718071\n")
    assert not compare(name, a, b)
