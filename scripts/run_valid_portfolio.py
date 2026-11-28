"""P2/P5, W2: obtain a final portfolio order and execute it solely on Factor-Valid."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.portfolio_manager import PortfolioManager, validate_order
from alphagodel.config import resolve_path
from alphagodel.core.backtest import execute_portfolio_order
from alphagodel.core.data import AccessLevel, DataAccess
from alphagodel.core.integrity import sha256_file
from alphagodel.core.tracelog import write_json_atomic
from alphagodel.library import FactorLibrary
from alphagodel.playbook import Playbook
from alphagodel.runtime import make_runtime, preflight_integrity, prepare_run_dir, write_run_manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-run", required=True, help="run containing a finalized library and manifest")
    ap.add_argument("--method", required=True, help="output method label, e.g. E1, B2 or B3")
    ap.add_argument("--run-name", required=True, help="isolated output directory, e.g. w2_e1/portfolio")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--cache-source")
    args = ap.parse_args()

    source = resolve_path(args.source_run)
    recorded = json.loads((source / "run_manifest.json").read_text(encoding="utf-8"))
    cfg = recorded["config_resolved"]
    cfg["experiment"] = {
        "name": f"{args.method.lower()}_portfolio", "budget_key": "final",
        "task_key": f"w2_{args.method.lower()}_portfolio",
    }
    cfg["budget"].pop("task_subcap_rmb", None)
    manifest = preflight_integrity(cfg)
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / args.run_name
    prepare_run_dir(run_dir, resume=args.resume, cache_source=args.cache_source)
    lib_file = source / "library.json"
    if not lib_file.is_file():
        raise FileNotFoundError(lib_file)
    library = FactorLibrary.load(lib_file)
    rt = make_runtime(cfg, mock=args.mock, replay=args.replay, run_name=args.run_name)
    invocation = {"method": args.method, "source_run": args.source_run, "source_library_sha256": sha256_file(lib_file)}
    write_run_manifest(run_dir, cfg, resolve_path(cfg["project"]["genomes_dir"]) / "v0", library, Playbook(),
                       mode="factor_valid_portfolio", mock=args.mock, replay=args.replay, manifest_path=manifest,
                       invocation=invocation, resume=args.resume)

    data = DataAccess(cfg, AccessLevel.INNER)
    if library.entries:
        library_stats = [
            {"fid": fid, "mechanism": e.card.mechanism, "expression": e.card.expression,
             "rank_ic_train": round(e.report.rank_ic_train, 4), "rank_ic_valid": round(e.report.rank_ic_valid, 4),
             "rank_icir_valid": round(e.report.rank_icir_valid, 4)}
            for fid, e in library.entries.items()
        ]
        order = PortfolioManager(rt.llm, rt.tracer).decide(
            library_stats, f"{cfg['experiment']['name']}/decision", require_executable=True,
        )
    else:
        order = validate_order({}, [])
        rt.tracer.log("empty_library_cash_order", method=args.method)
    write_json_atomic(run_dir / "portfolio_order.json", order.to_dict())
    result = execute_portfolio_order(order, library.expressions(), cfg, data=data, eval_segment="factor_valid")
    report = result.report
    report.to_csv(run_dir / "nav_factor_valid.csv")
    summary = {
        "method": args.method, "segment": "factor_valid", "access_level": "INNER",
        "n_days": len(report), "start": str(report.index[0].date()), "end": str(report.index[-1].date()),
        "library_size": len(library), "used_factors": len(order.factors), "no_trade": result.no_trade,
        "combiner": order.combiner, "metrics": result.metrics, "factor_weights": result.factor_weights,
        "terminal_nav": {col: float(report[col].iloc[-1]) for col in ("strategy_nav", "bench_nav", "excess_nav")},
        "paid_calls": rt.ledger.task_calls if rt.ledger else 0,
        "spent_rmb": rt.ledger.task_spent if rt.ledger else 0.0,
    }
    write_json_atomic(run_dir / "portfolio_result.json", summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
