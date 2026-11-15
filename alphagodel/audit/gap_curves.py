"""Selection-gap curves: composite RankIC of each generation's library on Factor-Valid, Meta-Valid and
Test-A. MUST only be called after the experiment is frozen (uses FINAL access).

Owner: P5. TODO(P5, W3): plotting in scripts/06_make_figures.py.
"""
from __future__ import annotations

from typing import Dict, List

import pandas as pd

from alphagodel.core.composite import composite_rank_ic
from alphagodel.core.data import AccessLevel, DataAccess
from alphagodel.core.evaluator import preprocess


def generation_libraries(library_json: Dict[str, dict]) -> Dict[int, Dict[str, str]]:
    """Cumulative {generation: {fid: expr}} from a saved library.json (entries carry their generation)."""
    gens = sorted({v.get("generation", 0) for v in library_json.values()})
    out = {}
    for g in gens:
        out[g] = {fid: v["card"]["expression"] for fid, v in library_json.items() if v.get("generation", 0) <= g}
    return out


def selection_gap_table(cfg: dict, libs: Dict[int, Dict[str, str]],
                        segments: List[str] = ("factor_valid", "meta_valid", "test_a")) -> pd.DataFrame:
    data = DataAccess(cfg, AccessLevel.FINAL)
    rows = []
    label_tr = data.label("factor_train")
    for g, exprs in libs.items():
        raw_tr = data.load(exprs, "factor_train")
        F_tr = pd.DataFrame({c: preprocess(raw_tr[c], cfg) for c in raw_tr.columns})
        row = {"generation": g, "n_factors": len(exprs)}
        for seg in segments:
            raw = data.load(exprs, seg)
            F = pd.DataFrame({c: preprocess(raw[c], cfg) for c in raw.columns})
            ic, _ = composite_rank_ic(F_tr, label_tr, F, data.label(seg))
            row[f"rank_ic_{seg}"] = float(ic.mean())
        rows.append(row)
    return pd.DataFrame(rows).set_index("generation")
