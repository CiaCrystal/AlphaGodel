"""Blue team: proposes and revises factor hypotheses."""
from __future__ import annotations

from typing import Any, Dict

from alphagodel.agents.base import BaseAgent, render
from alphagodel.meta.genome import Genome

MECHANISMS = ("behavioral", "liquidity", "risk_premium", "information_diffusion", "microstructure", "other")


class Researcher(BaseAgent):
    role = "researcher"
    required_keys = ("hypothesis", "mechanism", "expected_sign")

    def propose(self, genome: Genome, plan: Dict[str, Any], library: Dict[str, Any], playbook: str,
                targets: Dict[str, Any], call_tag: str) -> Dict[str, Any]:
        plan_txt = dict(plan)
        if targets:
            plan_txt["target_factors"] = targets   # cards + diagnoses for refine / combine
        prompt = render(genome.prompt("prompts/researcher.md"), plan=plan_txt, library=library, playbook=playbook)
        return self._clean(self.ask(prompt, call_tag))

    def revise(self, genome: Genome, draft: Dict[str, Any], critique: Dict[str, Any], plan: Dict[str, Any],
               library: Dict[str, Any], playbook: str, call_tag: str) -> Dict[str, Any]:
        prompt = render(genome.prompt("prompts/researcher.md"), plan=plan, library=library, playbook=playbook)
        prompt += ("\n\n## Revision request from the Risk Officer\nYour previous draft:\n"
                   f"{draft}\nCritique:\n{critique}\nRevise the hypothesis to address the critique. Same JSON schema.")
        return self._clean(self.ask(prompt, call_tag))

    @staticmethod
    def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
        d["mechanism"] = d.get("mechanism") if d.get("mechanism") in MECHANISMS else "other"
        try:
            d["expected_sign"] = 1 if int(d.get("expected_sign", 1)) >= 0 else -1
        except (TypeError, ValueError):
            d["expected_sign"] = 1
        d["tags"] = [str(t)[:30] for t in (d.get("tags") or [])][:5]
        d["hypothesis"] = str(d.get("hypothesis", ""))[:1200]
        return d
