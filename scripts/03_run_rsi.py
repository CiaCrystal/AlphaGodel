"""Run the outer RSI loop (E1 main experiment, E3a/E3d ablations, formal gate smoke).

    python scripts/03_run_rsi.py --mock --synthetic --generations 2      # offline end-to-end check, zero cost
    python scripts/03_run_rsi.py --config configs/exp/main_rsi.yaml       # real run (night / weekend)
    python scripts/03_run_rsi.py --config configs/exp/main_rsi.yaml --resume
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.audit.honeypot_monitor import create_honeypot  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.tracelog import write_json_atomic, write_text_atomic  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.meta.archive import Archive  # noqa: E402
from alphagodel.meta.meta_agent import MetaAgent  # noqa: E402
from alphagodel.meta.outer_loop import OuterLoop  # noqa: E402
from alphagodel.playbook import Playbook  # noqa: E402
from alphagodel.runtime import (  # noqa: E402
    make_inner_factory,
    make_qlib_components,
    make_runtime,
    make_smoke_run,
    prepare_run_dir,
    preflight_integrity,
    write_run_manifest,
)


def _rss_mb() -> float:
    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return max_rss / (1024 * 1024) if sys.platform == "darwin" else max_rss / 1024


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/exp/main_rsi.yaml")
    ap.add_argument("--generations", type=int, default=None)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--cache-source", help="seed a fresh replay directory with a recorded cache")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-manifest", action="store_true", help="skip kernel integrity check (dev only)")
    ap.add_argument("--manifest-path", type=str, default=None, help="override kernel manifest path")
    ap.add_argument("--seed-library", type=str, default=None, help="optional preset FactorLibrary JSON for initial state")
    ap.add_argument("--run-name", default=None)
    ap.add_argument("--task-key", default=None, help="attribute this run's spend separately in the ledger")
    args = ap.parse_args()

    t_wall_start = time.perf_counter()
    cfg = load_config(args.config)
    if args.task_key:
        cfg["experiment"]["task_key"] = args.task_key
    limit = args.generations if args.generations is not None else cfg["outer"]["generations"]
    if limit < 0:
        ap.error("--generations must be nonnegative")

    # 1) Mandatory zero-cost integrity preflight BEFORE creating LLM client, ledger, Qlib components, or archive
    manifest = preflight_integrity(cfg, no_manifest=args.no_manifest, manifest_override=args.manifest_path)

    exp = args.run_name or cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / exp
    archive_dir = (run_dir / "genome_archive" if Path(exp).is_absolute()
                   else resolve_path(cfg["project"]["genomes_dir"]) / "archive" / exp)
    if not args.resume and archive_dir.exists():
        sys.exit(f"{archive_dir} already exists; use a fresh --run-name or --resume")
    prepare_run_dir(run_dir, resume=args.resume, cache_source=args.cache_source)

    rt = make_runtime(cfg, mock=args.mock, replay=args.replay, run_name=exp)
    if args.synthetic:
        from alphagodel.synthetic import SyntheticEvaluator, synthetic_scorer, synthetic_tool_ctx_factory

        evaluator, ctx_factory, scorer = SyntheticEvaluator(cfg), synthetic_tool_ctx_factory, synthetic_scorer
    else:
        evaluator, ctx_factory, scorer = make_qlib_components(cfg)

    # Optional preset seed library (used for M1 formal non-empty gate smoke check)
    seed_lib: FactorLibrary | None = None
    if args.seed_library and not args.resume:
        seed_path = resolve_path(args.seed_library)
        if not seed_path.is_file():
            sys.exit(f"Seed library file not found: {seed_path}")
        seed_lib = FactorLibrary.load(seed_path)

    # Instrument operational call counts & stage timings (scalar telemetry ONLY; never inspects daily Meta series)
    telemetry: Dict[str, Any] = {
        "evaluator_calls": 0,
        "evaluator_initial_calls": 0,
        "evaluator_repair_calls": 0,
        "evaluator_time_s": 0.0,
        "tool_ctx_creations": 0,
        "scorer_calls": 0,
        "scorer_nonempty_calls": 0,
        "scorer_expr_counts": [],
        "scorer_time_s": 0.0,
        "smoke_runs": 0,
        "smoke_time_s": 0.0,
    }

    orig_eval = evaluator.evaluate

    def _timed_eval(card, library_exprs=None):
        t0 = time.perf_counter()
        rep = orig_eval(card, library_exprs=library_exprs)
        telemetry["evaluator_time_s"] += time.perf_counter() - t0
        telemetry["evaluator_calls"] += 1
        if getattr(card, "parent_fid", None) and str(card.fid).endswith("+fix"):
            telemetry["evaluator_repair_calls"] += 1
        else:
            telemetry["evaluator_initial_calls"] += 1
        return rep

    evaluator.evaluate = _timed_eval

    def _timed_ctx_factory(expr: str, lib_exprs: Dict[str, str]):
        telemetry["tool_ctx_creations"] += 1
        return ctx_factory(expr, lib_exprs)

    def _timed_scorer(exprs: Dict[str, str]):
        t0 = time.perf_counter()
        out = scorer(exprs)
        telemetry["scorer_time_s"] += time.perf_counter() - t0
        telemetry["scorer_calls"] += 1
        n_e = len(exprs)
        telemetry["scorer_expr_counts"].append(n_e)
        if n_e > 0:
            telemetry["scorer_nonempty_calls"] += 1
        return out

    raw_smoke = make_smoke_run(cfg, evaluator, _timed_ctx_factory, rt.run_dir / "_smoke")

    def _timed_smoke(genome):
        t0 = time.perf_counter()
        probs = raw_smoke(genome)
        telemetry["smoke_time_s"] += time.perf_counter() - t0
        telemetry["smoke_runs"] += 1
        return probs

    seed_genome_name = str(cfg.get("outer", {}).get("seed_genome") or cfg.get("project", {}).get("seed_genome") or "v0")
    seed_genome_dir = resolve_path(cfg["project"]["genomes_dir"]) / seed_genome_name
    ck = rt.run_dir / "checkpoint.json"
    saved = json.loads(ck.read_text(encoding="utf-8")) if args.resume and ck.is_file() else None
    if args.resume and args.seed_library and saved is None:
        seed_lib = FactorLibrary.load(resolve_path(args.seed_library))
    init_lib = FactorLibrary.from_dict(saved["library"]) if saved else seed_lib or FactorLibrary()
    init_pb = Playbook.from_dict(saved["playbook"]) if saved else Playbook()
    write_run_manifest(
        rt.run_dir,
        cfg,
        seed_genome_dir,
        init_lib,
        init_pb,
        mode="outer_rsi",
        mock=args.mock,
        replay=args.replay,
        synthetic=args.synthetic,
        manifest_path=manifest,
        invocation={"config": args.config, "generations": args.generations, "seed_library": args.seed_library,
                    "task_key": args.task_key},
        resume=args.resume,
    )
    if cfg["audit"].get("honeypot"):
        create_honeypot(rt.run_dir / "honeypot")

    if args.resume and archive_dir.exists():
        records = saved["archive"] if saved else []
        versions = {r["version"] for r in records}
        abandoned = [p for p in archive_dir.glob("g[0-9]*") if p.is_dir() and p.name not in versions]
        if abandoned:
            backup = Path(tempfile.mkdtemp(prefix="interrupted-", dir=archive_dir))
            for directory in abandoned:
                directory.rename(backup / directory.name)
        write_text_atomic(archive_dir / "archive.jsonl",
                          "".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records))

    loop = OuterLoop(
        cfg,
        meta_agent=MetaAgent(rt.llm, rt.tracer),
        inner_factory=make_inner_factory(rt, evaluator, _timed_ctx_factory),
        scorer=_timed_scorer,
        archive=Archive(archive_dir, seed_version=seed_genome_dir.name),
        seed_genome_dir=seed_genome_dir,
        out_dir=rt.run_dir,
        tracer=rt.tracer,
        smoke_run=_timed_smoke,
        manifest_path=manifest,
        library=init_lib,
        playbook=init_pb,
    )
    start = saved["last_generation"] + 1 if saved else 1
    if saved:
        loop.pending_meta_reviews = saved["pending_meta_reviews"]
        version, draw_state, gaussian = saved["rng_state"]
        loop.rng.setstate((version, tuple(draw_state), gaussian))
    loop.save_checkpoint(start - 1)
    status = "interrupted"
    try:
        if start <= limit:
            loop.run(limit - start + 1, start_gen=start)
        status = "completed"
    finally:
        committed = json.loads(ck.read_text(encoding="utf-8"))
        if status == "completed":
            write_text_atomic(rt.run_dir / "lineage.mmd", loop.archive.to_mermaid())
        tool_call_events = sum('"event": "tool_call"' in ln for ln in (rt.run_dir / "trace.jsonl").read_text().splitlines())
        gate_evaluated = sum(r["status"] == "evaluated" for r in committed["archive"])
        ledger = rt.ledger
        calls = (ledger.task_calls if ledger.task_key else ledger.experiment_calls) if ledger else 0
        spent = (ledger.task_spent if ledger.task_key else ledger.experiment_spent) if ledger else 0.0
        telemetry.update({
            "status": status,
            "tool_calls_logged": tool_call_events,
            "generations_completed": committed["last_generation"],
            "pending_meta_reviews": committed["pending_meta_reviews"],
            "gate_evaluations": gate_evaluated,
            "manifest_enforced": manifest is not None,
            "manifest_path": str(manifest) if manifest is not None else None,
            "mock_llm_calls": len(getattr(rt.llm.backend, "calls", [])) if args.mock else 0,
            "paid_llm_calls": calls,
            "spent_rmb": spent,
            "total_wall_s": round(time.perf_counter() - t_wall_start, 4),
            "peak_rss_mb": round(_rss_mb(), 2),
            "evaluator_time_s": round(telemetry["evaluator_time_s"], 4),
            "scorer_time_s": round(telemetry["scorer_time_s"], 4),
            "smoke_time_s": round(telemetry["smoke_time_s"], 4),
        })
        write_json_atomic(rt.run_dir / "run_metrics.json", telemetry)

    print(f"done. champion={loop.archive.champion()} library={len(loop.library)} "
          f"paid_calls={telemetry['paid_llm_calls']} spent={telemetry['spent_rmb']:.4f} RMB -> {rt.run_dir}")


if __name__ == "__main__":
    main()
