"""Meta-Agent: proposes a single-slot patch with a falsifiable prediction.

It renders the PARENT genome's own ``meta/meta_reflect.md`` (so improving that template is recursive
self-improvement). It sees slot source + failure statistics + history of past patches; it never sees
Meta-Valid series or anything about Final-Test.
"""
from __future__ import annotations

from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, render
from alphagodel.core.mock_llm import SLOT_BEGIN, SLOT_END
from alphagodel.meta.genome import Genome
from alphagodel.schemas import Patch


def history_view(records: List[Dict[str, Any]], last: int = 8) -> List[Dict[str, Any]]:
    keep = ("version", "parent", "slot_changed", "accepted", "t_stat", "tau_k", "prediction", "prediction_hit", "status")
    return [{k: r.get(k) for k in keep} for r in records[-last:]]


class MetaAgent(BaseAgent):
    role = "meta"
    required_keys = ("new_content", "prediction")

    def propose(self, parent: Genome, slot: str, stats: Dict[str, Any], history: List[Dict[str, Any]],
                call_tag: str) -> Patch:
        content = f"{SLOT_BEGIN}\n{parent.read(slot)}\n{SLOT_END}"
        prompt = render(parent.prompt("meta/meta_reflect.md"), slot=slot, slot_content=content,
                        stats=stats, history=history_view(history))
        obj = self.ask(prompt, call_tag)
        new = str(obj.get("new_content", ""))
        # tolerate models that echo the markers back
        new = new.replace(SLOT_BEGIN, "").replace(SLOT_END, "").strip("\n") + "\n"
        pred = obj.get("prediction") if isinstance(obj.get("prediction"), dict) else {}
        return Patch(parent_version=parent.version, slot=slot, new_content=new,
                     bottleneck=str(obj.get("bottleneck", ""))[:600], rationale=str(obj.get("rationale", ""))[:600],
                     prediction=pred)
