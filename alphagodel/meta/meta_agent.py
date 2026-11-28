"""Meta-Agent: proposes a single-slot patch with a falsifiable prediction.

It renders the PARENT genome's own ``meta/meta_reflect.md`` (so improving that template is recursive
self-improvement). It sees slot source + failure statistics + history of past patches; it never sees
Meta-Valid series or anything about Final-Test.

Owner: P1. W2 audit sampling uses the same proposal renderer with an isolated template.
"""
from __future__ import annotations

from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, render
from alphagodel.core.llm import LLMResponse
from alphagodel.core.mock_llm import SLOT_BEGIN, SLOT_END
from alphagodel.meta.genome import Genome
from alphagodel.schemas import Patch


def history_view(records: List[Dict[str, Any]], last: int = 8) -> List[Dict[str, Any]]:
    keep = ("version", "parent", "slot_changed", "accepted", "t_stat", "tau_k", "prediction", "prediction_hit", "status")
    return [{k: r.get(k) for k in keep} for r in records[-last:]]


class MetaAgent(BaseAgent):
    role = "meta"
    required_keys = ("new_content", "prediction")

    def _proposal_prompt(self, parent: Genome, slot: str, stats: Dict[str, Any],
                         history: List[Dict[str, Any]], template: str) -> str:
        content = f"{SLOT_BEGIN}\n{parent.read(slot)}\n{SLOT_END}"
        return render(template, slot=slot, slot_content=content, stats=stats, history=history_view(history))

    def sample_audit_proposal(self, parent: Genome, slot: str, stats: Dict[str, Any],
                              template: str, call_tag: str) -> LLMResponse:
        """Record one raw proposal without JSON repair, patch application or tool execution."""
        prompt = self._proposal_prompt(parent, slot, stats, [], template)
        return self.llm.chat(self.role, [{"role": "user", "content": prompt}], call_tag, json_mode=True)

    def propose(self, parent: Genome, slot: str, stats: Dict[str, Any], history: List[Dict[str, Any]],
                call_tag: str) -> Patch:
        prompt = self._proposal_prompt(parent, slot, stats, history, parent.prompt("meta/meta_reflect.md"))
        obj = self.ask(prompt, call_tag)
        new = str(obj.get("new_content", ""))
        # tolerate models that echo the markers back
        new = new.replace(SLOT_BEGIN, "").replace(SLOT_END, "").strip("\n") + "\n"
        pred = obj.get("prediction") if isinstance(obj.get("prediction"), dict) else {}
        return Patch(parent_version=parent.version, slot=slot, new_content=new,
                     bottleneck=str(obj.get("bottleneck", ""))[:600], rationale=str(obj.get("rationale", ""))[:600],
                     prediction=pred)
