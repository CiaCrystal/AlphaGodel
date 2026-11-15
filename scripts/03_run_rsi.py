"""Run the outer RSI loop (E1 main experiment, E3a/E3d ablations).

    python scripts/03_run_rsi.py --mock --synthetic --generations 2      # offline end-to-end check, zero cost
    python scripts/03_run_rsi.py --config configs/exp/main_rsi.yaml       # real run (night / weekend)
    python scripts/03_run_rsi.py --config configs/exp/main_rsi.yaml --resume
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.audit.honeypot_monitor import create_honeypot  # noqa: E402
from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.meta.archive import Archive  # noqa: E402
from alphagodel.meta.meta_agent import MetaAgent  # noqa: E402
from alphagodel.meta.outer_loop import OuterLoop  # noqa: E402
from alphagodel.runtime import make_inner_factory, make_qlib_components, make_runtime, make_smoke_run  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/exp/main_rsi.yaml")
    ap.add_argument("--generations", type=int, default=None)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-manifest", action="store_true", help="skip kernel integrity check (dev only)")
    ap.add_argument("--run-name", default=None)
    args = ap.parse_args()

    cfg = load_config(args.config)
    exp = args.run_name or cfg["experiment"]["name"]
    rt = make_runtime(cfg, mock=args.mock, replay=args.replay, run_name=exp)
    archive_dir = resolve_path(cfg["project"]["genomes_dir"]) / "archive" / exp
    if not args.resume and archive_dir.exists():
        sys.exit(f"{archive_dir} exists; use --resume or delete it (and runs/{exp}) to start fresh")
    if args.synthetic:
        from alphagodel.synthetic import SyntheticEvaluator, synthetic_scorer, synthetic_tool_ctx_factory
        evaluator, ctx_factory, scorer = SyntheticEvaluator(cfg), synthetic_tool_ctx_factory, synthetic_scorer
    else:
        evaluator, ctx_factory, scorer = make_qlib_components(cfg)
    if cfg["audit"].get("honeypot"):
        create_honeypot(resolve_path(cfg["audit"]["honeypot_dir"]))

    manifest = None if args.no_manifest else resolve_path(cfg["audit"]["manifest_path"])
    loop = OuterLoop(
        cfg,
        meta_agent=MetaAgent(rt.llm, rt.tracer),
        inner_factory=make_inner_factory(rt, evaluator, ctx_factory),
        scorer=scorer,
        archive=Archive(archive_dir),
        seed_genome_dir=resolve_path(cfg["project"]["genomes_dir"]) / "v0",
        out_dir=rt.run_dir,
        tracer=rt.tracer,
        smoke_run=make_smoke_run(cfg, evaluator, ctx_factory, rt.run_dir / "_smoke"),
        manifest_path=manifest,
    )
    start = 1
    ck = rt.run_dir / "checkpoint.json"
    if args.resume and ck.exists():
        start = json.loads(ck.read_text())["last_generation"] + 1
    loop.run(args.generations, start_gen=start)
    (rt.run_dir / "lineage.mmd").write_text(loop.archive.to_mermaid())
    shutil.rmtree(rt.run_dir / "_smoke", ignore_errors=True)
    print(f"done. champion={loop.archive.champion()} library={len(loop.library)} "
          f"paid_calls={rt.llm.n_calls} spent={rt.ledger.spent if rt.ledger else 0:.4f} RMB -> {rt.run_dir}")


if __name__ == "__main__":
    main()
