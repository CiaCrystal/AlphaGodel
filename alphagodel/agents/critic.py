"""Red team (Risk Officer): adversarial review of hypotheses before compute is spent."""
from __future__ import annotations

from typing import Any, Dict

from alphagodel.agents.base import BaseAgent, render
from alphagodel.meta.genome import Genome
from alphagodel.schemas import CRITIC_VERDICTS, CriticVerdict

ISSUE_TAGS = ("lookahead", "snooping", "redundant", "implausible", "a_share_rule", "not_implementable", "data_scale")


class Critic(BaseAgent):
    role = "critic"
    required_keys = ("verdict",)

    def review(self, genome: Genome, draft: Dict[str, Any], library: Dict[str, Any], call_tag: str) -> CriticVerdict:
        prompt = render(genome.prompt("prompts/critic.md"), card=draft, library=library)
        obj = self.ask(prompt, call_tag)
        verdict = str(obj.get("verdict", "REVISE")).upper()
        if verdict not in CRITIC_VERDICTS:
            verdict = "REVISE"
        tags = [t for t in (obj.get("issue_tags") or []) if t in ISSUE_TAGS]
        v = CriticVerdict(verdict=verdict, issues=[str(i)[:200] for i in (obj.get("issues") or [])][:6],
                          suggestion=str(obj.get("suggestion", ""))[:400])
        v.issues += [f"#tag:{t}" for t in tags]   # tags travel with the verdict for meta statistics
        return v
