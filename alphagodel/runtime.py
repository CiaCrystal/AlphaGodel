"""Wiring helpers shared by scripts: build all components of an experiment from a config.

Keeps scripts thin and makes the dependency graph explicit:

    cfg -> ledger, tracer, llm -> evaluator (INNER) -> tool ctx factory -> InnerLoop factory
                                 -> MetaScorer (GATE) -> OuterLoop
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from alphagodel.config import cfg_get, resolve_path
from alphagodel.core.budget import BudgetLedger
from alphagodel.core.llm import LLMClient, build_client
from alphagodel.core.tracelog import TraceLogger
from alphagodel.meta.genome import Genome
from alphagodel.playbook import Playbook


@dataclass
class Runtime:
    cfg: dict
    run_dir: Path
    tracer: TraceLogger
    ledger: Optional[BudgetLedger]
    llm: LLMClient


def make_runtime(cfg: dict, mock: bool = False, replay: bool = False, run_name: Optional[str] = None) -> Runtime:
    exp = cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / (run_name or exp)
    run_dir.mkdir(parents=True, exist_ok=True)
    tracer = TraceLogger(run_dir / "trace.jsonl", {"exp": exp})
    ledger = None if (mock or replay) else BudgetLedger.from_config(cfg)
    llm = build_client(cfg, run_dir / "llm_cache.jsonl", ledger, tracer, mock=mock, replay=replay)
    return Runtime(cfg, run_dir, tracer, ledger, llm)


def make_inner_factory(rt: Runtime, evaluator: Any, tool_ctx_factory: Callable) -> Callable[[Genome, Playbook], Any]:
    from alphagodel.agents.inner_loop import InnerLoop

    def factory(genome: Genome, playbook: Playbook):
        return InnerLoop(rt.cfg, genome, rt.llm, evaluator, tool_ctx_factory, rt.tracer, playbook)

    return factory


def make_qlib_components(cfg: dict):
    """Real (Qlib-backed) evaluator, tool-context factory and Meta-Valid scorer."""
    from alphagodel.core.composite import MetaScorer
    from alphagodel.core.data import AccessLevel, DataAccess
    from alphagodel.core.evaluator import Evaluator
    from alphagodel.tools.context import ToolContext

    inner_data = DataAccess(cfg, AccessLevel.INNER)
    evaluator = Evaluator(cfg, inner_data)

    def tool_ctx_factory(expr: str, lib_exprs: Dict[str, str]):
        return ToolContext.from_data(cfg, inner_data, expr, lib_exprs)

    scorer = MetaScorer(cfg, DataAccess(cfg, AccessLevel.GATE))
    return evaluator, tool_ctx_factory, scorer.score


def make_smoke_run(cfg: dict, evaluator: Any, tool_ctx_factory: Callable, tmp_dir: Path) -> Callable[[Genome], List[str]]:
    """Validation stage 4: run 1 inner round of a candidate genome with the offline MockBackend (zero cost)."""
    from alphagodel.agents.inner_loop import InnerLoop
    from alphagodel.library import FactorLibrary

    def smoke(genome: Genome) -> List[str]:
        mock_llm = build_client(cfg, tmp_dir / f"smoke_{genome.version}.jsonl", None, None, mock=True)
        inner = InnerLoop(cfg, genome, mock_llm, evaluator, tool_ctx_factory, None, Playbook())
        res, _ = inner.run(FactorLibrary(), 1, seed=0, tag=f"smoke/{genome.version}")
        return [] if res.rounds else ["smoke run produced no round log"]

    return smoke
