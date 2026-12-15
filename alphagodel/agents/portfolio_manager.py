"""Portfolio Manager: emits the structured trading instruction (PortfolioOrder) for the final backtest.

Sees Factor-Train / Factor-Valid statistics of the library only. Its output is validated and clipped by
``validate_order`` (kernel-side rules) before it reaches Qlib.
"""
from __future__ import annotations

from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, fixed_prompt, render
from alphagodel.schemas import PortfolioOrder

COMBINERS = ("linear_icir", "lgbm")


class PortfolioManager(BaseAgent):
    role = "portfolio_manager"
    required_keys = ("factors", "combiner", "topk", "n_drop")

    def decide(self, library_stats: List[Dict[str, Any]], call_tag: str,
               *, require_executable: bool = False) -> PortfolioOrder:
        prompt = render(fixed_prompt("portfolio_manager"), library=library_stats or [])
        if require_executable:
            prompt += "\nUse distinct factor IDs and ensure max_weight is at least 1 / topk."
        try:
            obj = self.ask(prompt, call_tag)
        except Exception as e:
            if not library_stats:
                return PortfolioOrder(
                    factors=[],
                    combiner="linear_icir",
                    topk=50,
                    n_drop=5,
                    max_weight=0.05,
                    rationale=f"Empty factor library; cannot form portfolio ({e}).",
                )
            raise
        return validate_order(obj, [s["fid"] for s in (library_stats or [])])


def validate_order(obj: Dict[str, Any], available: List[str]) -> PortfolioOrder:
    available_set = set(available)
    factors = [f for f in (obj.get("factors") or []) if f in available_set]
    if not factors and available:
        factors = list(available)
    combiner = obj.get("combiner") if obj.get("combiner") in COMBINERS else "linear_icir"
    topk = int(min(100, max(20, int(obj.get("topk", 50) or 50))))
    n_drop = int(min(topk // 2, max(1, int(obj.get("n_drop", 5) or 5))))
    mw = float(min(0.1, max(0.01, float(obj.get("max_weight", 0.05) or 0.05))))
    rationale = str(obj.get("rationale") or ("Empty factor library; cannot form portfolio." if not available else ""))
    return PortfolioOrder(factors=factors, combiner=combiner, topk=topk, n_drop=n_drop, max_weight=mw,
                          rationale=rationale[:800])
