"""Run a fixed genome for baseline research, ablations or local cache replay.

    python scripts/02_run_inner.py --mock --synthetic --rounds 3            # offline, zero cost
    python scripts/02_run_inner.py --config configs/exp/baseline_fixed_v0.yaml
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.portfolio_manager import PortfolioManager  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.budget import BudgetAttributionError, BudgetExceeded  # noqa: E402
from alphagodel.core.tracelog import write_json_atomic  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402
from alphagodel.meta.stats import summarize_rounds  # noqa: E402
from alphagodel.playbook import Playbook  # noqa: E402
from alphagodel.runtime import (  # noqa: E402
    make_inner_factory,
    make_qlib_components,
    make_runtime,
    prepare_run_dir,
    preflight_integrity,
    write_run_manifest,
)
from alphagodel.schemas import Diagnosis, InnerRunResult, RoundLog  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/exp/baseline_fixed_v0.yaml")
    ap.add_argument("--genome", default="genomes/v0")
    ap.add_argument("--rounds", type=int, default=None, help="default: experiment.total_rounds or inner.rounds_per_run")
    ap.add_argument("--mock", action="store_true", help="offline MockBackend LLM (zero cost)")
    ap.add_argument("--replay", action="store_true", help="read LLM responses from cache only")
    ap.add_argument("--resume", action="store_true", help="resume the last completed round using the recorded cache")
    ap.add_argument("--legacy-cache-v1", action="store_true", help="explicitly opt into v1 cache key lookup")
    ap.add_argument("--synthetic", action="store_true", help="synthetic evaluator/tools (no Qlib)")
    ap.add_argument("--run-name", default=None)
    ap.add_argument("--task-budget-rmb", type=float, default=None, help="Task sub-budget cap in RMB")
    ap.add_argument("--task-key", type=str, default=None, help="Task key for subcap tracking")
    ap.add_argument("--budget-key", type=str, default=None, help="Budget key in config (e.g. dev)")
    ap.add_argument("--call-portfolio-manager", action="store_true", help="Invoke PortfolioManager after inner loop")
    ap.add_argument("--cache-source", type=str, default=None, help="Path to pre-existing cache file to preload into run cache")
    ap.add_argument("--no-manifest", action="store_true", help="skip kernel integrity check (dev only)")
    ap.add_argument("--manifest-path", type=str, default=None, help="override kernel manifest path")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.budget_key:
        cfg.setdefault("experiment", {})["budget_key"] = args.budget_key
    if args.task_key:
        cfg.setdefault("experiment", {})["task_key"] = args.task_key
    if args.task_budget_rmb is not None:
        if not math.isfinite(args.task_budget_rmb) or args.task_budget_rmb <= 0:
            ap.error("--task-budget-rmb must be finite and positive")
        cfg.setdefault("budget", {})["task_subcap_rmb"] = args.task_budget_rmb
    if args.rounds is not None and args.rounds < 0:
        ap.error("--rounds must be nonnegative")

    # Upfront zero-cost kernel integrity preflight BEFORE creating backend/ledger or running inner loop
    manifest_path = preflight_integrity(cfg, no_manifest=args.no_manifest, manifest_override=args.manifest_path)

    exp_name = cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / (args.run_name or exp_name)
    prepare_run_dir(run_dir, resume=args.resume, cache_source=args.cache_source)
    if args.replay and not args.mock and (run_dir / "llm_cache.jsonl").exists():
        with (run_dir / "llm_cache.jsonl").open(encoding="utf-8") as f:
            first = next((line for line in f if line.strip()), None)
        args.mock = first is not None and json.loads(first).get("model") == "mock"

    rt = make_runtime(
        cfg,
        mock=args.mock,
        replay=args.replay,
        run_name=args.run_name,
        subcap_rmb=args.task_budget_rmb,
        task_key=args.task_key,
        legacy_cache_protocol=args.legacy_cache_v1,
    )

    if args.synthetic:
        from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory

        evaluator, ctx_factory = SyntheticEvaluator(cfg), synthetic_tool_ctx_factory
    else:
        evaluator, ctx_factory, _ = make_qlib_components(cfg)

    genome_dir = resolve_path(args.genome)
    genome = Genome.load(genome_dir)
    checkpoint = rt.run_dir / "checkpoint.json"
    state = json.loads(checkpoint.read_text(encoding="utf-8")) if args.resume and checkpoint.is_file() else {}
    library = FactorLibrary.from_dict(state.get("library", {}))
    playbook = Playbook.from_dict(state.get("playbook", {}))
    completed = state.get("rounds", [])
    invocation = {"config": args.config, "genome": args.genome, "rounds": args.rounds,
                  "task_budget_rmb": args.task_budget_rmb, "task_key": args.task_key,
                  "budget_key": args.budget_key, "call_portfolio_manager": args.call_portfolio_manager}
    write_run_manifest(
        rt.run_dir,
        cfg,
        genome_dir,
        library,
        playbook,
        mode="inner_only",
        mock=args.mock,
        replay=args.replay,
        synthetic=args.synthetic,
        legacy_cache_protocol=args.legacy_cache_v1,
        manifest_path=manifest_path,
        invocation=invocation,
        resume=args.resume,
    )

    rounds = args.rounds if args.rounds is not None else cfg["experiment"].get("total_rounds", cfg["inner"]["rounds_per_run"])
    inner = make_inner_factory(rt, evaluator, ctx_factory)(genome, playbook)
    inner.diagnoses = {fid: Diagnosis.from_dict(d) for fid, d in state.get("diagnoses", {}).items()}

    def on_round(log: RoundLog, current: FactorLibrary) -> None:
        nonlocal library
        library = current
        completed.append(log.to_dict())
        write_json_atomic(checkpoint, {
            "rounds": completed, "rounds_completed": len(completed), "library": library.to_dict(),
            "playbook": playbook.to_dict(), "diagnoses": {fid: d.to_dict() for fid, d in inner.diagnoses.items()},
        })

    status, reason = "interrupted", None
    try:
        if state.get("status") != "budget_exhausted":
            inner.run(library, rounds - len(completed), seed=cfg["project"]["seed"], tag=f"{exp_name}/inner",
                      round_offset=len(completed), prior_rounds=[RoundLog.from_dict(row) for row in completed],
                      on_round=on_round)
            status = "round_limit"
        else:
            status, reason = state["status"], state["reason"]
    except BudgetAttributionError:
        raise
    except BudgetExceeded as e:
        status, reason = "budget_exhausted", str(e)
        rt.tracer.log("budget_stop", rounds_completed=len(completed), reason=reason)
    finally:
        saved = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.is_file() else {
            "rounds": [], "rounds_completed": 0, "library": library.to_dict(), "playbook": {},
            "diagnoses": {},
        }
        saved.update(status=status, reason=reason)
        write_json_atomic(checkpoint, saved)
        library = FactorLibrary.from_dict(saved["library"])
        library.save(rt.run_dir / "library.json")
        Playbook.from_dict(saved["playbook"]).save(rt.run_dir / "playbook.json")
        entries = list(library.entries.values())
        stats = summarize_rounds(saved["rounds"], [entry.report.to_dict() for entry in entries])
        ledger = rt.ledger
        spent = (ledger.task_spent if ledger.task_key else ledger.experiment_spent) if ledger else 0.0
        calls = (ledger.task_calls if ledger.task_key else ledger.experiment_calls) if ledger else 0
        res = InnerRunResult(genome.version, [entry.card.to_dict() for entry in entries], saved["rounds"], spent, calls)
        write_json_atomic(rt.run_dir / "inner_result.json",
                          {"result": res.to_dict(), "stats": stats, "stop": {"status": status, "reason": reason}})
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
    print(f"completed={len(completed)} status={status} library={len(library)} paid_calls={rt.llm.n_calls}; "
          f"spent {spent_task:.4f} RMB (task) -> {rt.run_dir}")


if __name__ == "__main__":
    main()
