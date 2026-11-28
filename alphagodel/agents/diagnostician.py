"""Diagnostician: ReAct loop over the IC-decay toolbox (80-90 tier: dynamic tool calling).

Owner: P4. Status: Implemented and verified with synthetic + real Qlib INNER ToolContext.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from alphagodel.agents.base import BaseAgent, render
from alphagodel.meta.genome import Genome
from alphagodel.schemas import DECAY_TYPES, Diagnosis, FactorReport
from alphagodel.tools import call_tool, describe_tools
from alphagodel.tools.context import ToolContext

DATA_SCALE_GUARDRAILS = (
    "Data & Epistemic Guardrails (immutable kernel contract):\n"
    "- $open/$high/$low/$close/$vwap are backward-adjusted prices normalised to 1.0 on each stock's first valid day "
    "(NOT nominal RMB share prices; never diagnose 'low-priced / penny stock' effects).\n"
    "- $volume is inversely scaled by $factor and free-float shares do not exist in the dataset; $amount/$close and "
    "$volume/$close are NOT float turnover rates. Liquidity buckets use Mean($amount, 20) trading value.\n"
    "- macro_ic_link (PMI, M2_YOY, TSF_INC [monthly increment in 100M CNY, not YoY], CPI_YOY) reports ex-post "
    "descriptive association under whole-month publication lag (no vintage revisions), NOT causal proof, and macro "
    "names are NOT Qlib DSL fields. Any fix_suggestion must use valid stock DSL fields within AST depth <= 6."
)


class Diagnostician(BaseAgent):
    role = "diagnostician"

    def diagnose(
        self,
        genome: Genome,
        report: FactorReport,
        ctx: ToolContext,
        call_tag: str,
        max_steps: int = 3,
    ) -> Diagnosis:
        """``max_steps=0`` = ablation E3c (diagnose from the report only, no tool calls)."""
        tools_txt = (
            describe_tools()
            if max_steps > 0
            else "(no tools available in this run: answer with the final diagnosis directly)"
        )
        prompt = render(genome.prompt("prompts/diagnostician.md"), report=report.to_dict(), tools=tools_txt)
        prompt += f"\n\n{DATA_SCALE_GUARDRAILS}"
        evidence_log: List[Dict[str, Any]] = []
        if max_steps <= 0:
            prompt += "\n\nTool calls are disabled (max_steps=0). Return {\"final\": {...}} directly."
            obj = self.ask(prompt, f"{call_tag}/s0", history=[], required_keys=("final",))
            return self._final(report.fid, obj.get("final") or {}, evidence_log)

        prompt += f"\n\nYou may make at most {max_steps} tool calls."
        history: List[Dict[str, str]] = []
        msg = prompt
        for step in range(max_steps + 1):
            obj = self.ask(msg, f"{call_tag}/s{step}", history=history, required_keys=())
            if "final" in obj and isinstance(obj["final"], dict):
                return self._final(report.fid, obj["final"], evidence_log)
            action = obj.get("action")
            if not action or step >= max_steps:
                history += [
                    {"role": "user", "content": msg},
                    {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)},
                ]
                break
            raw_args = obj.get("action_input")
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args)
                except Exception:
                    raw_args = {}
            args = raw_args if isinstance(raw_args, dict) else {}
            obs = call_tool(str(action), args, ctx)
            evidence_log.append({"tool": str(action), "args": args, "observation": obs})
            self.tracer.log("tool_call", role=self.role, tag=call_tag, step=step,
                            tool=str(action), args=args, observation=obs)
            history += [
                {"role": "user", "content": msg},
                {"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)},
            ]
            msg = "Observation: " + json.dumps(obs, ensure_ascii=False)
        # force a final answer when tool budget is exhausted
        obj = self.ask(
            "No tool calls left. Return {\"final\": {...}} now.",
            f"{call_tag}/final",
            history=history,
            required_keys=("final",),
        )
        return self._final(report.fid, obj.get("final") or {}, evidence_log)

    @staticmethod
    def _final(fid: str, f: Dict[str, Any], evidence_log: List[Dict[str, Any]]) -> Diagnosis:
        dt = f.get("decay_type", "no_signal")
        ev = f.get("evidence") or []
        ev_list = list(ev) if isinstance(ev, list) else [ev]
        return Diagnosis(
            fid=fid,
            decay_type=dt if dt in DECAY_TYPES else "no_signal",
            evidence=ev_list + [{"_tool_trace": [e["tool"] for e in evidence_log]}],
            narrative=str(f.get("narrative", ""))[:800],
            fix_suggestion=str(f.get("fix_suggestion", ""))[:400],
        )
