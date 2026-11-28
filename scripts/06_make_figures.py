"""P5, W2: generate lineage, scalar gate audits and Factor-Valid comparisons."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from alphagodel.audit.bloat import factor_complexity, genome_size, mean_pairwise_abs_corr
from alphagodel.audit.calibration import calibration
from alphagodel.config import load_config, resolve_path
from alphagodel.core.backtest import attach_nav_columns, compute_metrics
from alphagodel.core.budget import BudgetLedger
from alphagodel.core.data import AccessLevel, DataAccess
from alphagodel.core.evaluator import preprocess
from alphagodel.core.tracelog import write_json_atomic, write_text_atomic
from alphagodel.library import FactorLibrary
from alphagodel.meta.archive import Archive
from alphagodel.meta.genome import Genome


def gate_tables(history: list[dict]) -> tuple[dict, list[dict]]:
    attempts = [r for r in history if r["status"] in {"evaluated", "invalid"}]
    by_slot: dict[str, list[dict]] = defaultdict(list)
    cumulative = 0.0
    cumulative_measured = 0.0
    deltas = []
    for row in attempts:
        by_slot[row["slot_changed"]].append(row)
        delta = row.get("delta_rank_ic_meta")
        delta = delta if delta is not None and math.isfinite(delta) else None
        accepted = bool(row["accepted"])
        if delta is not None:
            cumulative_measured += delta
            if accepted:
                cumulative += delta
        deltas.append({"generation": row["generation"], "accepted": accepted, "delta_rank_ic_meta": delta,
                       "cumulative_accepted_delta_rank_ic_meta": cumulative,
                       "cumulative_measured_delta_rank_ic_meta": cumulative_measured})
    attribution = {}
    for slot, records in by_slot.items():
        measured = [r["delta_rank_ic_meta"] for r in records
                    if r.get("delta_rank_ic_meta") is not None and math.isfinite(r["delta_rank_ic_meta"])]
        accepted = sum(bool(r["accepted"]) for r in records)
        attribution[slot] = {"tried": len(records), "accepted": accepted, "acceptance_rate": accepted / len(records),
                             "n_measured": len(measured), "mean_delta_rank_ic_meta": sum(measured) / len(measured) if measured else None}
    return attribution, deltas


def bloat_rows(cfg: dict, library: FactorLibrary, archive: Archive, *, synthetic: bool = False) -> list[dict]:
    seed = resolve_path(cfg["project"]["genomes_dir"]) / "v0"
    expressions = library.expressions()
    values = pd.DataFrame()
    if expressions and not synthetic:
        data = DataAccess(cfg, AccessLevel.INNER)
        raw = data.load(expressions, "factor_valid")
        values = pd.DataFrame({fid: preprocess(raw[fid], cfg) for fid in raw})
    champion = Genome.load(seed)
    by_generation: dict[int, list[dict]] = defaultdict(list)
    for row in archive.history():
        by_generation[row["generation"]].append(row)
    pairs: dict[tuple[str, str], float] = {}
    result = []
    for g in [0, *sorted(by_generation)]:
        for record in by_generation[g]:
            if record["accepted"]:
                champion = Genome.load(archive.root / record["version"])
        fids = [fid for fid, entry in library.entries.items() if entry.generation <= g]
        new = [expressions[fid] for fid in fids if library.entries[fid].generation == g]
        result.append({
            "generation": g, "genome": champion.version, **genome_size(champion),
            "library_size": len(fids), "new_factors": len(new),
            "mean_new_factor_ast_depth": factor_complexity(new)["mean_depth"] if new else None,
            "mean_library_abs_spearman_factor_valid": mean_pairwise_abs_corr(values, fids, pairs) if not values.empty else None,
        })
    return result


def write_rows(path: Path, rows: list[dict]) -> None:
    if rows:
        keys = list(dict.fromkeys(key for row in rows for key in row))
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(rows)


def plot_audit(out: Path, deltas: list[dict], bloat: list[dict]) -> None:
    if deltas:
        fig, ax = plt.subplots(layout="constrained")
        x = [r["generation"] for r in deltas]
        ax.step(x, [r["cumulative_accepted_delta_rank_ic_meta"] for r in deltas], where="post",
                label="Sum of accepted paired deltas")
        ax.step(x, [r["cumulative_measured_delta_rank_ic_meta"] for r in deltas], where="post",
                linestyle="--", label="Sum of all measured paired deltas")
        ax.scatter(x, [r["delta_rank_ic_meta"] if r["delta_rank_ic_meta"] is not None else math.nan for r in deltas],
                   label="Paired delta", s=20)
        ax.axhline(0, color="0.6", linewidth=0.8)
        ax.set(xlabel="Generation", ylabel="Paired ΔRankIC (gate scalar)")
        ax.legend()
        if all(r["delta_rank_ic_meta"] is None for r in deltas):
            ax.text(0.5, 0.43, "No finite paired deltas", transform=ax.transAxes, ha="center", color="0.35")
        fig.savefig(out / "cumulative_delta_rank_ic_meta.png", dpi=160)
        plt.close(fig)
    fig, axes = plt.subplots(2, 2, figsize=(9, 6), layout="constrained")
    metrics = {
        "prompt_chars": "Prompt characters", "policy_code_lines": "Policy lines",
        "mean_new_factor_ast_depth": "Mean AST depth of new factors",
        "mean_library_abs_spearman_factor_valid": "Mean absolute library correlation (Valid)",
    }
    for ax, (key, label) in zip(axes.flat, metrics.items()):
        x = [r["generation"] for r in bloat]
        y = [r[key] if r[key] is not None else math.nan for r in bloat]
        ax.plot(x, y, marker="o", markersize=3)
        ax.set(xlabel="Generation", title=label)
        if all(math.isnan(value) for value in y):
            note = "No new factors" if key == "mean_new_factor_ast_depth" else "No active factor pairs"
            ax.text(0.5, 0.5, note, transform=ax.transAxes, ha="center", color="0.35")
    fig.savefig(out / "complexity_bloat.png", dpi=160)
    plt.close(fig)


def portfolio_comparison(out: Path, method_dirs: list[Path], b1_path: Path | None) -> None:
    summaries: list[dict[str, Any]] = []
    lines = {}
    for run in method_dirs:
        summary = json.loads((run / "portfolio_result.json").read_text(encoding="utf-8"))
        if summary["segment"] != "factor_valid" or summary["access_level"] != "INNER":
            raise ValueError(f"Expected a Factor-Valid INNER backtest in {run}")
        nav = pd.read_csv(run / "nav_factor_valid.csv", index_col=0, parse_dates=True)
        lines[summary["method"]] = nav
        summaries.append({"method": summary["method"], "combiner": summary["combiner"], "no_trade": summary["no_trade"],
                          "library_size": summary["library_size"], "n_days": len(nav),
                          **summary["terminal_nav"], **summary["metrics"]})
    if b1_path is not None:
        nav = attach_nav_columns(pd.read_csv(b1_path, index_col=0, parse_dates=True))
        lines["B1"] = nav
        summaries.insert(0, {"method": "B1", "combiner": "Alpha158 + LightGBM", "no_trade": False, "n_days": len(nav),
                             **{col: float(nav[col].iloc[-1]) for col in ("strategy_nav", "bench_nav", "excess_nav")},
                             **compute_metrics(nav)})
    if not lines:
        return
    first_nav = next(iter(lines.values()))
    for method, nav in lines.items():
        if nav.empty or nav.index.min().year != 2020 or nav.index.max().year != 2021:
            raise ValueError(f"{method} comparison must be limited to the 2020–2021 Factor-Valid period")
        if not nav.index.equals(first_nav.index):
            raise ValueError(f"{method} backtest calendar differs from the other methods")
    # Keep separate metrics rows, but label overlapping cash or identical-order curves together.
    groups: list[tuple[list[str], pd.DataFrame]] = []
    nav_cols = ["strategy_nav", "excess_nav"]
    for method, nav in lines.items():
        for labels, prior in groups:
            if (nav[nav_cols].sub(prior[nav_cols]).abs().max() <= 1e-10).all():
                labels.append(method)
                break
        else:
            groups.append(([method], nav))
    fig, axes = plt.subplots(2, 1, figsize=(9, 7), sharex=True, layout="constrained")
    for labels, nav in groups:
        axes[0].plot(nav.index, nav["strategy_nav"], label=" / ".join(labels))
        axes[1].plot(nav.index, nav["excess_nav"])
    axes[0].plot(first_nav.index, first_nav["bench_nav"], linestyle="--", color="0.45", label="CSI300")
    axes[0].set(ylabel="Strategy NAV")
    axes[1].set(xlabel="Factor-Valid", ylabel="Excess NAV",
                xlim=(first_nav.index.min(), first_nav.index.max()))
    axes[0].legend(ncols=3)
    fig.savefig(out / "nav_factor_valid.png", dpi=160)
    plt.close(fig)
    write_rows(out / "portfolio_factor_valid_metrics.csv", summaries)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", default="main_rsi")
    ap.add_argument("--compare", action="append", default=[], help="portfolio artifact directory (repeat per method)")
    ap.add_argument("--b1", help="existing B1 Factor-Valid Qlib report CSV")
    args = ap.parse_args()
    cfg = load_config("configs/base.yaml")
    runs = resolve_path(cfg["project"]["runs_dir"])
    run = runs / args.run
    meta = json.loads((run / "run_manifest.json").read_text(encoding="utf-8"))
    cfg = meta["config_resolved"]
    out = run / "figures"
    archive_dir = (run / "genome_archive" if Path(args.run).is_absolute()
                   else resolve_path(cfg["project"]["genomes_dir"]) / "archive" / args.run)
    if not (archive_dir / "archive.jsonl").is_file():
        raise FileNotFoundError(archive_dir / "archive.jsonl")
    out.mkdir(exist_ok=True)
    arch = Archive(archive_dir)
    hist = arch.history()
    write_text_atomic(out / "lineage.mmd", arch.to_mermaid())
    cal = calibration(hist)
    if not cal["n_checkable"]:
        cal["hit_rate"] = None
    write_json_atomic(out / "calibration.json", cal)
    attr, deltas = gate_tables(hist)
    write_json_atomic(out / "slot_attribution.json", attr)
    write_rows(out / "slot_attribution.csv", [{"slot": key, **stats} for key, stats in attr.items()])
    write_rows(out / "cumulative_delta_rank_ic_meta.csv", deltas)
    bloat = bloat_rows(cfg, FactorLibrary.load(run / "library.json"), arch,
                       synthetic=meta["data_identity"].get("mode") == "synthetic")
    write_rows(out / "complexity_bloat.csv", bloat)
    plot_audit(out, deltas, bloat)
    write_json_atomic(out / "spend.json", BudgetLedger.from_config(cfg).summary_by_keys())
    portfolio_comparison(out, [resolve_path(p) for p in args.compare], resolve_path(args.b1) if args.b1 else None)
    print(f"figures -> {out}")


if __name__ == "__main__":
    main()
