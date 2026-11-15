"""ReAct tool registry for the Diagnostician (protected, hash-locked).

A tool is a function ``fn(ctx: ToolContext, **args) -> dict`` registered with ``@tool``. Results must be
small JSON-serialisable dicts (rounded numbers) because they are fed back into the LLM context.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict

from alphagodel.tools.context import ToolContext


@dataclass
class ToolSpec:
    name: str
    description: str
    params: Dict[str, str]          # param -> short description (with default)
    fn: Callable[..., Dict[str, Any]]


TOOL_REGISTRY: Dict[str, ToolSpec] = {}


def tool(name: str, description: str, params: Dict[str, str] | None = None):
    def deco(fn):
        TOOL_REGISTRY[name] = ToolSpec(name, description, params or {}, fn)
        return fn
    return deco


def describe_tools() -> str:
    """Stable, cache-friendly tool description block for the diagnostician prompt."""
    _ensure_loaded()
    lines = []
    for name in sorted(TOOL_REGISTRY):
        s = TOOL_REGISTRY[name]
        ps = ", ".join(f"{k}: {v}" for k, v in s.params.items()) or "none"
        lines.append(f"- {name}({ps}): {s.description}")
    return "\n".join(lines)


def call_tool(name: str, args: Dict[str, Any], ctx: ToolContext) -> Dict[str, Any]:
    _ensure_loaded()
    if name not in TOOL_REGISTRY:
        return {"error": f"unknown tool '{name}'", "available": sorted(TOOL_REGISTRY)}
    try:
        out = TOOL_REGISTRY[name].fn(ctx, **(args or {}))
        json.dumps(out)  # must be serialisable
        return out
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # never crash the ReAct loop
        return {"error": f"{type(e).__name__}: {e}"}


def _ensure_loaded() -> None:
    # importing the modules registers the tools
    from alphagodel.tools import (  # noqa: F401
        cost_tools, cross_section_tools, crowding_tools, ic_tools, macro_tools, regime_tools,
    )
