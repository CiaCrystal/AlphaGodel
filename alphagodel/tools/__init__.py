"""ReAct tool registry for the Diagnostician (protected, hash-locked).

A tool is a function ``fn(ctx: ToolContext, **args) -> dict`` registered with ``@tool``. Results must be
small, strictly JSON-serialisable dicts (finite rounded numbers, no NaN/Inf) because they are fed back
into the LLM context.

Owner: P4. Status: Implemented and verified on synthetic + real Qlib INNER segments.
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
    optional: bool = False


TOOL_REGISTRY: Dict[str, ToolSpec] = {}


def tool(name: str, description: str, params: Dict[str, str] | None = None, optional: bool = False):
    def deco(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
        TOOL_REGISTRY[name] = ToolSpec(name, description, params or {}, fn, optional=optional)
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
    """Invoke a registered tool safely; returns a strict JSON-serialisable dict (error key on failure)."""
    _ensure_loaded()
    if name not in TOOL_REGISTRY:
        return {"error": f"unknown tool '{name}'", "available": sorted(TOOL_REGISTRY)}
    if args is not None and not isinstance(args, dict):
        return {"error": f"bad arguments for {name}: action_input must be a JSON object"}
    try:
        out = TOOL_REGISTRY[name].fn(ctx, **(args or {}))
        if not isinstance(out, dict):
            return {"error": f"tool {name} returned non-dict ({type(out).__name__})"}
        json.dumps(out, allow_nan=False)  # enforce finite values (rejects NaN / Infinity)
        return out
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # never crash the ReAct loop; never mask errors as valid metrics
        return {"error": f"{type(e).__name__}: {e}"}


def _ensure_loaded() -> None:
    # importing the modules registers the tools
    from alphagodel.tools import (  # noqa: F401
        cost_tools, cross_section_tools, crowding_tools, ic_tools, macro_tools, regime_tools,
    )
