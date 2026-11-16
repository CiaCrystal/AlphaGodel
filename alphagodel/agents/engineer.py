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
        f"Ref shift N >= 1; AST depth <= {d.get('max_depth', 6)} (STRICT: every binary + - * / counts as 1 AST level! "
        "For daily return inside nested ops, use '$close / Ref($close, 1)' [depth 3] instead of '$close / Ref($close, 1) - 1' [depth 4], "
        "compare to 1 instead of 0, and put ratios A / (B + 1e-12) at the outer level); "
        "Min(x, N)/Max(x, N) are rolling window ops (N >= 2)—for elementwise min/max use Less(a, b)/Greater(a, b); "
        "no cross-sectional operators (cross-sectional normalisation is applied automatically).\n"
        "Data Scale Contracts & Evidence Boundaries:\n"
        "- OHLC/VWAP unified scale: Backward-adjusted ($close = raw_close * $factor). All prices ($open, $high, $low, $close, $vwap) are on the identical scale ($low <= $vwap <= $high, $low <= min(O,C) and $high >= max(O,C)).\n"
        "- Close day 0 = 1.0: First valid day close is normalized to 1.0 for each stock. $close is a cumulative return factor, NOT nominal price in RMB. PROHIBITED: nominal price rules such as '$close < 5' or '$close > 100'.\n"
        "- Volume inverse scale: $volume is inversely scaled by $factor to preserve amount invariant (amount ~= 0.1 * vwap * volume). Absolute volume is NOT comparable cross-sectionally without time-series normalization (e.g. Mean($volume, 5) / (Mean($volume, 60) + 1e-12)).\n"
        "- Amount 0.10 ratio evidence boundary: In the dataset, amount / (vwap * volume) is constant 0.10. Float shares (float_shares) do NOT exist in the dataset.\n"
        "- PROHIBITED TURNOVER: Do NOT construct turnover rate using '$amount / $close' or '$volume / $close' (float shares do not exist and $close is day-0 normalized, so these formulas are meaningless).\n"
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
            msg = (
                f"The expression failed validation: {errors[-1]}. "
                "CRITICAL: To stay <= AST depth 6, DO NOT nest rolling ops inside rolling ops and DO NOT chain Power/Greater/Mean! "
                "Rewrite using at most ONE rolling op per branch (e.g. Skew, Kurt, Quantile, Max, Min, Std, Corr, Rank) "
                "combined by a single top-level '*' or '/' (like `Max($close/Ref($close,1), 20) / (Std($close/Ref($close,1), 20) + 1e-12)` "
                "or `Skew($close/Ref($close,1), 20)`). Same JSON schema."
            )
        return None, errors
