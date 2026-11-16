"""Run the inner loop alone with a fixed genome (B2/B3 baselines, E3b/E3c ablations, debugging).

    python scripts/02_run_inner.py --mock --synthetic --rounds 3            # offline, zero cost
    python scripts/02_run_inner.py --config configs/exp/baseline_fixed_v0.yaml
    python scripts/02_run_inner.py --config configs/exp/abl_no_debate.yaml --replay   # reproduce from cache
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.portfolio_manager import PortfolioManager  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.budget import BudgetLedger  # noqa: E402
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
    ap.add_argument("--task-budget-rmb", type=float, default=None, help="Task sub-budget cap in RMB (e.g. 1.00)")
    ap.add_argument("--task-key", type=str, default=None, help="Task key for subcap tracking (e.g. t02)")
    ap.add_argument("--budget-key", type=str, default=None, help="Budget key in config (e.g. dev)")
    ap.add_argument("--call-portfolio-manager", action="store_true", help="Invoke PortfolioManager after inner loop")
    ap.add_argument("--cache-source", type=str, default=None, help="Path to pre-existing cache file to preload into run cache")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.budget_key:
        cfg.setdefault("experiment", {})["budget_key"] = args.budget_key
    if args.task_key:
        cfg.setdefault("experiment", {})["task_key"] = args.task_key
    if args.task_budget_rmb is not None:
        cfg.setdefault("budget", {})["task_subcap_rmb"] = args.task_budget_rmb

    exp_name = cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / (args.run_name or exp_name)
    run_dir.mkdir(parents=True, exist_ok=True)
    if args.cache_source:
        src_cache = resolve_path(args.cache_source)
        dst_cache = run_dir / "llm_cache.jsonl"
        if src_cache.exists() and src_cache.resolve() != dst_cache.resolve():
            shutil.copyfile(src_cache, dst_cache)
        if args.replay and not args.mock and src_cache.exists():
            for line in src_cache.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        rec = json.loads(line)
                        if rec.get("model") == "mock":
                            args.mock = True
                        break
                    except Exception:
                        pass

    rt = make_runtime(cfg, mock=args.mock, replay=args.replay, run_name=args.run_name)
    if not (args.mock or args.replay):
        rt.ledger = BudgetLedger.from_config(
            cfg,
            subcap_rmb=args.task_budget_rmb,
            task_key=args.task_key,
        )
        rt.llm.ledger = rt.ledger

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

    if args.call_portfolio_manager:
        pm = PortfolioManager(rt.llm, rt.tracer)
        library_stats = [
            {
                "fid": e.card.fid,
                "mechanism": e.card.mechanism,
                "expression": e.card.expression,
                "rank_ic_train": round(e.report.rank_ic_train, 4),
                "rank_ic_valid": round(e.report.rank_ic_valid, 4),
                "rank_icir_valid": round(e.report.rank_icir_valid, 4),
            }
            for e in library.entries.values()
        ]
        pm_tag = f"{cfg['experiment']['name']}/portfolio_manager"
        order = pm.decide(library_stats, call_tag=pm_tag)
        order_path = rt.run_dir / "portfolio_order.json"
        order_path.write_text(json.dumps(order.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"portfolio order saved -> {order_path}: factors={order.factors}, combiner={order.combiner}, topk={order.topk}")

    spent_task = rt.ledger.task_spent if (rt.ledger and rt.ledger.task_key) else (rt.ledger.spent if rt.ledger else 0.0)
    print(f"admitted {len(admitted)} factors; library size {len(library)}; paid calls {rt.llm.n_calls}; "
          f"spent {spent_task:.4f} RMB (task) -> {rt.run_dir}")


if __name__ == "__main__":
    main()
