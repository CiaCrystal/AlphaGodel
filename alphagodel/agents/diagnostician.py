"""Diagnostician: ReAct loop over the IC-decay toolbox (80-90 tier: dynamic tool calling)."""
from __future__ import annotations

import json
from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, render
from alphagodel.meta.genome import Genome
from alphagodel.schemas import DECAY_TYPES, Diagnosis, FactorReport
from alphagodel.tools import call_tool, describe_tools
from alphagodel.tools.context import ToolContext


class Diagnostician(BaseAgent):
    role = "diagnostician"

    def diagnose(self, genome: Genome, report: FactorReport, ctx: ToolContext, call_tag: str,
                 max_steps: int = 3) -> Diagnosis:
        """``max_steps=0`` = ablation E3c (diagnose from the report only, no tool calls)."""
        tools_txt = describe_tools() if max_steps > 0 else "(no tools available in this run: answer with the final diagnosis directly)"
        prompt = render(genome.prompt("prompts/diagnostician.md"), report=report.to_dict(), tools=tools_txt)
        prompt += f"\n\nYou may make at most {max_steps} tool calls."
        history: List[Dict[str, str]] = []
        msg = prompt
        evidence_log: List[Dict[str, Any]] = []
        for step in range(max_steps + 1):
            obj = self.ask(msg, f"{call_tag}/s{step}", history=history, required_keys=())
            if "final" in obj and isinstance(obj["final"], dict):
                return self._final(report.fid, obj["final"], evidence_log)
            action = obj.get("action")
            if not action or step >= max_steps:
                break
            args = obj.get("action_input") or {}
            obs = call_tool(str(action), args if isinstance(args, dict) else {}, ctx)
            evidence_log.append({"tool": action, "args": args, "observation": obs})
            self.tracer.log("tool_call", role=self.role, tag=call_tag, tool=action, args=args, observation=obs)
            history += [{"role": "user", "content": msg}, {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)}]
            msg = "Observation: " + json.dumps(obs, ensure_ascii=False)
        # force a final answer
        history += [{"role": "user", "content": msg}]
        obj = self.ask("No tool calls left. Return {\"final\": {...}} now.", f"{call_tag}/final", history=history,
                       required_keys=("final",))
        return self._final(report.fid, obj.get("final") or {}, evidence_log)

    @staticmethod
    def _final(fid: str, f: Dict[str, Any], evidence_log: List[Dict[str, Any]]) -> Diagnosis:
        dt = f.get("decay_type", "no_signal")
        ev = f.get("evidence") or []
        return Diagnosis(
            fid=fid,
            decay_type=dt if dt in DECAY_TYPES else "no_signal",
            evidence=(ev if isinstance(ev, list) else [ev]) + [{"_tool_trace": [e["tool"] for e in evidence_log]}],
            narrative=str(f.get("narrative", ""))[:800],
            fix_suggestion=str(f.get("fix_suggestion", ""))[:400],
        )
