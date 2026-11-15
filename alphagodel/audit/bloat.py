"""Complexity-bloat metrics per genome version (code lines, prompt chars) and per factor (AST depth)."""
from __future__ import annotations

from typing import Dict, List

from alphagodel.core.dsl import check_expression
from alphagodel.meta.genome import POLICY_SLOTS, PROMPT_SLOTS, META_SLOTS, Genome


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
