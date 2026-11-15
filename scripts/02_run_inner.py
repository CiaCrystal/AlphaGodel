"""Run the inner loop alone with a fixed genome (B2/B3 baselines, E3b/E3c ablations, debugging).

    python scripts/02_run_inner.py --mock --synthetic --rounds 3            # offline, zero cost
    python scripts/02_run_inner.py --config configs/exp/baseline_fixed_v0.yaml
    python scripts/02_run_inner.py --config configs/exp/abl_no_debate.yaml --replay   # reproduce from cache
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402
from alphagodel.meta.stats import summarize_rounds  # noqa: E402
from alphagodel.playbook import Playbook  # noqa: E402
from alphagodel.runtime import make_inner_factory, make_qlib_components, make_runtime  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/exp/baseline_fixed_v0.yaml")
    ap.add_argument("--genome", default="genomes/v0")
    ap.add_argument("--rounds", type=int, default=None, help="default: experiment.total_rounds or inner.rounds_per_run")
    ap.add_argument("--mock", action="store_true", help="offline MockBackend LLM (zero cost)")
    ap.add_argument("--replay", action="store_true", help="read LLM responses from cache only")
    ap.add_argument("--synthetic", action="store_true", help="synthetic evaluator/tools (no Qlib)")
    ap.add_argument("--run-name", default=None)
    args = ap.parse_args()

    cfg = load_config(args.config)
    rt = make_runtime(cfg, mock=args.mock, replay=args.replay, run_name=args.run_name)
    if args.synthetic:
        from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory
        evaluator, ctx_factory = SyntheticEvaluator(cfg), synthetic_tool_ctx_factory
    else:
        evaluator, ctx_factory, _ = make_qlib_components(cfg)
    genome = Genome.load(resolve_path(args.genome))
    playbook = Playbook.load(rt.run_dir / "playbook.json")
    library = FactorLibrary.load(rt.run_dir / "library.json")
    rounds = args.rounds or cfg["experiment"].get("total_rounds") or cfg["inner"]["rounds_per_run"]

    inner = make_inner_factory(rt, evaluator, ctx_factory)(genome, playbook)
    res, admitted = inner.run(library, rounds, seed=cfg["project"]["seed"], tag=f"{cfg['experiment']['name']}/inner",
                              round_offset=0)
    library = library.merge(admitted, generation=0)
    library.save(rt.run_dir / "library.json")
    playbook.save(rt.run_dir / "playbook.json")
    stats = summarize_rounds(res.rounds, [r.to_dict() for _, r in admitted])
    (rt.run_dir / "inner_result.json").write_text(json.dumps({"result": res.to_dict(), "stats": stats}, ensure_ascii=False, indent=2))
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"admitted {len(admitted)} factors; library size {len(library)}; paid calls {rt.llm.n_calls}; "
          f"spent {rt.ledger.spent if rt.ledger else 0:.4f} RMB -> {rt.run_dir}")


if __name__ == "__main__":
    main()
