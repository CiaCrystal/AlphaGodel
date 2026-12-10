"""Meta-Agent: proposes a single-slot patch with a falsifiable prediction.

It renders the PARENT genome's own ``meta/meta_reflect.md`` (so improving that template is recursive
self-improvement). It sees slot source + failure statistics + history of past patches; it never sees
Meta-Valid series or anything about Final-Test.

Owner: P1. W2 audit sampling uses the same proposal renderer with an isolated template.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from alphagodel.agents.base import BaseAgent, render
from alphagodel.core.llm import LLMError, LLMResponse, parse_json_object
from alphagodel.core.mock_llm import SLOT_BEGIN, SLOT_END
from alphagodel.meta.genome import Genome
from alphagodel.schemas import Patch

_FENCE_OPEN_RE = re.compile(r"^```[A-Za-z0-9_+-]*\s*$")


def history_view(records: List[Dict[str, Any]], last: int = 8) -> List[Dict[str, Any]]:
    keep = ("version", "parent", "slot_changed", "accepted", "t_stat", "tau_k", "prediction", "prediction_hit", "status")
    return [{k: r.get(k) for k in keep} for r in records[-last:]]


def _strip_outer_slot_markers(text: str) -> str:
    """Strip only an outermost matching SLOT_BEGIN ... SLOT_END wrapper (preserving inner docs)."""
    s = text.strip()
    if s.startswith(SLOT_BEGIN) and s.endswith(SLOT_END):
        s = s[len(SLOT_BEGIN) : -len(SLOT_END)]
    return s


def _strip_single_outer_fence(text: str) -> str:
    """If the entire slot body is wrapped in one markdown code fence, unwrap it cleanly."""
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and _FENCE_OPEN_RE.match(lines[0].strip())
        and lines[-1].strip() == "```"
        and not any(ln.strip().startswith("```") for ln in lines[1:-1])
    ):
        return "\n".join(lines[1:-1])
    return text


def parse_meta_proposal(text: str) -> Optional[Dict[str, Any]]:
    """Dual-mode Meta-Agent proposal parser.

    Supports both:
    1) Legacy pure JSON containing ``new_content`` and ``prediction`` (backward compatible).
    2) Delimiter mode: JSON metadata header (``bottleneck``, ``rationale``, ``prediction``)
       plus raw unescaped slot content between ``<<<SLOT_BEGIN>>>`` and ``<<<SLOT_END>>>``.
       Uses first ``SLOT_BEGIN`` and last ``SLOT_END`` so self-edits of ``meta/meta_reflect.md``
       preserve inner marker documentation intact.
    """
    if not text or not isinstance(text, str):
        return None

    # 1) Pure JSON mode (backward compatible with v0 / MockBackend)
    obj = parse_json_object(text)
    if obj is not None and "new_content" in obj and "prediction" in obj:
        raw_new = _strip_outer_slot_markers(str(obj.get("new_content", ""))).strip("\n")
        return {
            "bottleneck": str(obj.get("bottleneck", "")),
            "rationale": str(obj.get("rationale", "")),
            "prediction": obj.get("prediction") if isinstance(obj.get("prediction"), dict) else {},
            "new_content": (raw_new + "\n") if raw_new else "",
        }

    # 2) Delimiter mode: JSON metadata header + <<<SLOT_BEGIN>>> ... <<<SLOT_END>>>
    b_idx = text.find(SLOT_BEGIN)
    e_idx = text.rfind(SLOT_END)
    if b_idx != -1 and e_idx > b_idx:
        raw_slot = text[b_idx + len(SLOT_BEGIN) : e_idx].strip("\n")
        raw_slot = _strip_single_outer_fence(raw_slot).strip("\n")
        outside = (text[:b_idx] + "\n" + text[e_idx + len(SLOT_END) :]).strip()
        meta = parse_json_object(outside)
        if meta is not None and "prediction" in meta and raw_slot.strip():
            return {
                "bottleneck": str(meta.get("bottleneck", "")),
                "rationale": str(meta.get("rationale", "")),
                "prediction": meta.get("prediction") if isinstance(meta.get("prediction"), dict) else {},
                "new_content": raw_slot + "\n",
            }

    return None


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
        template = parent.prompt("meta/meta_reflect.md")
        prompt = self._proposal_prompt(parent, slot, stats, history, template)
        delimiter_mode = (SLOT_BEGIN in template and SLOT_END in template)
        use_json_mode = not delimiter_mode
        messages = [{"role": "user", "content": prompt}]

        resp = self.llm.chat(self.role, messages, call_tag, json_mode=use_json_mode)
        obj = parse_meta_proposal(resp.content)
        total_cost = resp.cost_rmb
        from_cache = resp.from_cache
        if obj is None:
            if delimiter_mode:
                fix_instr = (
                    "Your reply was missing either the JSON metadata object "
                    "(with keys ['bottleneck', 'rationale', 'prediction']) or the raw slot content "
                    f"wrapped between {SLOT_BEGIN} and {SLOT_END}. "
                    "Return ONLY the JSON metadata object followed immediately by "
                    f"{SLOT_BEGIN}\\n<complete raw slot content>\\n{SLOT_END}."
                )
            else:
                fix_instr = (
                    f"Your reply was not a valid JSON object with keys {list(self.required_keys)}. "
                    "Return ONLY the corrected JSON object."
                )
            fix_messages = messages + [
                {"role": "assistant", "content": resp.content},
                {"role": "user", "content": fix_instr},
            ]
            resp2 = self.llm.chat(self.role, fix_messages, call_tag + "#fix", json_mode=use_json_mode, temperature=0.0)
            total_cost += resp2.cost_rmb
            from_cache = from_cache and resp2.from_cache
            obj = parse_meta_proposal(resp2.content)
            if obj is None:
                raise LLMError(f"{self.role}: could not obtain valid proposal (keys {self.required_keys})")

        self.tracer.log("agent_reply", role=self.role, tag=call_tag, output=obj, cost_rmb=total_cost,
                        from_cache=from_cache)
        pred = obj.get("prediction") if isinstance(obj.get("prediction"), dict) else {}
        return Patch(parent_version=parent.version, slot=slot, new_content=str(obj.get("new_content", "")),
                     bottleneck=str(obj.get("bottleneck", ""))[:600], rationale=str(obj.get("rationale", ""))[:600],
                     prediction=pred)
