"""Agent base class: template rendering, JSON chat, tracing."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from alphagodel.core.llm import LLMClient
from alphagodel.core.tracelog import NullTracer, TraceLogger

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
FIXED_PROMPTS_DIR = Path(__file__).parent / "prompts"


def render(template: str, **values: Any) -> str:
    """Single-pass ``{{name}}`` substitution. Inserted values are NOT re-scanned (safe for nested templates).
    Unknown placeholders are left untouched."""

    def sub(m: re.Match) -> str:
        k = m.group(1)
        if k not in values:
            return m.group(0)
        v = values[k]
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1, default=str)

    return _PLACEHOLDER.sub(sub, template)


def fixed_prompt(name: str) -> str:
    """Non-genome prompts (curator, portfolio manager) shipped with the package."""
    return (FIXED_PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


class BaseAgent:
    role: str = "base"
    required_keys: Tuple[str, ...] = ()

    def __init__(self, llm: LLMClient, tracer: Optional[TraceLogger] = None):
        self.llm = llm
        self.tracer = tracer or NullTracer()

    def ask(self, prompt: str, call_tag: str, history: Optional[List[Dict[str, str]]] = None,
            required_keys: Optional[Tuple[str, ...]] = None) -> Dict[str, Any]:
        messages = list(history or []) + [{"role": "user", "content": prompt}]
        obj, resp = self.llm.chat_json(self.role, messages, call_tag, required_keys or self.required_keys)
        self.tracer.log("agent_reply", role=self.role, tag=call_tag, output=obj, cost_rmb=resp.cost_rmb,
                        from_cache=resp.from_cache)
        return obj
