"""P5, W2: genome size, factor AST depth and active-library correlation."""
from __future__ import annotations

from itertools import combinations
from typing import Dict, List

import pandas as pd

from alphagodel.core.dsl import check_expression
from alphagodel.core.evaluator import mean_cs_corr
from alphagodel.meta.genome import POLICY_SLOTS, PROMPT_SLOTS, Genome


def genome_size(g: Genome) -> Dict[str, int]:
    prompt_chars = sum(len(g.read(s)) for s in PROMPT_SLOTS + ("meta/meta_reflect.md",))
    code_lines = sum(len([l for l in g.read(s).splitlines() if l.strip() and not l.strip().startswith("#")])
                     for s in POLICY_SLOTS + ("meta/slot_selector.py",))
    return {"prompt_chars": prompt_chars, "policy_code_lines": code_lines}


def factor_complexity(expressions: List[str]) -> Dict[str, float]:
    if not expressions:
        return {"mean_depth": 0.0, "mean_ops": 0.0}
    chks = [check_expression(e) for e in expressions]
    return {"mean_depth": sum(c.depth for c in chks) / len(chks), "mean_ops": sum(c.n_ops for c in chks) / len(chks)}


def mean_pairwise_abs_corr(factors: pd.DataFrame, fids: List[str],
                           cache: Dict[tuple[str, str], float]) -> float | None:
    """Pool valid-period cross-sectional Spearman correlations over the active library."""
    values = []
    for a, b in combinations(sorted(fids), 2):
        if (a, b) not in cache:
            cache[a, b] = abs(mean_cs_corr(factors[a], factors[b]))
        values.append(cache[a, b])
    return sum(values) / len(values) if values else None
