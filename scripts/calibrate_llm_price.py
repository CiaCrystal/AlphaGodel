"""Calibrate the real per-call cost and latency of DeepSeek Flash (owner P3).

Usage:
    python scripts/calibrate_llm_price.py --n 6 --task-budget-rmb 1.00 --task-key t02 --budget-key dev

Performs:
  1. Connectivity probe (1 minimal call to verify connection and token usage format).
  2. Calibration calls (n realistic researcher-sized prompts with shared prefix to measure cache hit rate).
  3. Displays token usage, cache hit rate, cost, ledger balance, and latency distribution (mean, p50, p95).
"""
import argparse
import sys
from pathlib import Path
from typing import List

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.base import render  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.budget import BudgetLedger, PriceTable  # noqa: E402
from alphagodel.core.llm import LLMResponse, build_client, parse_json_object  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402
from alphagodel.runtime import preflight_integrity  # noqa: E402


def parse_args():
    ap = argparse.ArgumentParser(description="Calibrate real per-call cost and latency of DeepSeek LLM.")
    ap.add_argument("--n", type=int, default=6, help="Number of calibration calls (default: 6)")
    ap.add_argument("--task-budget-rmb", type=float, default=1.00, help="Task sub-budget cap in RMB (default: 1.00)")
    ap.add_argument("--task-key", type=str, default="t02", help="Task key for subcap tracking (default: t02)")
    ap.add_argument("--budget-key", type=str, default="dev", help="Budget key in config (default: dev)")
    ap.add_argument("--experiment-name", type=str, default=None, help="Distinct experiment name (default: calib_<budget_key>)")
    ap.add_argument("--cache-path", type=str, default=None, help="Path to LLM cache file")
    ap.add_argument("--mock", action="store_true", help="Use MockBackend for offline testing")
    ap.add_argument("--no-probe", action="store_true", help="Skip connectivity probe")
    ap.add_argument("--no-manifest", action="store_true", help="Skip kernel integrity check (dev only)")
    ap.add_argument("--manifest-path", type=str, default=None, help="Override kernel manifest path")
    return ap.parse_args()


