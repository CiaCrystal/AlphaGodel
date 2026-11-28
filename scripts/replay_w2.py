"""P1/P5, W2: verify a recorded W2 run by reproducing its results without credentials or INET."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import PROJECT_ROOT, resolve_path
from alphagodel.core.integrity import sha256_file
from alphagodel.core.tracelog import write_json_atomic

OFFLINE_BOOTSTRAP = """
import runpy
import socket
import sys

def block_inet(event, args):
    if event == 'socket.__new__' and args[1] in (socket.AF_INET, socket.AF_INET6):
        raise RuntimeError('INET socket blocked during W2 replay')
    if event in ('socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.getnameinfo'):
        raise RuntimeError('Network resolution blocked during W2 replay')

sys.addaudithook(block_inet)
try:
    socket.socket(socket.AF_INET, socket.SOCK_STREAM)
except RuntimeError:
    pass
else:
    raise RuntimeError('Network guard self-test failed')
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""

PORTFOLIO_RTOL = 1e-12
PORTFOLIO_ATOL = 1e-10


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def replay_args(recorded: dict, source: Path, out: Path) -> tuple[list[str], list[str]]:
    invocation = recorded["invocation"]
    mode = recorded["mode"]
    flags = []
    if mode in {"inner_only", "derived_inner_prefix"}:
        script = "02_run_inner.py"
        actual = load(source / "inner_result.json")["result"]["rounds"]
        flags += ["--config", invocation["config"], "--genome", invocation["genome"], "--rounds", str(len(actual))]
        for key in ("task_budget_rmb", "task_key", "budget_key"):
            if invocation.get(key) is not None:
                flags += [f"--{key.replace('_', '-')}", str(invocation[key])]
        if invocation.get("call_portfolio_manager"):
            flags.append("--call-portfolio-manager")
        artifacts = ["library.json", "playbook.json", "inner_result.json"]
        if mode == "derived_inner_prefix":
            artifacts.remove("playbook.json")
    elif mode == "outer_rsi":
        script = "03_run_rsi.py"
        flags += ["--config", invocation["config"], "--generations", str(load(source / "checkpoint.json")["last_generation"])]
        for key in ("seed_library", "task_key"):
            if invocation.get(key):
                flags += [f"--{key.replace('_', '-')}", invocation[key]]
        artifacts = ["library.json", "playbook.json", "checkpoint.json", "lineage.mmd"]
    elif mode == "honeypot_audit":
        script = "run_honeypot_audit.py"
        flags += ["--config", invocation["config"]]
        artifacts = ["honeypot_result.json"]
    elif mode == "factor_valid_portfolio":
        script = "run_valid_portfolio.py"
        flags += ["--source-run", invocation["source_run"], "--method", invocation["method"]]
        artifacts = ["portfolio_order.json", "portfolio_result.json", "nav_factor_valid.csv"]
    else:
        raise ValueError(f"Unsupported W2 replay mode: {mode}")

    request = recorded["llm_request_contract"]
    if request["mock"]:
        flags.append("--mock")
    if mode in {"inner_only", "derived_inner_prefix", "outer_rsi"} and recorded["data_identity"].get("mode") == "synthetic":
        flags.append("--synthetic")
    if mode in {"inner_only", "derived_inner_prefix"} and request["legacy_cache_protocol"]:
        flags.append("--legacy-cache-v1")
    common = ["--replay", "--run-name", str(out), "--cache-source", str(source / "llm_cache.jsonl")]
    return [str(PROJECT_ROOT / "scripts" / script), *flags, *common], artifacts


