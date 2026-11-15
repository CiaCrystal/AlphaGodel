"""Factor Engineer: hypothesis -> Qlib expression, with kernel DSL validation and self-repair."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from alphagodel.agents.base import BaseAgent, render
from alphagodel.core import dsl
from alphagodel.meta.genome import Genome


def dsl_spec_text(cfg: dict) -> str:
    d = cfg.get("dsl", {})
    fields = ", ".join(cfg["data"]["fields"])
    ops = ", ".join(sorted(dsl.OPERATORS))
    return (
        f"Fields: {fields}\n"
        f"Operators: {ops}; arithmetic + - * /; comparisons > < >= <=; & |\n"
        "Signatures: Ref/Mean/Sum/Std/Var/Skew/Kurt/Max/Min/IdxMax/IdxMin/Med/Mad/Rank/Count/Delta/Slope/Rsquare/"
        "Resi/WMA/EMA(x, N); Quantile(x, N, q); Corr/Cov(x, y, N); If(cond, a, b); Greater/Less(a, b); "
        "Abs/Sign/Log(x); Power(x, p)\n"
        f"Limits: window N integer in [{d.get('min_window', 2)}, {d.get('max_window', 250)}]; "
        f"Ref shift N >= 1; AST depth <= {d.get('max_depth', 6)}; no cross-sectional operators "
        "(cross-sectional normalisation is applied automatically).\n"
        "Example: Mean($volume, 5) / (Mean($volume, 60) + 1e-12) * Sign($close / Ref($close, 5) - 1)"
    )


class Engineer(BaseAgent):
    role = "engineer"
    required_keys = ("expression",)

    def implement(self, genome: Genome, cfg: dict, card: Dict[str, Any], call_tag: str,
                  repair: Optional[Dict[str, Any]] = None, max_retries: int = 1) -> Tuple[Optional[str], List[str]]:
        """Return (valid expression or None, list of DSL error strings encountered)."""
        prompt = render(genome.prompt("prompts/engineer.md"), card=card, dsl_spec=dsl_spec_text(cfg))
        if repair:
            prompt += ("\n\n## Repair instructions\n"
                       f"Previous expression: {repair.get('expression')}\n"
                       f"Diagnosis: {repair.get('diagnosis')}\nHints:\n- " + "\n- ".join(repair.get("hints", [])))
        errors: List[str] = []
        history: List[Dict[str, str]] = []
        msg = prompt
        for attempt in range(max_retries + 1):
            obj = self.ask(msg, f"{call_tag}/a{attempt}", history=history)
            expr = str(obj.get("expression", "")).strip()
            chk = dsl.check_with_config(expr, cfg)
            if chk.ok:
                return expr, errors
            errors.append("; ".join(chk.errors))
            history += [{"role": "user", "content": msg}, {"role": "assistant", "content": str(obj)}]
            msg = f"The expression failed validation: {errors[-1]}. Fix it. Same JSON schema."
        return None, errors
