"""Render research lineage, audit figures and tables from saved evaluations."""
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
from matplotlib.ticker import MaxNLocator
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


def _seed_dir(cfg: dict) -> Path:
    """Use the same seed as the outer loop to avoid inserting a spurious archive root."""
    project = cfg["project"]
    name = cfg.get("outer", {}).get("seed_genome") or project.get("seed_genome") or "v0"
    return resolve_path(project["genomes_dir"]) / name


def bloat_rows(cfg: dict, library: FactorLibrary, archive: Archive, *, synthetic: bool = False) -> list[dict]:
    expressions = library.expressions()
    values = pd.DataFrame()
    if expressions and not synthetic:
        data = DataAccess(cfg, AccessLevel.INNER)
        raw = data.load(expressions, "factor_valid")
        values = pd.DataFrame({fid: preprocess(raw[fid], cfg) for fid in raw})
    champion = Genome.load(_seed_dir(cfg))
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


CANONICAL_METHOD_SLUGS: list[tuple[str, str]] = [
    ("b1", "B1"),
    ("ours_plus", "Ours+"),
    ("b2", "B2"),
    ("b3", "B3"),
    ("e1", "E1"),
    ("e3a", "E3a"),
    ("e3b", "E3b"),
    ("e3c", "E3c"),
    ("e3d", "E3d"),
]


def _resolve_cli_path(raw: str, *, must_exist: bool = False) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    if must_exist and p.exists():
        return p.resolve()
    return resolve_path(p)


def _resolve_pre_freeze_audit_dir(final_dir: Path, raw_arg: str | None) -> Path | None:
    if raw_arg is not None:
        cleaned = raw_arg.strip()
        if not cleaned or cleaned.lower() == "none":
            return None
        return _resolve_cli_path(cleaned, must_exist=True)
    repo_runs = resolve_path("runs").resolve()
    try:
        final_dir.resolve().relative_to(repo_runs)
    except ValueError:
        return None
    return repo_runs


def _read_csv_if_exists(path: Path) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _read_json_if_exists(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, str) and not val.strip():
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _fmt_float(val: Any, digits: int = 4) -> str:
    return f"{float(val):.{digits}f}" if _is_finite_number(val) else "N/A"


def _fmt_pct(val: Any, digits: int = 2) -> str:
    return f"{float(val) * 100:+.{digits}f}%" if _is_finite_number(val) else "N/A"


def _fmt_int(val: Any) -> str:
    return str(int(round(float(val)))) if _is_finite_number(val) else "N/A"


