"""Build a portfolio on Factor-Valid and optionally evaluate the fixed order on Meta-Valid."""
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
from alphagodel.core.evaluator import daily_ic, factor_autocorr, ic_summary, preprocess, top_k_long_excess, top_k_summary
from alphagodel.core.integrity import sha256_file
from alphagodel.core.tracelog import write_json_atomic
from alphagodel.library import FactorLibrary
from alphagodel.playbook import Playbook
from alphagodel.runtime import make_runtime, preflight_integrity, prepare_run_dir, write_run_manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-run", required=True, help="run containing a finalized library and manifest")
    ap.add_argument("--method", required=True, help="output method label, e.g. E1, B2 or B3")
    ap.add_argument("--run-name", required=True, help="isolated output directory, e.g. exp_e1/portfolio")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--cache-source")
    ap.add_argument("--eval-meta-valid", action="store_true",
                    help="also evaluate the frozen Factor-Valid portfolio_order.json on meta_valid (GATE access; never touches final_test)")
    args = ap.parse_args()

    source = resolve_path(args.source_run)
    recorded = json.loads((source / "run_manifest.json").read_text(encoding="utf-8"))
    cfg = recorded["config_resolved"]
    cfg["experiment"] = {
        "name": f"{args.method.lower()}_portfolio", "budget_key": "final",
        "task_key": f"{args.method.lower()}_portfolio",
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
    seed_genome_name = str(cfg.get("outer", {}).get("seed_genome") or cfg.get("project", {}).get("seed_genome") or "v0")
    write_run_manifest(run_dir, cfg, resolve_path(cfg["project"]["genomes_dir"]) / seed_genome_name, library, Playbook(),
                       mode="factor_valid_portfolio", mock=args.mock, replay=args.replay, manifest_path=manifest,
                       invocation=invocation, resume=args.resume)

    data = DataAccess(cfg, AccessLevel.INNER)
    if library.entries:
        ms = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))
        topk_default = int(cfg.get("backtest", {}).get("topk", 50))
        top50_ann_map: dict[str, float] = {}
        if args.eval_meta_valid:
            y_va = data.label("factor_valid")
            raw_va = data.load(library.expressions(), "factor_valid")
            for fid in library.entries:
                fv_s = preprocess(raw_va[fid], cfg)
                ex_s = top_k_long_excess(fv_s, y_va, k=topk_default, min_stocks=ms)
                top50_ann_map[fid] = round(float(top_k_summary(ex_s)["ann_excess"]), 4)
        library_stats = [
            {
                "fid": fid,
                "mechanism": e.card.mechanism,
                "expression": e.card.expression,
                "rank_ic_train": round(e.report.rank_ic_train, 4),
                "rank_ic_valid": round(e.report.rank_ic_valid, 4),
                "rank_icir_valid": round(e.report.rank_icir_valid, 4),
                **(
                    {
                        "autocorr_1d": round(e.report.autocorr_1d, 4),
                        "top50_long_excess_ann_valid": top50_ann_map.get(fid),
                    }
                    if args.eval_meta_valid
                    else {}
                ),
            }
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
    if args.eval_meta_valid:
        ms = int(cfg.get("evaluator", {}).get("min_stocks_per_day", 30))
        y_fv = data.label("factor_valid")
        fv_ic = ic_summary(daily_ic(result.signal, y_fv, "spearman", ms)) if (
            not result.no_trade and result.signal is not None and not result.signal.empty
        ) else {"mean": None, "std": None, "ir": None, "n": 0}
        fv_top50 = top_k_summary(top_k_long_excess(result.signal, y_fv, k=order.topk, min_stocks=ms)) if (
            not result.no_trade and result.signal is not None and not result.signal.empty
        ) else {"mean_daily": None, "ann_excess": None, "ir": None, "hit_rate": None, "n": 0}
        fv_ac = float(factor_autocorr(result.signal)) if (
            not result.no_trade and result.signal is not None and not result.signal.empty
        ) else None
        gate_data = DataAccess(cfg, AccessLevel.GATE)
        mv_res = execute_portfolio_order(order, library.expressions(), cfg, data=gate_data, eval_segment="meta_valid")
        mv_rep = mv_res.report
        mv_rep.to_csv(run_dir / "nav_meta_valid.csv")
        y_mv = gate_data.label("meta_valid")
        mv_ic = ic_summary(daily_ic(mv_res.signal, y_mv, "spearman", ms)) if (
            not mv_res.no_trade and mv_res.signal is not None and not mv_res.signal.empty
        ) else {"mean": None, "std": None, "ir": None, "n": 0}
        mv_top50 = top_k_summary(top_k_long_excess(mv_res.signal, y_mv, k=order.topk, min_stocks=ms)) if (
            not mv_res.no_trade and mv_res.signal is not None and not mv_res.signal.empty
        ) else {"mean_daily": None, "ann_excess": None, "ir": None, "hit_rate": None, "n": 0}
        mv_ac = float(factor_autocorr(mv_res.signal)) if (
            not mv_res.no_trade and mv_res.signal is not None and not mv_res.signal.empty
        ) else None
        mv_summary = {
            "method": args.method,
            "library_size": len(library),
            "used_factors": len(order.factors),
            "no_trade": mv_res.no_trade,
            "combiner": order.combiner,
            "topk": order.topk,
            "n_drop": order.n_drop,
            "factor_valid_composite_rank_ic": fv_ic,
            "factor_valid_top_k_long_excess": fv_top50,
            "factor_valid_signal_autocorr_1d": fv_ac,
            "meta_valid": {
                "segment": "meta_valid",
                "access_level": "GATE",
                "n_days": len(mv_rep),
                "start": str(mv_rep.index[0].date()),
                "end": str(mv_rep.index[-1].date()),
                "composite_rank_ic": mv_ic,
                "top_k_long_excess": mv_top50,
                "signal_autocorr_1d": mv_ac,
                "metrics": mv_res.metrics,
                "factor_weights": mv_res.factor_weights,
                "terminal_nav": {col: float(mv_rep[col].iloc[-1]) for col in ("strategy_nav", "bench_nav", "excess_nav")},
            },
        }
        write_json_atomic(run_dir / "meta_valid_result.json", mv_summary)
        print("META_VALID_EVAL:", json.dumps(mv_summary, ensure_ascii=False))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
