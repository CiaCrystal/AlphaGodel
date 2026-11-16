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
    def __init__(
        self,
        path: str | Path,
        experiment: str,
        cap_rmb: float,
        prices: PriceTable,
        subcap_rmb: Optional[float] = None,
        task_key: Optional[str] = None,
    ):
        self.path = Path(path)
        self.experiment = experiment
        self.cap_rmb = float(cap_rmb)
        self.prices = prices
        self.subcap_rmb = float(subcap_rmb) if subcap_rmb is not None else None
        self.task_key = task_key
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._spent = 0.0
        self._calls = 0
        self._task_spent = 0.0
        self._task_calls = 0
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                cost = float(rec.get("cost_rmb", 0.0))
                if rec.get("experiment") == experiment:
                    self._spent += cost
                    self._calls += 1
                if self.task_key is not None:
                    rec_task = rec.get("task_key") or rec.get("meta", {}).get("task_key")
                    if rec_task == self.task_key or rec.get("experiment") == self.task_key:
                        self._task_spent += cost
                        self._task_calls += 1
                else:
                    self._task_spent = self._spent
                    self._task_calls = self._calls

    @classmethod
    def from_config(
        cls,
        cfg: dict,
        runs_dir: Optional[Path] = None,
        subcap_rmb: Optional[float] = None,
        task_key: Optional[str] = None,
    ) -> "BudgetLedger":
        exp = cfg["experiment"]
        key = exp.get("budget_key", exp["name"])
        cap = cfg["budget"]["per_experiment_rmb"].get(key, cfg["budget"]["total_rmb"])
        subcap = subcap_rmb if subcap_rmb is not None else cfg.get("budget", {}).get("task_subcap_rmb")
        t_key = task_key or exp.get("task_key") or cfg.get("budget", {}).get("task_key")
        from alphagodel.config import resolve_path
        runs = runs_dir or resolve_path(cfg["project"]["runs_dir"])
        return cls(
            Path(runs) / "LEDGER.jsonl",
            exp["name"],
            cap,
            PriceTable.from_config(cfg),
            subcap_rmb=subcap,
            task_key=t_key,
        )

    @property
    def spent(self) -> float:
        return self._spent

    @property
    def calls(self) -> int:
        return self._calls

    @property
    def task_spent(self) -> float:
        return self._task_spent if self.task_key is not None else self._spent

    @property
    def remaining(self) -> float:
        rem_exp = self.cap_rmb - self._spent
        if self.subcap_rmb is not None:
            rem_task = self.subcap_rmb - self.task_spent
            return min(rem_exp, rem_task)
        return rem_exp

    def ensure_available(self, estimated_rmb: float = 0.0) -> None:
        if self._spent + estimated_rmb > self.cap_rmb:
            raise BudgetExceeded(
                f"[{self.experiment}] budget cap {self.cap_rmb:.2f} RMB reached "
                f"(spent {self._spent:.4f}, next call est. {estimated_rmb:.4f})"
            )
        if self.subcap_rmb is not None:
            eff_task_spent = self._task_spent if self.task_key is not None else self._spent
            if eff_task_spent + estimated_rmb > self.subcap_rmb:
                label = f"task={self.task_key}" if self.task_key else f"exp={self.experiment}"
                raise BudgetExceeded(
                    f"[{label}] sub-budget cap {self.subcap_rmb:.2f} RMB reached "
                    f"(spent {eff_task_spent:.4f}, next call est. {estimated_rmb:.4f})"
                )

    def record(self, role: str, usage: Usage, model: str, meta: Optional[Dict] = None) -> float:
        cost = self.prices.cost(usage)
        m = meta.copy() if meta else {}
        if self.task_key and "task_key" not in m:
            m["task_key"] = self.task_key
        rec = {
            "ts": time.time(), "experiment": self.experiment, "role": role, "model": model,
            **asdict(usage), "cost_rmb": cost, "meta": m,
        }
        if self.task_key:
            rec["task_key"] = self.task_key
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._spent += cost
        self._calls += 1
        if self.task_key:
            self._task_spent += cost
            self._task_calls += 1
        else:
            self._task_spent = self._spent
            self._task_calls = self._calls
        return cost