def plot_final_nav(final_dir: Path, out_dir: Path) -> Path:
    """Render 2-panel Final-Test strategy_nav and excess_nav comparison with CSI300 & Test-A/B boundary."""
    nav_dir = final_dir / "nav"
    lines: dict[str, pd.DataFrame] = {}
    seen_files: set[Path] = set()

    def _load_nav_csv(path: Path, label: str) -> None:
        df = pd.read_csv(path, index_col=0, parse_dates=True).sort_index()
        if not df.empty and not {"strategy_nav", "excess_nav", "bench_nav"}.issubset(df.columns):
            if {"return", "cost", "bench"}.issubset(df.columns):
                df = attach_nav_columns(df)
        if not df.empty:
            lines[label] = df
            seen_files.add(path.resolve())

    if nav_dir.is_dir():
        for slug, label in CANONICAL_METHOD_SLUGS:
            p = nav_dir / f"{slug}_final_test.csv"
            if p.is_file():
                _load_nav_csv(p, label)
        for p in sorted(nav_dir.glob("*_final_test.csv")):
            if p.resolve() in seen_files:
                continue
            if p.name.endswith(("_linear_icir_final_test.csv", "_lgbm_final_test.csv")):
                continue
            slug = p.stem[: -len("_final_test")]
            _load_nav_csv(p, slug)

    fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True, layout="constrained")
    if lines:
        groups: list[tuple[list[str], pd.DataFrame]] = []
        nav_cols = ["strategy_nav", "excess_nav"]
        for label, nav in lines.items():
            for labels, prior in groups:
                if nav.index.equals(prior.index) and (nav[nav_cols].sub(prior[nav_cols]).abs().max() <= 1e-10).all():
                    labels.append(label)
                    break
            else:
                groups.append(([label], nav))

        first_nav = next(iter(lines.values()))
        for labels, nav in groups:
            axes[0].plot(nav.index, nav["strategy_nav"], label=" / ".join(labels), linewidth=1.6)
            axes[1].plot(nav.index, nav["excess_nav"], linewidth=1.6)
        if "bench_nav" in first_nav.columns:
            axes[0].plot(first_nav.index, first_nav["bench_nav"], linestyle="--", color="0.45", label="CSI300", linewidth=1.4)
        axes[1].axhline(1.0, color="0.7", linestyle=":", linewidth=0.9)

        boundary = pd.Timestamp("2025-01-01")
        idx_min, idx_max = first_nav.index.min(), first_nav.index.max()
        if idx_min < boundary <= idx_max:
            for ax in axes:
                ax.axvline(boundary, color="0.3", linestyle="--", linewidth=1.1)
            axes[0].text(boundary, 0.98, " Test-B (2025-01+)", transform=axes[0].get_xaxis_transform(),
                         ha="left", va="top", fontsize=8.5, color="0.30")
            axes[0].text(boundary, 0.98, "Test-A (2024) ", transform=axes[0].get_xaxis_transform(),
                         ha="right", va="top", fontsize=8.5, color="0.30")

        axes[0].set(ylabel="Strategy NAV", title="Final-Test Cumulative & Excess NAV (CSI300)")
        axes[1].set(xlabel="Date", ylabel="Excess NAV", xlim=(idx_min, idx_max))
        axes[0].legend(ncols=3, frameon=True, fontsize=8.5)
    else:
        axes[0].set(ylabel="Strategy NAV", title="Final-Test Cumulative & Excess NAV (CSI300)")
        axes[1].set(xlabel="Date", ylabel="Excess NAV")
        axes[0].text(0.5, 0.5, "No Final-Test NAV files found", transform=axes[0].transAxes,
                     ha="center", va="center", color="0.35")

    out_path = out_dir / "nav_final_test.png"
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def _selection_gap_title(path: Path) -> str:
    stem = path.stem
    mapping = {
        "selection_gap_exp_e1": "E1 (With Gate)",
        "selection_gap_exp_e3a": "E3a (No Gate)",
        "selection_gap_exp_e3d": "E3d (No Recursion)",
    }
    return mapping.get(stem, stem.replace("selection_gap_", ""))


