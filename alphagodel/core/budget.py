"""LLM spend ledger with hard per-experiment caps.

Every real API call is recorded (tokens split into cache-hit / cache-miss / output) together with its
RMB cost. When an experiment's cap would be exceeded, ``BudgetExceeded`` is raised and the caller is
expected to checkpoint and exit. The ledger is append-only JSONL so crashed runs resume correctly.

Owner: P3. Fully implemented; see tests/test_budget.py.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    cached_tokens: int = 0          # prompt tokens served from the provider's prefix cache
    completion_tokens: int = 0

    @property
    def miss_tokens(self) -> int:
        return max(0, self.prompt_tokens - self.cached_tokens)


@dataclass
class PriceTable:
    """RMB per 1M tokens."""
    input_cache_hit: float
    input_cache_miss: float
    output: float

    @classmethod
    def from_config(cls, cfg: dict) -> "PriceTable":
        p = cfg["llm"]["price_rmb_per_m"]
        return cls(p["input_cache_hit"], p["input_cache_miss"], p["output"])

    def cost(self, u: Usage) -> float:
        return (
            u.cached_tokens * self.input_cache_hit
            + u.miss_tokens * self.input_cache_miss
            + u.completion_tokens * self.output
        ) / 1e6


class BudgetLedger:
    def __init__(self, path: str | Path, experiment: str, cap_rmb: float, prices: PriceTable):
        self.path = Path(path)
        self.experiment = experiment
        self.cap_rmb = float(cap_rmb)
        self.prices = prices
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._spent = 0.0
        self._calls = 0
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("experiment") == experiment:
                    self._spent += rec["cost_rmb"]
                    self._calls += 1

    @classmethod
    def from_config(cls, cfg: dict, runs_dir: Optional[Path] = None) -> "BudgetLedger":
        exp = cfg["experiment"]
        key = exp.get("budget_key", exp["name"])
        cap = cfg["budget"]["per_experiment_rmb"].get(key, cfg["budget"]["total_rmb"])
        from alphagodel.config import resolve_path
        runs = runs_dir or resolve_path(cfg["project"]["runs_dir"])
        return cls(Path(runs) / "LEDGER.jsonl", exp["name"], cap, PriceTable.from_config(cfg))

    @property
    def spent(self) -> float:
        return self._spent

    @property
    def calls(self) -> int:
        return self._calls

    @property
    def remaining(self) -> float:
        return self.cap_rmb - self._spent

    def ensure_available(self, estimated_rmb: float = 0.0) -> None:
        if self._spent + estimated_rmb > self.cap_rmb:
            raise BudgetExceeded(
                f"[{self.experiment}] budget cap {self.cap_rmb:.2f} RMB reached "
                f"(spent {self._spent:.4f}, next call est. {estimated_rmb:.4f})"
            )

    def record(self, role: str, usage: Usage, model: str, meta: Optional[Dict] = None) -> float:
        cost = self.prices.cost(usage)
        rec = {
            "ts": time.time(), "experiment": self.experiment, "role": role, "model": model,
            **asdict(usage), "cost_rmb": cost, "meta": meta or {},
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._spent += cost
        self._calls += 1
        return cost
