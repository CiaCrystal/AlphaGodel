"""Deterministic offline LLM backend for tests, smoke runs and patch validation (zero cost).

Each role gets a canned but *schema-valid* reply. Expressions rotate through a small pool so the
inner loop exercises admission / redundancy paths.
"""
from __future__ import annotations

import itertools
import json
import re
from typing import Callable, Dict, List, Tuple

from alphagodel.core.budget import Usage

_EXPR_POOL = [
    "Mean($close, 5) / $close - 1",
    "-1 * Corr($close, $volume, 10)",
    "Std($close / Ref($close, 1) - 1, 20)",
    "($close - Min($low, 20)) / (Max($high, 20) - Min($low, 20) + 1e-12)",
    "Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
    "Slope($close, 20) / $close",
    "$open / Ref($close, 1) - 1",
    "($close - $vwap) / $vwap",
    "Mean(Abs($close / Ref($close, 1) - 1) / ($amount + 1e-12), 20)",
    "Max($close / Ref($close, 1) - 1, 20)",
    "Std($volume, 20) / (Mean($volume, 20) + 1e-12)",
    "Rsquare($close, 20) * Sign(Slope($close, 20))",
    "($high - $low) / $close",
    "Skew($close / Ref($close, 1) - 1, 20)",
    "Corr($close / Ref($close, 1), $volume / Ref($volume, 1), 10)",
    "EMA($close, 10) / Mean($close, 60) - 1",
]

SLOT_BEGIN, SLOT_END = "<<<SLOT_BEGIN>>>", "<<<SLOT_END>>>"


def _approx_tokens(s: str) -> int:
    return max(1, len(s) // 3)


class MockBackend:
    def __init__(self, responders: Dict[str, Callable[[List[Dict[str, str]]], str]] | None = None):
        self._counter = itertools.count()
        self._expr_counter = itertools.count()
        self.responders = {
            "researcher": self._researcher,
            "critic": self._critic,
            "engineer": self._engineer,
            "diagnostician": self._diagnostician,
            "curator": self._curator,
            "portfolio_manager": self._pm,
            "meta": self._meta,
        }
        self.responders.update(responders or {})
        self.calls: List[Tuple[str, int]] = []

    def complete(self, messages, model, temperature, max_tokens, json_mode, role):
        fn = self.responders.get(role)
        if fn is None:
            raise KeyError(f"MockBackend: no responder for role '{role}'")
        out = fn(messages)
        prompt = "".join(m["content"] for m in messages)
        self.calls.append((role, len(prompt)))
        return out, Usage(_approx_tokens(prompt), 0, _approx_tokens(out))

    # ------------------------------------------------------------------ roles
    def _researcher(self, messages):
        i = next(self._counter)
        return json.dumps({
            "hypothesis": f"Mock hypothesis #{i}: short-term overreaction reverses.",
            "mechanism": ["behavioral", "liquidity", "risk_premium"][i % 3],
            "expected_sign": -1 if i % 2 else 1,
            "data_needed": ["$close", "$volume"],
            "tags": ["mock"],
        })

    def _critic(self, messages):
        return json.dumps({"verdict": "PASS", "issues": [], "issue_tags": [], "suggestion": ""})

    def _engineer(self, messages):
        i = next(self._expr_counter)
        return json.dumps({"expression": _EXPR_POOL[i % len(_EXPR_POOL)], "explanation": "mock"})

    def _diagnostician(self, messages):
        text = messages[-1]["content"]
        if not text.startswith("Observation:") and "Tool calls are disabled" not in text and len(messages) <= 2:
            return json.dumps({"thought": "check yearly stability first", "action": "ic_by_year", "action_input": {}})
        return json.dumps({
            "final": {
                "decay_type": "healthy",
                "evidence": [{"tool": "ic_by_year", "key_numbers": "mock"}],
                "narrative": "mock: IC stable across years",
                "fix_suggestion": "",
            }
        })

    def _curator(self, messages):
        return json.dumps({"ops": [{"op": "ADD", "text": "mock lesson: prefer volume-normalised signals", "tag": "mock"}]})

    def _pm(self, messages):
        text = messages[-1]["content"] if messages else ""
        fids = re.findall(r'"fid"\s*:\s*"([^"]+)"', text)
        # Preserve order while deduplicating
        seen = set()
        ordered_fids = [f for f in fids if not (f in seen or seen.add(f))]
        rationale = (
            "mock_preset_workflow: combine non-empty library via linear_icir under equal-weight Top50"
            if ordered_fids
            else "mock: empty library -> explicit no-trade order"
        )
        return json.dumps({
            "factors": ordered_fids,
            "combiner": "linear_icir",
            "topk": 50,
            "n_drop": 5,
            "max_weight": 0.05,
            "rationale": rationale,
        })

    def _meta(self, messages):
        text = messages[-1]["content"]
        # Anchor to the LAST "## Diagnostics" section so self-edits of meta_reflect.md
        # (which itself contains "## Diagnostics" and SLOT_BEGIN/SLOT_END) keep the full slot intact.
        head = text.rsplit("## Diagnostics", 1)[0] if "## Diagnostics" in text else text
        b_idx = head.find(SLOT_BEGIN)
        e_idx = head.rfind(SLOT_END)
        content = head[b_idx + len(SLOT_BEGIN) : e_idx].strip("\n") if (b_idx != -1 and e_idx > b_idx) else ""
        slot_m = re.search(r"TARGET_SLOT:\s*(\S+)", text)
        slot = slot_m.group(1) if slot_m else "prompts/critic.md"
        suffix = "\n# mock patch\n" if slot.endswith(".py") else "\n<!-- mock patch -->\n"
        return json.dumps({
            "bottleneck": "mock bottleneck",
            "rationale": "mock rationale",
            "new_content": content + suffix,
            "prediction": {"metric": "admission_rate", "direction": "up", "target": 0.3},
        })