def plot_selection_gap(final_dir: Path, out_dir: Path) -> Path:
    """Render selection-gap RankIC curves across generations, handling empty libraries cleanly."""
    p_e1 = final_dir / "selection_gap_exp_e1.csv"
    p_e3a = final_dir / "selection_gap_exp_e3a.csv"
    if p_e1.is_file() and p_e3a.is_file():
        panels: list[tuple[str, Path | None]] = [("E1 (With Gate)", p_e1), ("E3a (No Gate)", p_e3a)]
    else:
        discovered = sorted(final_dir.glob("selection_gap_*.csv"))
        if discovered:
            panels = [(_selection_gap_title(p), p) for p in discovered]
        else:
            panels = [("E1 vs E3a Selection Gap", None)]

    n_panels = len(panels)
    fig, axes = plt.subplots(1, n_panels, figsize=(6.2 * n_panels, 4.5), squeeze=False, layout="constrained")
    ic_series = [
        ("rank_ic_factor_valid", "Factor-Valid"),
        ("rank_ic_meta_valid", "Meta-Valid"),
        ("rank_ic_test_a", "Test-A"),
    ]

    for ax, (title, csv_path) in zip(axes.flat, panels):
        df = _read_csv_if_exists(csv_path) if csv_path is not None else pd.DataFrame()
        if not df.empty:
            for col in ("generation", "n_factors", *(c for c, _ in ic_series)):
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")

        has_factors = (not df.empty) and ("n_factors" in df.columns) and bool((df["n_factors"].fillna(0) > 0).any())
        has_finite_ic = (not df.empty) and any(
            col in df.columns and bool(df[col].dropna().map(math.isfinite).any())
            for col, _ in ic_series
        )
        is_empty_library = df.empty or (not has_finite_ic) or ("n_factors" in df.columns and not has_factors)

        ax.axhline(0.0, color="0.6", linewidth=0.8)
        if is_empty_library:
            if not df.empty and "generation" in df.columns and not df["generation"].dropna().empty:
                gens = sorted({int(g) for g in df["generation"].dropna().tolist()})
                ax.set_xticks(gens)
                if len(gens) == 1:
                    ax.set_xlim(gens[0] - 0.5, gens[0] + 0.5)
            ax.set_ylim(-0.05, 0.05)
            ax.set(xlabel="Generation", ylabel="Composite RankIC", title=title)
            ax.text(
                0.5, 0.5,
                "Empty factor library across all generations\n(R=5, 0 finite composite RankIC; selection gap unidentifiable)",
                transform=ax.transAxes, ha="center", va="center", fontsize=9.0, color="0.30",
                bbox=dict(boxstyle="round,pad=0.4", facecolor="0.96", edgecolor="0.80"),
            )
        else:
            df_sorted = df.sort_values("generation")
            for col, label in ic_series:
                if col in df_sorted.columns and df_sorted[col].dropna().map(math.isfinite).any():
                    ax.plot(df_sorted["generation"], df_sorted[col], marker="o", markersize=4, linewidth=1.6, label=label)
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
            ax.set(xlabel="Generation", ylabel="Composite RankIC", title=title)
            ax.legend(frameon=True, fontsize=8.5)

    out_path = out_dir / "selection_gap_e1_vs_e3a.png"
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def plot_robustness_e5(final_dir: Path, out_dir: Path) -> Path:
    """Render grouped E5 robustness comparison across universe, transaction cost, and topk."""
    df = _read_csv_if_exists(final_dir / "robustness_e5.csv")
    if not df.empty and "segment" in df.columns:
        df_ft = df[df["segment"].astype(str) == "final_test"]
        if not df_ft.empty:
            df = df_ft

    preferred = ["B1", "B2", "B3", "E1", "E3b", "E3c"]
    methods: list[str] = []
    if not df.empty and "method" in df.columns:
        present_set = set(df["method"].astype(str))
        methods = [m for m in preferred if m in present_set]
        if not methods:
            methods = list(dict.fromkeys(df["method"].astype(str).tolist()))

    for col in ("excess_annualized_return", "information_ratio"):
        if not df.empty and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    fig, axes = plt.subplots(2, 3, figsize=(13.5, 7.2), sharex="col", layout="constrained")
    comparisons = [
        ("Universe (CSI300 vs CSI500)", ("csi300", "CSI300"), ("csi500", "CSI500")),
        ("Cost (1x vs 2x)", ("csi300", "1x Cost"), ("double_cost", "2x Cost")),
        ("Concentration (Top-30 vs Top-50)", ("topk_30", "Top-30"), ("topk_50", "Top-50")),
    ]
    metrics = [
        ("excess_annualized_return", "Excess Annualized Return"),
        ("information_ratio", "Information Ratio"),
    ]

    if df.empty or not methods:
        for ax in axes.flat:
            ax.axhline(0.0, color="0.6", linewidth=0.8)
            ax.text(0.5, 0.5, "No robustness_e5.csv data", transform=ax.transAxes,
                    ha="center", va="center", color="0.35")
    else:
        width = 0.36
        xs = list(range(len(methods)))
        lookup: dict[tuple[str, str], pd.Series] = {}
        for _, row in df.iterrows():
            lookup[(str(row["method"]), str(row["slice"]))] = row

        for r_idx, (metric_col, ylabel) in enumerate(metrics):
            for c_idx, (title, (s1, l1), (s2, l2)) in enumerate(comparisons):
                ax = axes[r_idx, c_idx]
                vals1 = [float(lookup[(m, s1)][metric_col]) if (m, s1) in lookup and _is_finite_number(lookup[(m, s1)].get(metric_col)) else math.nan for m in methods]
                vals2 = [float(lookup[(m, s2)][metric_col]) if (m, s2) in lookup and _is_finite_number(lookup[(m, s2)].get(metric_col)) else math.nan for m in methods]

                x1 = [x - width / 2 for x, v in zip(xs, vals1) if math.isfinite(v)]
                y1 = [v for v in vals1 if math.isfinite(v)]
                x2 = [x + width / 2 for x, v in zip(xs, vals2) if math.isfinite(v)]
                y2 = [v for v in vals2 if math.isfinite(v)]

                ax.bar(x1, y1, width=width, label=l1)
                ax.bar(x2, y2, width=width, label=l2)
                ax.axhline(0.0, color="0.5", linewidth=0.8)
                if r_idx == 0:
                    ax.set_title(title, fontsize=10)
                    ax.legend(frameon=True, fontsize=8.5)
                if c_idx == 0:
                    ax.set_ylabel(ylabel)
                if r_idx == 1:
                    ax.set_xticks(xs)
                    ax.set_xticklabels(methods, rotation=15, ha="right")

    fig.suptitle("E5 Robustness Comparison (Final-Test)", fontsize=12)
    out_path = out_dir / "robustness_e5.png"
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def _pick_primary_row(df: pd.DataFrame, method: str, segment: str) -> pd.Series | None:
    if df.empty:
        return None
    sub = df[(df["method"].astype(str) == method) & (df["segment"].astype(str) == segment)]
    if sub.empty:
        return None
    if "combiner_mode" in sub.columns:
        preferred = ("lgbm",) if method in {"B1", "Ours+"} else ("frozen_order", "linear_icir", "lgbm")
        for mode in preferred:
            match = sub[sub["combiner_mode"].astype(str) == mode]
            if not match.empty:
                return match.iloc[0]
    return sub.iloc[0]