def compare(name: str, source: Path, out: Path) -> bool:
    if name == "nav_factor_valid.csv":
        import pandas as pd

        a, b = (pd.read_csv(folder / name, index_col=0) for folder in (source, out))
        try:
            pd.testing.assert_frame_equal(a, b, check_exact=False, check_dtype=False,
                                          rtol=PORTFOLIO_RTOL, atol=PORTFOLIO_ATOL)
        except AssertionError:
            return False
        return True
    if name.endswith(".mmd"):
        return sha256_file(source / name) == sha256_file(out / name)
    a, b = load(source / name), load(out / name)
    if name == "inner_result.json":
        def normalize_inner(doc: dict) -> dict:
            doc["result"].pop("cost_rmb")
            doc["result"].pop("n_llm_calls")
            doc.pop("stop")
            return doc
        a, b = normalize_inner(a), normalize_inner(b)
    elif name == "checkpoint.json":
        for doc in (a, b):
            for record in doc["archive"]:
                record.pop("cost_rmb")
    elif name in {"honeypot_result.json", "portfolio_result.json"}:
        for doc in (a, b):
            doc.pop("paid_calls")
            doc.pop("spent_rmb")
        if name == "portfolio_result.json":
            for key in ("metrics", "factor_weights", "terminal_nav"):
                x, y = a.pop(key), b.pop(key)
                if x is None or y is None:
                    if x != y:
                        return False
                elif x.keys() != y.keys() or any(
                    not (math.isclose(x[k], y[k], rel_tol=PORTFOLIO_RTOL, abs_tol=PORTFOLIO_ATOL)
                         or (math.isnan(x[k]) and math.isnan(y[k]))) for k in x
                ):
                    return False
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def replay_identity(manifest: dict) -> dict:
    """Bind input content while permitting the verified data and genome to move with the repository."""
    return {
        "kernel": manifest["kernel_manifest_sha256"], "code": manifest["source_sha256"],
        "genome": manifest["genome"]["tree_sha256"], "config": manifest["config_sha256"],
        "data": {k: v for k, v in manifest["data_identity"].items() if k != "provider_uri"},
        "macro": manifest["macro_manifest_sha256"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True, help="fresh replay directory")
    ap.add_argument("--macos-network-sandbox", action="store_true", help="also apply the macOS deny-network profile")
    args = ap.parse_args()
    source, out = map(lambda p: resolve_path(p).resolve(), (args.source, args.out))
    if source == out or out.is_relative_to(source) or out.exists():
        ap.error("--out must be a fresh directory outside the recorded run")
    recorded = load(source / "run_manifest.json")
    cfg = recorded["config_resolved"]
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY") and k != cfg["llm"]["api_key_env"]}
    env[cfg["llm"]["model_env"]] = recorded["llm_request_contract"]["model"]
    env["DEEPSEEK_THINKING"] = recorded["llm_request_contract"]["thinking"]
    # Matched source, cache and global ledger hashes are checked across the subprocess.
    ledger = resolve_path(cfg["project"]["runs_dir"]) / "LEDGER.jsonl"
    files = {"ledger": ledger, "cache": source / "llm_cache.jsonl", "manifest": source / "run_manifest.json"}
    def hashes() -> dict:
        return {k: sha256_file(p) if p.is_file() else None for k, p in files.items()}

    before = hashes()
    entry, artifacts = replay_args(recorded, source, out)
    command = [sys.executable, "-c", OFFLINE_BOOTSTRAP, *entry]
    if args.macos_network_sandbox:
        command = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", *command]
    subprocess.run(command, cwd=PROJECT_ROOT, env=env, check=True)
    after = hashes()
    reproduced = load(out / "run_manifest.json")
    if replay_identity(recorded) != replay_identity(reproduced):
        raise ValueError("Replay inputs differ from the recorded manifest")
    if before["cache"] != sha256_file(out / "llm_cache.jsonl"):
        raise ValueError("Replay changed the isolated cache copy")
    with (out / "trace.jsonl").open(encoding="utf-8") as trace:
        if any(json.loads(line)["event"] == "llm_call" for line in trace if line.strip()):
            raise RuntimeError("Replay trace contains a backend call")
    parity = {name: compare(name, source, out) for name in artifacts}
    if before != after or not all(parity.values()):
        raise RuntimeError(f"Replay parity failure: artifacts={parity}, unchanged_source_and_ledger={before == after}")
    write_json_atomic(out / "replay_verification.json", {
        "status": "verified", "scope": recorded["mode"], "source": str(source),
        "cache_misses": 0, "paid_calls": 0, "spent_rmb": 0.0, "keyless": True,
        "python_inet_blocked": True, "macos_network_sandbox": args.macos_network_sandbox,
        "ledger_unchanged": before["ledger"] == after["ledger"], "sha256_before": before, "sha256_after": after,
        "artifact_parity": parity,
        "portfolio_numeric_tolerance": (
            {"rtol": PORTFOLIO_RTOL, "atol": PORTFOLIO_ATOL}
            if recorded["mode"] == "factor_valid_portfolio" else None
        ),
    })
    print(f"Verified replay of {source.name} -> {out}")


if __name__ == "__main__":
    main()
