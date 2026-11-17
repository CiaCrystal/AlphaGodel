"""Kernel integrity preflight tests (R02-01 / T04).

Verifies:
1. Real alphagodel/core/MANIFEST.sha256.json verifies cleanly (verify == []).
2. A deliberately corrupted temporary manifest aborts OuterLoop, 02_run_inner.py, and 03_run_rsi.py
   BEFORE any inner-loop execution or LLM backend call (inner_calls == 0, backend_calls == 0).
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from alphagodel.config import PROJECT_ROOT, resolve_path
from alphagodel.core.integrity import IntegrityError, verify
from alphagodel.core.llm import LLMClient
from alphagodel.meta.archive import Archive
from alphagodel.meta.meta_agent import MetaAgent
from alphagodel.meta.outer_loop import OuterLoop
from alphagodel.synthetic import synthetic_scorer


def test_real_kernel_manifest_is_intact():
    manifest = resolve_path("alphagodel/core/MANIFEST.sha256.json")
    problems = verify(manifest)
    assert problems == [], f"Real kernel manifest has mismatches: {problems}"


def test_corrupted_manifest_aborts_outer_loop_before_any_inner_or_backend_call(cfg, v0_dir, tmp_path):
    real_manifest = resolve_path("alphagodel/core/MANIFEST.sha256.json")
    corrupted = tmp_path / "BAD_MANIFEST.json"
    m_data = json.loads(real_manifest.read_text(encoding="utf-8"))
    first_file = next(iter(m_data))
    m_data[first_file] = "0" * 64
    corrupted.write_text(json.dumps(m_data), encoding="utf-8")

    counts = {"inner_calls": 0, "backend_calls": 0}

    class SpyBackend:
        def complete(self, messages, model, temperature, max_tokens, json_mode, role):
            counts["backend_calls"] += 1
            raise AssertionError("Backend must never be called when kernel manifest is corrupted!")

    def spy_inner_factory(genome, playbook):
        counts["inner_calls"] += 1
        raise AssertionError("Inner loop must never be constructed or run when kernel manifest is corrupted!")

    seed = tmp_path / "genomes" / "v0"
    shutil.copytree(v0_dir, seed)
    llm = LLMClient(SpyBackend(), "spy", tmp_path / "c.jsonl")
    loop = OuterLoop(
        cfg,
        meta_agent=MetaAgent(llm),
        inner_factory=spy_inner_factory,
        scorer=synthetic_scorer,
        archive=Archive(tmp_path / "archive"),
        seed_genome_dir=seed,
        out_dir=tmp_path / "run",
        manifest_path=corrupted,
    )

    with pytest.raises(IntegrityError):
        loop.run(generations=1)

    assert counts["inner_calls"] == 0
    assert counts["backend_calls"] == 0


@pytest.mark.parametrize("script_name,extra_args", [
    ("02_run_inner.py", ["--mock", "--synthetic", "--rounds", "1"]),
    ("03_run_rsi.py", ["--mock", "--synthetic", "--generations", "1"]),
])
def test_cli_scripts_preflight_fail_immediately_on_corrupted_manifest(tmp_path, script_name, extra_args):
    corrupted = tmp_path / "corrupt_manifest.json"
    corrupted.write_text('{"alphagodel/core/data.py": "' + ("f" * 64) + '"}', encoding="utf-8")
    run_out = tmp_path / f"out_{script_name}"

    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / script_name),
            "--manifest-path", str(corrupted),
            "--run-name", str(run_out),
            *extra_args,
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "IntegrityError" in proc.stderr
    assert not (run_out / "trace.jsonl").exists(), "Preflight should fail before creating runtime trace/client!"