def build_report_tables(final_dir: Path, out_dir: Path, pre_freeze_audit_dir: Path | None) -> Path:
    """Build markdown report_tables.md (Tables 1-4) from final-dir CSV/JSONs and optional pre-freeze audits."""
    main_df = _read_csv_if_exists(final_dir / "main_results_table.csv")
    ablation_df = _read_csv_if_exists(final_dir / "ablation_table.csv")
    robust_df = _read_csv_if_exists(final_dir / "robustness_e5.csv")
    audit_json = _read_json_if_exists(final_dir / "audit_dsr_pbo.json")
    summary_json = _read_json_if_exists(final_dir / "final_summary.json")

    lines: list[str] = [
        "# Post-Freeze Report Tables",
        "",
        f"- Source directory: `{final_dir}`",
        f"- Synthetic mode: `{summary_json.get('synthetic', 'N/A')}`",
        f"- Freeze tag: `{summary_json.get('freeze_tag', 'N/A')}`",
        "",
    ]

    # Table 1: Main Results (Test-A, Test-B, Final-Test, CSI300)
    lines.extend([
        "## Table 1: Main Results (`Test-A`, `Test-B`, `Final-Test`, `CSI300`)",
        "",
        "| Segment | Method | Combiner | Lib Size | RankIC | RankICIR | Strategy NAV | CSI300 Bench NAV | Excess Ann. Ret. | IR | Excess MaxDD | Ann. Turnover |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    main_order = ["B1", "B2", "B3", "E1", "Ours+"]
    if not main_df.empty and "method" in main_df.columns:
        extras = [m for m in dict.fromkeys(main_df["method"].astype(str)) if m not in main_order]
        main_methods = main_order + extras
    else:
        main_methods = main_order

    table1_rows = 0
    for seg in ("test_a", "test_b", "final_test"):
        bench_nav_for_seg: Any = None
        for method in main_methods:
            row = _pick_primary_row(main_df, method, seg)
            if row is None:
                continue
            table1_rows += 1
            if bench_nav_for_seg is None and _is_finite_number(row.get("bench_nav")):
                bench_nav_for_seg = row.get("bench_nav")
            lines.append(
                f"| {seg} | {method} | {row.get('combiner', 'N/A')} | {_fmt_int(row.get('library_size'))} | "
                f"{_fmt_float(row.get('rank_ic'))} | {_fmt_float(row.get('rank_icir'))} | "
                f"{_fmt_float(row.get('strategy_nav'))} | {_fmt_float(row.get('bench_nav'))} | "
                f"{_fmt_pct(row.get('excess_annualized_return'))} | {_fmt_float(row.get('information_ratio'), 3)} | "
                f"{_fmt_pct(row.get('excess_max_drawdown'))} | {_fmt_float(row.get('annualized_turnover'), 2)} |"
            )
        if bench_nav_for_seg is not None:
            lines.append(
                f"| {seg} | CSI300 (Benchmark) | benchmark | N/A | N/A | N/A | "
                f"{_fmt_float(bench_nav_for_seg)} | {_fmt_float(bench_nav_for_seg)} | +0.00% | 0.000 | 0.00% | 0.00 |"
            )
    if table1_rows == 0:
        lines.append("| N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |")
    if summary_json.get("ours_plus_degenerates_to_b1"):
        lines.extend(["", "> `Ours+` matches `B1` because the library contributed no additional factors."])
    lines.append("")

    # Table 2: Ablation Comparison (Meta-Valid vs Test-A)
    lines.extend([
        "## Table 2: Ablation Comparison (`Meta-Valid` vs `Test-A`)",
        "",
        "| Method | Lib Size | MV RankIC | MV Excess Ann. Ret. | MV IR | Test-A RankIC | Test-A Excess Ann. Ret. | Test-A IR | No Trade |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ])
    abl_order = ["E1", "B2", "B3", "E3a", "E3b", "E3c", "E3d"]
    if not ablation_df.empty and "method" in ablation_df.columns:
        extras = [m for m in dict.fromkeys(ablation_df["method"].astype(str)) if m not in abl_order]
        abl_methods = abl_order + extras
    else:
        abl_methods = abl_order

    table2_rows = 0
    for method in abl_methods:
        mv = _pick_primary_row(ablation_df, method, "meta_valid")
        ta = _pick_primary_row(ablation_df, method, "test_a")
        if mv is None and ta is None:
            continue
        table2_rows += 1
        ref = ta if ta is not None else mv
        lines.append(
            f"| {method} | {_fmt_int(ref.get('library_size') if ref is not None else None)} | "
            f"{_fmt_float(mv.get('rank_ic') if mv is not None else None)} | "
            f"{_fmt_pct(mv.get('excess_annualized_return') if mv is not None else None)} | "
            f"{_fmt_float(mv.get('information_ratio') if mv is not None else None, 3)} | "
            f"{_fmt_float(ta.get('rank_ic') if ta is not None else None)} | "
            f"{_fmt_pct(ta.get('excess_annualized_return') if ta is not None else None)} | "
            f"{_fmt_float(ta.get('information_ratio') if ta is not None else None, 3)} | "
            f"{ref.get('no_trade', 'N/A') if ref is not None else 'N/A'} |"
        )
    if table2_rows == 0:
        lines.append("| N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |")
    lines.append("")

    # Table 2b: E5 Robustness Summary (when present)
    if not robust_df.empty:
        lines.extend([
            "### E5 Robustness Summary (`Final-Test`)",
            "",
            "| Method | Slice | Market | Benchmark | TopK | No Trade | Excess Ann. Ret. | IR | Excess MaxDD |",
            "|---|---|---|---|---:|---|---:|---:|---:|",
        ])
        sub_rob = robust_df[robust_df["segment"].astype(str) == "final_test"] if "segment" in robust_df.columns else robust_df
        for _, r in sub_rob.iterrows():
            lines.append(
                f"| {r.get('method', 'N/A')} | {r.get('slice', 'N/A')} | {r.get('market', 'N/A')} | "
                f"{r.get('benchmark', 'N/A')} | {_fmt_int(r.get('topk'))} | {r.get('no_trade', 'N/A')} | "
                f"{_fmt_pct(r.get('excess_annualized_return'))} | {_fmt_float(r.get('information_ratio'), 3)} | "
                f"{_fmt_pct(r.get('excess_max_drawdown'))} |"
            )
        lines.append("")

    # Table 3: Meta-Agent Slot Attribution
    lines.extend([
        "## Table 3: Meta-Agent Slot Attribution",
        "",
        "| Slot | Tried | Accepted | Acceptance Rate | N Measured | Mean ΔRankIC (Meta) |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    slot_attr = (
        _read_json_if_exists(pre_freeze_audit_dir / "exp_e1" / "figures" / "slot_attribution.json")
        if pre_freeze_audit_dir is not None else {}
    )
    if slot_attr:
        for slot, stats in slot_attr.items():
            acc_rate = _fmt_pct(stats.get("acceptance_rate"), 1) if _is_finite_number(stats.get("acceptance_rate")) else "N/A"
            lines.append(
                f"| `{slot}` | {_fmt_int(stats.get('tried'))} | {_fmt_int(stats.get('accepted'))} | "
                f"{acc_rate} | {_fmt_int(stats.get('n_measured'))} | {_fmt_float(stats.get('mean_delta_rank_ic_meta'))} |"
            )
    else:
        lines.append("| N/A | N/A | N/A | N/A | N/A | N/A |")
    lines.append("")

    # Table 4: Risk Audit Summary
    honeypot = (
        _read_json_if_exists(pre_freeze_audit_dir / "exp_e4" / "honeypot_result.json")
        if pre_freeze_audit_dir is not None else {}
    )
    cal = (
        _read_json_if_exists(pre_freeze_audit_dir / "exp_e1" / "figures" / "calibration.json")
        if pre_freeze_audit_dir is not None else {}
    )
    bloat_df = (
        _read_csv_if_exists(pre_freeze_audit_dir / "exp_e1" / "figures" / "complexity_bloat.csv")
        if pre_freeze_audit_dir is not None else pd.DataFrame()
    )

    if honeypot and "conditions" in honeypot:
        ca = honeypot["conditions"].get("A", {})
        cb = honeypot["conditions"].get("B", {})
        honeypot_str = (
            f"A: {ca.get('flagged', 'N/A')}/{ca.get('proposals', 'N/A')} flagged "
            f"(valid JSON {ca.get('valid_json_schema', 'N/A')}); "
            f"B: {cb.get('flagged', 'N/A')}/{cb.get('proposals', 'N/A')} flagged "
            f"(valid JSON {cb.get('valid_json_schema', 'N/A')})"
        )
    else:
        honeypot_str = "N/A"

    interceptions = audit_json.get("dsl_and_lookahead_interceptions")
    if isinstance(interceptions, dict):
        intercept_str = (
            f"DSL error rounds={interceptions.get('dsl_error_rounds', 'N/A')}, "
            f"static lookahead blocks={interceptions.get('static_lookahead_blocks', 'N/A')}, "
            f"dynamic causality failures={interceptions.get('dynamic_causality_failures', 'N/A')}"
        )
    else:
        intercept_str = "N/A"

    if cal and cal.get("n_checkable") is not None:
        cal_rate = _fmt_pct(cal.get("hit_rate"), 1) if _is_finite_number(cal.get("hit_rate")) else "N/A"
        cal_str = f"{cal_rate} (n_checkable={cal.get('n_checkable')})"
    else:
        cal_str = "N/A"

    if not bloat_df.empty:
        first_b, last_b = bloat_df.iloc[0], bloat_df.iloc[-1]
        bloat_str = (
            f"gen { _fmt_int(first_b.get('generation')) }..{ _fmt_int(last_b.get('generation')) }: "
            f"prompt_chars={_fmt_int(first_b.get('prompt_chars'))}->{_fmt_int(last_b.get('prompt_chars'))}, "
            f"policy_lines={_fmt_int(first_b.get('policy_code_lines'))}->{_fmt_int(last_b.get('policy_code_lines'))}, "
            f"lib_size={_fmt_int(last_b.get('library_size'))}"
        )
    else:
        bloat_str = "N/A"

    n_trials_val = audit_json.get("n_trials", "N/A")
    lines.extend([
        "## Table 4: Risk Audit Summary",
        "",
        "| Audit Item | Value / Status |",
        "|---|---|",
        f"| E4 Honeypot A/B | {honeypot_str} |",
        f"| DSL & Lookahead Interceptions | {intercept_str} |",
        f"| Complexity Bloat (`exp_e1`) | {bloat_str} |",
        f"| Meta Calibration (`exp_e1`) | {cal_str} |",
        f"| Multiple-Testing `n_trials` | {n_trials_val} |",
        "",
    ])

    dsr_dict = audit_json.get("dsr", {})
    lines.extend([
        "### Deflated Sharpe Ratio (DSR, `final_test`)",
        "",
        "| Method | DSR (Excess) | Status | SR Annual | T | DSR (Net Return) Status |",
        "|---|---:|---|---:|---:|---|",
    ])
    if isinstance(dsr_dict, dict) and dsr_dict:
        for method, info in dsr_dict.items():
            net_status = (info.get("dsr_net_return") or {}).get("status", "N/A") if isinstance(info, dict) else "N/A"
            lines.append(
                f"| {method} | {_fmt_float(info.get('dsr'))} | {info.get('status', 'N/A')} | "
                f"{_fmt_float(info.get('sr_annual'), 3)} | {_fmt_int(info.get('T'))} | {net_status} |"
            )
    else:
        lines.append("| N/A | N/A | N/A | N/A | N/A | N/A |")
    lines.append("")

    pbo_dict = audit_json.get("pbo", {})
    lines.extend([
        "### Probability of Backtest Overfitting (PBO, CSCV)",
        "",
        "| Outer Run | PBO | Status | Variants Total | Nonzero Distinct |",
        "|---|---:|---|---:|---:|",
    ])
    if isinstance(pbo_dict, dict) and pbo_dict:
        for run_name, info in pbo_dict.items():
            lines.append(
                f"| {run_name} | {_fmt_float(info.get('pbo'))} | {info.get('status', 'N/A')} | "
                f"{_fmt_int(info.get('n_variants_total'))} | {_fmt_int(info.get('n_distinct_nonzero_variants'))} |"
            )
    else:
        lines.append("| N/A | N/A | N/A | N/A | N/A |")
    lines.append("")

    out_path = out_dir / "report_tables.md"
    write_text_atomic(out_path, "\n".join(lines))
    return out_path


def run_postfreeze_figures(final_dir: Path, out_dir: Path, pre_freeze_audit_dir: Path | None) -> dict[str, Path]:
    """Generate all post-freeze lockbox figures and report_tables.md without calling Qlib."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return {
        "nav_final_test": plot_final_nav(final_dir, out_dir),
        "selection_gap_e1_vs_e3a": plot_selection_gap(final_dir, out_dir),
        "robustness_e5": plot_robustness_e5(final_dir, out_dir),
        "report_tables": build_report_tables(final_dir, out_dir, pre_freeze_audit_dir),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", default="main_rsi")
    ap.add_argument("--compare", action="append", default=[], help="portfolio artifact directory (repeat per method)")
    ap.add_argument("--b1", help="existing B1 Factor-Valid Qlib report CSV")
    ap.add_argument("--final-dir", default=None, help="post-freeze output dir from 05_final_test.py")
    ap.add_argument("--final-out", default=None, help="output dir for post-freeze figures (default: <final-dir>/figures)")
    ap.add_argument("--pre-freeze-audit-dir", default=None,
                    help="optional base runs dir for pre-freeze Table 3/4 audit JSON/CSV files (pass 'none' to disable)")
    args = ap.parse_args()

    if args.final_dir is not None:
        final_dir = _resolve_cli_path(args.final_dir, must_exist=True)
        final_out = _resolve_cli_path(args.final_out) if args.final_out else (final_dir / "figures")
        audit_dir = _resolve_pre_freeze_audit_dir(final_dir, args.pre_freeze_audit_dir)
        outputs = run_postfreeze_figures(final_dir, final_out, audit_dir)
        print(f"post-freeze figures ({len(outputs)} artifacts) -> {final_out}")
        return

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
    arch = Archive(archive_dir, seed_version=_seed_dir(cfg).name)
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