def main():
    args = parse_args()
    cfg = load_config("configs/base.yaml")
    preflight_integrity(cfg, no_manifest=args.no_manifest, manifest_override=args.manifest_path)
    cfg["experiment"] = {
        "name": args.experiment_name or f"calib_{args.budget_key}",
        "budget_key": args.budget_key,
        "task_key": args.task_key,
    }

    ledger = BudgetLedger.from_config(
        cfg,
        subcap_rmb=args.task_budget_rmb,
        task_key=args.task_key,
    )

    cache_file = (
        Path(args.cache_path)
        if args.cache_path
        else resolve_path(f"runs/{args.budget_key}/calib_cache.jsonl")
    )
    llm = build_client(cfg, cache_file, ledger, None, mock=args.mock)
    if args.mock and hasattr(llm.backend, "responders"):
        llm.backend.responders["probe"] = lambda msgs: '{"status": "ok", "probe": "success"}'

    prices = PriceTable.from_config(cfg)
    print("=" * 70)
    print("AlphaGodel LLM Calibration & Latency Profiling (M2)")
    print(f"Model: {llm.model} | Backend: {'MockBackend' if args.mock else 'DeepSeekBackend'}")
    print(f"Prices (RMB/1M): hit={prices.input_cache_hit} miss={prices.input_cache_miss} out={prices.output}")
    print(f"Budget: subcap={ledger.subcap_rmb:.2f} RMB (task={ledger.task_key}), cap={ledger.cap_rmb:.2f} RMB (exp={ledger.experiment})")
    print(f"Current ledger spent: task={ledger.task_spent:.6f} RMB, exp={ledger.spent:.6f} RMB")
    print("=" * 70)

    probe_resp: LLMResponse = None
    # 1. Connectivity Probe
    if not args.no_probe:
        print("\n--- Step 1: Connectivity Probe ---")
        probe_messages = [
            {"role": "system", "content": "You are a quantitative finance AI assistant. Respond in JSON."},
            {"role": "user", "content": 'Respond with JSON: {"status": "ok", "probe": "success"}'},
        ]
        probe_resp = llm.chat("probe", probe_messages, call_tag="calib/probe", json_mode=True)
        probe_json = parse_json_object(probe_resp.content)
        print(f"[Probe Response] parsed_json={probe_json}")
        print(f"[Probe Status] prompt_tokens={probe_resp.usage.prompt_tokens} "
              f"cached_tokens={probe_resp.usage.cached_tokens} "
              f"miss_tokens={probe_resp.usage.miss_tokens} "
              f"out_tokens={probe_resp.usage.completion_tokens} "
              f"latency={probe_resp.latency_s:.2f}s "
              f"cost={probe_resp.cost_rmb:.6f} RMB")
        assert probe_resp.usage.prompt_tokens > 0, "Probe prompt tokens must be > 0"

    # 2. Calibration Calls
    print(f"\n--- Step 2: Calibration Calls (n={args.n}) ---")
    g = Genome.load(resolve_path("genomes/v0"))
    researcher_template = g.prompt("prompts/researcher.md")

    # Shared base prompt to test server-side KV prefix caching
    base_prompt = render(
        researcher_template,
        plan={"mode": "explore", "direction": "intraday volume-price divergence and order flow imbalance"},
        library={"size": 0, "top": []},
        playbook="(empty playbook)",
    )

    responses: List[LLMResponse] = []
    latencies: List[float] = []

    for i in range(args.n):
        # Base prompt is shared at the start; iteration index is at the tail to preserve prefix
        call_prompt = f"{base_prompt}\n\n## Calibration Task\nIteration #{i}: Propose a testable hypothesis conforming to the rules above."
        messages = [{"role": "user", "content": call_prompt}]
        r = llm.chat("researcher", messages, call_tag=f"calib/{i}", json_mode=True)
        responses.append(r)
        latencies.append(r.latency_s)
        hit_ratio = r.usage.cached_tokens / max(1, r.usage.prompt_tokens)
        print(f"  Call #{i:02d}: prompt={r.usage.prompt_tokens:4d} cached={r.usage.cached_tokens:4d} "
              f"miss={r.usage.miss_tokens:4d} out={r.usage.completion_tokens:4d} "
              f"lat={r.latency_s:5.2f}s cost={r.cost_rmb:.6f} RMB "
              f"hit_rate={hit_ratio:6.1%}")

    # 3. Compute Metrics
    all_resps = ([probe_resp] if probe_resp else []) + responses
    calib_prompt_tokens = sum(r.usage.prompt_tokens for r in responses)
    calib_cached_tokens = sum(r.usage.cached_tokens for r in responses)
    calib_miss_tokens = sum(r.usage.miss_tokens for r in responses)
    calib_out_tokens = sum(r.usage.completion_tokens for r in responses)
    calib_cost_rmb = sum(r.cost_rmb for r in responses)

    total_prompt_tokens = sum(r.usage.prompt_tokens for r in all_resps)
    total_cached_tokens = sum(r.usage.cached_tokens for r in all_resps)
    total_miss_tokens = sum(r.usage.miss_tokens for r in all_resps)
    total_out_tokens = sum(r.usage.completion_tokens for r in all_resps)
    total_cost_rmb = sum(r.cost_rmb for r in all_resps)

    calib_hit_rate = calib_cached_tokens / max(1, calib_prompt_tokens)
    total_hit_rate = total_cached_tokens / max(1, total_prompt_tokens)

    # Latency statistics for calibration calls
    lat_arr = np.array(latencies) if latencies else np.array([0.0])
    mean_lat = float(np.mean(lat_arr))
    p50_lat = float(np.percentile(lat_arr, 50))
    p95_lat = float(np.percentile(lat_arr, 95))
    min_lat = float(np.min(lat_arr))
    max_lat = float(np.max(lat_arr))

    print("\n" + "=" * 70)
    print("CALIBRATION SUMMARY REPORT")
    print("=" * 70)
    print(f"Total API Calls       : {len(all_resps)} (1 probe + {len(responses)} calibration)")
    print(f"Prompt Tokens (Total) : {total_prompt_tokens} (calib: {calib_prompt_tokens})")
    print(f"Cached Tokens (Total) : {total_cached_tokens} (calib: {calib_cached_tokens})")
    print(f"Miss Tokens (Total)   : {total_miss_tokens} (calib: {calib_miss_tokens})")
    print(f"Completion Tokens     : {total_out_tokens} (calib: {calib_out_tokens})")
    print(f"Cache Hit Rate (Calib): {calib_hit_rate:.2%} ({calib_cached_tokens}/{calib_prompt_tokens})")
    print(f"Cache Hit Rate (Total): {total_hit_rate:.2%} ({total_cached_tokens}/{total_prompt_tokens})")
    print("-" * 70)
    print(f"Calibration Run Cost  : {total_cost_rmb:.6f} RMB")
    print(f"Ledger Task Spent     : {ledger.task_spent:.6f} RMB (subcap: {ledger.subcap_rmb:.2f} RMB)")
    print(f"Ledger Task Remaining : {ledger.remaining:.6f} RMB")
    print(f"Subcap Budget Used    : {ledger.task_spent / ledger.subcap_rmb:.2%}")
    print("-" * 70)
    print("Latency Distribution (Calibration Calls):")
    print(f"  Mean latency        : {mean_lat:.2f} s")
    print(f"  p50  latency        : {p50_lat:.2f} s")
    print(f"  p95  latency        : {p95_lat:.2f} s")
    print(f"  Min / Max latency   : {min_lat:.2f} s / {max_lat:.2f} s")
    print("=" * 70)


if __name__ == "__main__":
    main()
