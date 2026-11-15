"""W1 D1: calibrate the real per-call cost of DeepSeek Flash (owner P3). Spends < 0.2 RMB.

    python scripts/calibrate_llm_price.py --n 20

Sends n realistic researcher-sized prompts (shared prefix, so cache hits can be observed), prints token
usage, cache-hit ratio and the cost under configs/base.yaml prices. Compare with the DeepSeek console
bill and update llm.price_rmb_per_m in configs/base.yaml + docs/handoff/HANDOFF.md.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.base import render  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.budget import BudgetLedger, PriceTable  # noqa: E402
from alphagodel.core.llm import build_client  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args()
    cfg = load_config("configs/base.yaml")
    cfg["experiment"] = {"name": "dev", "budget_key": "dev"}
    ledger = BudgetLedger.from_config(cfg)
    llm = build_client(cfg, resolve_path("runs/dev/calib_cache.jsonl"), ledger, None)
    g = Genome.load(resolve_path("genomes/v0"))
    tot_p = tot_c = tot_o = 0
    for i in range(args.n):
        prompt = render(g.prompt("prompts/researcher.md"),
                        plan={"mode": "explore", "direction": f"calibration probe #{i}"},
                        library={"size": 0, "top": []}, playbook="(empty playbook)")
        r = llm.chat("researcher", [{"role": "user", "content": prompt}], call_tag=f"calib/{i}")
        tot_p, tot_c, tot_o = tot_p + r.usage.prompt_tokens, tot_c + r.usage.cached_tokens, tot_o + r.usage.completion_tokens
        print(f"#{i:02d} prompt={r.usage.prompt_tokens} cached={r.usage.cached_tokens} out={r.usage.completion_tokens} cost={r.cost_rmb:.5f}")
    n = max(1, args.n)
    print(f"avg prompt={tot_p / n:.0f} cached_ratio={tot_c / max(1, tot_p):.2%} out={tot_o / n:.0f} "
          f"avg_cost={ledger.spent / n:.5f} RMB/call (with configured prices {PriceTable.from_config(cfg)})")


if __name__ == "__main__":
    main()
