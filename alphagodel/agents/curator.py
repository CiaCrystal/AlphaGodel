"""Curator: turns one round's outcome into playbook delta ops (ACE-style)."""
from __future__ import annotations

from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, fixed_prompt, render
from alphagodel.playbook import Playbook


class Curator(BaseAgent):
    role = "curator"
    required_keys = ("ops",)

    def curate(self, playbook: Playbook, round_summary: Dict[str, Any], call_tag: str, top_n: int = 8) -> List[str]:
        prompt = render(fixed_prompt("curator"), playbook=playbook.render(top_n * 2), round=round_summary)
        obj = self.ask(prompt, call_tag)
        ops = obj.get("ops") if isinstance(obj.get("ops"), list) else []
        return playbook.apply_ops(ops[:3])
