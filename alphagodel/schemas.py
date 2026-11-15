"""Shared data structures (the contracts between modules).

All dataclasses are JSON-serialisable through ``to_dict`` / ``from_dict`` so they can be written to
trace logs, the genome archive and the LLM cache. Changing a field here is an INTERFACE CHANGE:
update docs/design/02_architecture.md and docs/handoff/HANDOFF.md.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional

DECAY_TYPES = (
    "structural",              # IC trends down over years
    "regime",                  # IC depends on bull/bear, volatility or macro state
    "crowding",                # highly correlated with existing / well-known factors
    "turnover_cost",           # signal real but too fast -> eaten by costs
    "liquidity_concentrated",  # works only in a liquidity bucket
    "no_signal",               # no stable IC at all
    "healthy",
)

PLAN_MODES = ("explore", "refine", "combine")
CRITIC_VERDICTS = ("PASS", "REVISE", "REJECT")


class _Serde:
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)  # type: ignore[arg-type]

    @classmethod
    def from_dict(cls, d: Dict[str, Any]):
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class FactorCard(_Serde):
    """A factor's identity: hypothesis + expression + provenance."""
    fid: str
    hypothesis: str
    mechanism: str
    expression: str
    expected_sign: int                     # +1 / -1, falsifiable
    parent_fid: Optional[str] = None
    genome_version: str = "v0"
    debate_log_id: Optional[str] = None
    tags: List[str] = field(default_factory=list)


@dataclass
class FactorReport(_Serde):
    """Evaluator output. Only Factor-Train / Factor-Valid information - never Meta-Valid or Test."""
    fid: str
    ic_train: float = float("nan")
    icir_train: float = float("nan")
    rank_ic_train: float = float("nan")
    ic_valid: float = float("nan")
    icir_valid: float = float("nan")
    rank_ic_valid: float = float("nan")
    rank_icir_valid: float = float("nan")
    ic_by_year: Dict[str, float] = field(default_factory=dict)
    autocorr_1d: float = float("nan")
    max_corr_lib: float = 0.0
    max_corr_alpha158: float = 0.0
    ast_depth: int = 0
    n_ops: int = 0
    causality_ok: bool = True
    sign_consistent: bool = True
    error: Optional[str] = None


@dataclass
class Diagnosis(_Serde):
    fid: str
    decay_type: str = "healthy"
    evidence: List[Dict[str, Any]] = field(default_factory=list)  # [{"tool":..., "args":..., "key_numbers":...}]
    narrative: str = ""
    fix_suggestion: str = ""


@dataclass
class PlanAction(_Serde):
    mode: str = "explore"                  # explore | refine | combine
    direction: str = ""                    # free-text research direction for explore
    target_fids: List[str] = field(default_factory=list)
    note: str = ""


@dataclass
class AdmitDecision(_Serde):
    admit: bool
    reason: str = ""


@dataclass
class CriticVerdict(_Serde):
    verdict: str                           # PASS | REVISE | REJECT
    issues: List[str] = field(default_factory=list)
    suggestion: str = ""


@dataclass
class PortfolioOrder(_Serde):
    """Structured trading instruction produced by the Portfolio Manager agent."""
    factors: List[str]
    combiner: str = "linear_icir"          # linear_icir | lgbm
    topk: int = 50
    n_drop: int = 5
    max_weight: float = 0.05
    rationale: str = ""


@dataclass
class Patch(_Serde):
    """Meta-Agent output: replace ONE genome slot, with a falsifiable prediction."""
    parent_version: str
    slot: str
    new_content: str
    bottleneck: str = ""
    rationale: str = ""
    prediction: Dict[str, Any] = field(default_factory=dict)  # {"metric":..., "direction": "up|down", "target":...}


@dataclass
class GateResult(_Serde):
    accepted: bool
    t_stat: float
    tau_k: float
    mean_diff: float
    n_days: int
    turnover_ok: bool = True
    audit_clean: bool = True
    reason: str = ""


@dataclass
class GenomeRecord(_Serde):
    version: str
    parent: Optional[str]
    slot_changed: Optional[str]
    generation: int
    accepted: bool
    t_stat: float = float("nan")
    tau_k: float = float("nan")
    delta_rank_ic_meta: float = float("nan")  # scalar only; Meta-Agent never sees the daily series
    prediction: Dict[str, Any] = field(default_factory=dict)
    prediction_hit: Optional[bool] = None
    cost_rmb: float = 0.0
    audit_flags: List[str] = field(default_factory=list)
    status: str = "evaluated"              # evaluated | invalid | rolled_back | seed
    note: str = ""


@dataclass
class RoundLog(_Serde):
    """Summary of one inner-loop round (used for meta statistics)."""
    round_idx: int
    plan: Dict[str, Any]
    critic_verdicts: List[str] = field(default_factory=list)
    critic_issue_tags: List[str] = field(default_factory=list)
    dsl_errors: List[str] = field(default_factory=list)
    fid: Optional[str] = None
    decay_type: Optional[str] = None
    repaired: bool = False
    admitted: bool = False
    admit_reason: str = ""
    cost_rmb: float = 0.0


@dataclass
class InnerRunResult(_Serde):
    genome_version: str
    new_factors: List[Dict[str, Any]]      # FactorCard dicts that were admitted
    rounds: List[Dict[str, Any]]           # RoundLog dicts
    cost_rmb: float = 0.0
    n_llm_calls: int = 0
