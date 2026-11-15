"""Figures & tables for the report (owner P5).

    python scripts/06_make_figures.py --run main_rsi

Implemented: lineage (mermaid), calibration, slot attribution, ledger summary.
TODO(P5): NAV curves, selection-gap curves (after freeze), cumulative delta-RankIC, bloat curves.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.audit.calibration import calibration  # noqa: E402
from alphagodel.config import resolve_path  # noqa: E402
from alphagodel.meta.archive import Archive  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="main_rsi")
    args = ap.parse_args()
    out = resolve_path(f"runs/{args.run}/figures")
    out.mkdir(parents=True, exist_ok=True)
    arch = Archive(resolve_path(f"genomes/archive/{args.run}"))
    hist = arch.history()
    (out / "lineage.mmd").write_text(arch.to_mermaid())
    (out / "calibration.json").write_text(json.dumps(calibration(hist), indent=2))
    attr = defaultdict(lambda: {"tried": 0, "accepted": 0, "delta": []})
    for r in hist:
        a = attr[r.get("slot_changed") or "?"]
        a["tried"] += 1
        a["accepted"] += int(bool(r.get("accepted")))
        if r.get("delta_rank_ic_meta") == r.get("delta_rank_ic_meta") and r.get("delta_rank_ic_meta") is not None:
            a["delta"].append(r["delta_rank_ic_meta"])
    table = {k: {"tried": v["tried"], "accepted": v["accepted"],
                 "mean_delta": (sum(v["delta"]) / len(v["delta"])) if v["delta"] else None} for k, v in attr.items()}
    (out / "slot_attribution.json").write_text(json.dumps(table, indent=2))
    ledger = resolve_path("runs/LEDGER.jsonl")
    if ledger.exists():
        spend = defaultdict(float)
        for line in ledger.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                spend[rec["experiment"]] += rec["cost_rmb"]
        (out / "spend.json").write_text(json.dumps(spend, indent=2))
    print(f"figures -> {out}")


if __name__ == "__main__":
    main()
