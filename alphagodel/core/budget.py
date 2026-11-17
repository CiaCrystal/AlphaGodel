"""LLM spend ledger with hard per-budget-key, per-task, and total caps + atomic reservations.

Every real API call reserves its conservative worst-case RMB cost BEFORE transmitting any request and
settles actual token usage (cache-hit / cache-miss / output) upon completion. Unbilled transport errors
release their reservation; uncertain-billing failures (timeouts, 5xx, mid-flight drops) retain the
conservative reservation so retries or concurrent clients can never silently overspend.

Persists ``budget_key``, ``experiment``, and ``task_key`` separately while preserving read-only
compatibility with the 93 historical T02 records (mapped via ``LEGACY_TASK_TO_BUDGET_KEY``; unknown
unattributable legacy records fail closed rather than defaulting to 0 spend).

Owner: P3 (repaired in T02R). See tests/test_budget.py and tests/test_t02r_regressions.py.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, Optional, Tuple


class BudgetExceeded(RuntimeError):
    pass


class BudgetAttributionError(BudgetExceeded):
    """Raised when a ledger record cannot be safely attributed to a budget bucket (fail closed)."""


# Explicit historical attribution map verified against runs/REGISTRY.md (R003, R003b, R004..R007):
# All 93 pre-T02R records carry task_key="t02" (17 experiment="dev", 76 experiment="baseline_fixed_v0")
# and were executed under the "dev" budget cap (8.0 RMB) with task subcap 1.00 RMB.
LEGACY_TASK_TO_BUDGET_KEY: Dict[str, str] = {
    "t02": "dev",
}

_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: Dict[str, threading.RLock] = {}


def _get_process_lock(canonical_path: str) -> threading.RLock:
    with _PROCESS_LOCKS_GUARD:
        lk = _PROCESS_LOCKS.get(canonical_path)
        if lk is None:
            lk = threading.RLock()
            _PROCESS_LOCKS[canonical_path] = lk
        return lk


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
        return cls(float(p["input_cache_hit"]), float(p["input_cache_miss"]), float(p["output"]))

    def cost(self, u: Usage) -> float:
        return (
            u.cached_tokens * self.input_cache_hit
            + u.miss_tokens * self.input_cache_miss
            + u.completion_tokens * self.output
        ) / 1e6


def resolve_record_keys(
    rec: Dict[str, Any],
    known_budget_keys: Optional[Iterable[str]] = None,
) -> Tuple[str, str, Optional[str]]:
    """Return ``(budget_key, experiment, task_key)`` for a ledger record, failing closed if unattributable."""
    known = set(known_budget_keys) if known_budget_keys is not None else None
    meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
    raw_task = rec.get("task_key") or meta.get("task_key")
    task_key = str(raw_task).strip() if raw_task is not None and str(raw_task).strip() else None

    raw_exp = rec.get("experiment")
    exp_name = str(raw_exp).strip() if raw_exp is not None and str(raw_exp).strip() else ""

    raw_bkey = rec.get("budget_key")
    bkey = str(raw_bkey).strip() if raw_bkey is not None and str(raw_bkey).strip() else ""

    if bkey:
        if known is not None and bkey not in known:
            raise BudgetAttributionError(
                f"Ledger record carries unknown budget_key={bkey!r} (known={sorted(known)}); refusing to ignore spend."
            )
        return bkey, (exp_name or bkey), task_key

    # Legacy record without explicit budget_key
    if task_key and task_key in LEGACY_TASK_TO_BUDGET_KEY:
        mapped_bkey = LEGACY_TASK_TO_BUDGET_KEY[task_key]
        if known is not None and mapped_bkey not in known:
            raise BudgetAttributionError(
                f"Legacy task_key={task_key!r} maps to {mapped_bkey!r}, which is absent from known={sorted(known)}."
            )
        return mapped_bkey, (exp_name or mapped_bkey), task_key

    if exp_name:
        if known is None or exp_name in known:
            return exp_name, exp_name, task_key
        raise BudgetAttributionError(
            f"Unattributable legacy ledger record (experiment={exp_name!r}, task_key={task_key!r}) has no explicit "
            f"budget_key and does not match any known budget bucket {sorted(known)}; failing closed."
        )

    raise BudgetAttributionError("Ledger record missing both 'budget_key' and 'experiment'; failing closed.")


class BudgetLedger:
    def __init__(
        self,
        path: str | Path,
        experiment: str,
        cap_rmb: float,
        prices: PriceTable,
        subcap_rmb: Optional[float] = None,
        task_key: Optional[str] = None,
        budget_key: Optional[str] = None,
        known_budget_keys: Optional[Iterable[str]] = None,
        total_cap_rmb: Optional[float] = None,
    ):
        self.path = Path(path)
        self._canonical = str(self.path.resolve())
        self.experiment = str(experiment).strip()
        if not self.experiment:
            raise ValueError("experiment name must be non-empty")
        self.budget_key = str(budget_key).strip() if budget_key is not None else self.experiment
        if not self.budget_key:
            raise ValueError("budget_key must be non-empty")
        self.cap_rmb = float(cap_rmb)
        self.prices = prices
        self.subcap_rmb = float(subcap_rmb) if subcap_rmb is not None else None
        self.task_key = str(task_key).strip() if task_key is not None and str(task_key).strip() else None
        self.known_budget_keys = (
            frozenset(str(k) for k in known_budget_keys) if known_budget_keys is not None else None
        )
        if self.known_budget_keys is not None and self.budget_key not in self.known_budget_keys:
            raise BudgetAttributionError(
                f"Configured budget_key={self.budget_key!r} is not in per_experiment_rmb={sorted(self.known_budget_keys)}"
            )
        self.total_cap_rmb = float(total_cap_rmb) if total_cap_rmb is not None else None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path = Path(f"{self.path}.lock")
        self._res_path = Path(f"{self.path}.reservations.json")
        self._proc_lock = _get_process_lock(self._canonical)

        self._budget_spent = 0.0
        self._budget_calls = 0
        self._experiment_spent = 0.0
        self._experiment_calls = 0
        self._task_spent = 0.0
        self._task_calls = 0
        self._total_spent = 0.0
        self._total_calls = 0
        self._by_budget_key: Dict[str, float] = {}
        self._by_experiment: Dict[str, float] = {}
        self._by_task_key: Dict[str, float] = {}
        self._reserved_budget = 0.0
        self._reserved_task = 0.0
        self._reserved_total = 0.0

        self._refresh_unlocked()

    @classmethod
    def from_config(
        cls,
        cfg: dict,
        runs_dir: Optional[Path] = None,
        subcap_rmb: Optional[float] = None,
        task_key: Optional[str] = None,
    ) -> "BudgetLedger":
        exp = cfg["experiment"]
        exp_name = str(exp["name"])
        per_exp = cfg["budget"]["per_experiment_rmb"]
        key = str(exp.get("budget_key") or exp_name)
        if key not in per_exp:
            raise BudgetAttributionError(
                f"Experiment {exp_name!r} specifies unknown budget_key={key!r} (valid={sorted(per_exp.keys())})"
            )
        cap = float(per_exp[key])
        total_cap = cfg["budget"].get("total_rmb")
        subcap = subcap_rmb if subcap_rmb is not None else cfg.get("budget", {}).get("task_subcap_rmb")
        t_key = task_key or exp.get("task_key") or cfg.get("budget", {}).get("task_key")
        from alphagodel.config import resolve_path

        runs = runs_dir or resolve_path(cfg["project"]["runs_dir"])
        return cls(
            Path(runs) / "LEDGER.jsonl",
            experiment=exp_name,
            cap_rmb=cap,
            prices=PriceTable.from_config(cfg),
            subcap_rmb=subcap,
            task_key=t_key,
            budget_key=key,
            known_budget_keys=per_exp.keys(),
            total_cap_rmb=total_cap,
        )

    # ------------------------------------------------------------------ locking & state sync
    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Acquire both thread-reentrant process lock and cross-process flock."""
        with self._proc_lock:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._lock_path, "a+", encoding="utf-8") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)

    def _read_reservations_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not self._res_path.exists():
            return {}
        raw = self._res_path.read_text(encoding="utf-8").strip()
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            res = data.get("reservations", {})
            if not isinstance(res, dict):
                raise ValueError("reservations must be dict")
            return res
        except Exception as e:
            raise BudgetAttributionError(f"Corrupt reservation state at {self._res_path}: {e}") from e

    def _write_reservations_unlocked(self, reservations: Dict[str, Dict[str, Any]]) -> None:
        if not reservations:
            if self._res_path.exists():
                self._res_path.unlink()
            return
        tmp = Path(f"{self._res_path}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps({"reservations": reservations}, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self._res_path)

    def _refresh_unlocked(self) -> Dict[str, Dict[str, Any]]:
        b_spent = 0.0
        b_calls = 0
        e_spent = 0.0
        e_calls = 0
        t_spent = 0.0
        t_calls = 0
        tot_spent = 0.0
        tot_calls = 0
        by_b: Dict[str, float] = {}
        by_e: Dict[str, float] = {}
        by_t: Dict[str, float] = {}

        if self.path.exists():
            for lineno, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception as e:
                    raise BudgetAttributionError(f"Corrupt JSON in ledger {self.path}:{lineno}: {e}") from e
                if "cost_rmb" not in rec:
                    raise BudgetAttributionError(f"Missing cost_rmb in ledger {self.path}:{lineno}")
                cost = float(rec["cost_rmb"])
                if not math.isfinite(cost) or cost < 0.0:
                    raise BudgetAttributionError(f"Invalid cost_rmb={cost!r} in ledger {self.path}:{lineno}")

                rec_bkey, rec_exp, rec_task = resolve_record_keys(rec, self.known_budget_keys)
                tot_spent += cost
                tot_calls += 1
                by_b[rec_bkey] = by_b.get(rec_bkey, 0.0) + cost
                by_e[rec_exp] = by_e.get(rec_exp, 0.0) + cost
                if rec_task:
                    by_t[rec_task] = by_t.get(rec_task, 0.0) + cost

                if rec_bkey == self.budget_key:
                    b_spent += cost
                    b_calls += 1
                if rec_exp == self.experiment:
                    e_spent += cost
                    e_calls += 1
                if self.task_key is not None:
                    if rec_task == self.task_key or rec_exp == self.task_key:
                        t_spent += cost
                        t_calls += 1

        if self.task_key is None:
            t_spent = b_spent
            t_calls = b_calls

        reservations = self._read_reservations_unlocked()
        res_b = 0.0
        res_t = 0.0
        res_tot = 0.0
        for r in reservations.values():
            amt = float(r.get("amount_rmb", 0.0))
            if not math.isfinite(amt) or amt < 0.0:
                raise BudgetAttributionError(f"Invalid reserved amount_rmb={amt!r}")
            res_tot += amt
            if r.get("budget_key") == self.budget_key:
                res_b += amt
            if self.task_key is not None:
                if r.get("task_key") == self.task_key or r.get("experiment") == self.task_key:
                    res_t += amt

        if self.task_key is None:
            res_t = res_b

        self._budget_spent = b_spent
        self._budget_calls = b_calls
        self._experiment_spent = e_spent
        self._experiment_calls = e_calls
        self._task_spent = t_spent
        self._task_calls = t_calls
        self._total_spent = tot_spent
        self._total_calls = tot_calls
        self._by_budget_key = by_b
        self._by_experiment = by_e
        self._by_task_key = by_t
        self._reserved_budget = res_b
        self._reserved_task = res_t
        self._reserved_total = res_tot
        return reservations

    # ------------------------------------------------------------------ properties & summaries
    @property
    def spent(self) -> float:
        """Committed spend on the active ``budget_key`` (refreshed from disk)."""
        self._refresh_unlocked()
        return self._budget_spent

    @property
    def budget_spent(self) -> float:
        self._refresh_unlocked()
        return self._budget_spent

    @property
    def experiment_spent(self) -> float:
        """Committed spend tagged with this specific ``experiment`` name."""
        self._refresh_unlocked()
        return self._experiment_spent

    @property
    def reserved(self) -> float:
        """Active in-flight reserved RMB on this ``budget_key``."""
        self._refresh_unlocked()
        return self._reserved_budget

    @property
    def calls(self) -> int:
        self._refresh_unlocked()
        return self._budget_calls

    @property
    def experiment_calls(self) -> int:
        self._refresh_unlocked()
        return self._experiment_calls

    @property
    def task_calls(self) -> int:
        self._refresh_unlocked()
        return self._task_calls

    @property
    def task_spent(self) -> float:
        self._refresh_unlocked()
        return self._task_spent if self.task_key is not None else self._budget_spent

    @property
    def remaining(self) -> float:
        self._refresh_unlocked()
        rem_b = self.cap_rmb - (self._budget_spent + self._reserved_budget)
        if self.subcap_rmb is not None:
            eff_task = (self._task_spent + self._reserved_task) if self.task_key is not None else (
                self._budget_spent + self._reserved_budget
            )
            rem_b = min(rem_b, self.subcap_rmb - eff_task)
        if self.total_cap_rmb is not None:
            rem_b = min(rem_b, self.total_cap_rmb - (self._total_spent + self._reserved_total))
        return rem_b

    def summary_by_keys(self) -> Dict[str, Any]:
        """Return auditable three-dimensional spend breakdown without modifying ledger files."""
        self._refresh_unlocked()
        return {
            "total_rmb": self._total_spent,
            "total_calls": self._total_calls,
            "reserved_total_rmb": self._reserved_total,
            "by_budget_key": dict(self._by_budget_key),
            "by_experiment": dict(self._by_experiment),
            "by_task_key": dict(self._by_task_key),
        }

    # ------------------------------------------------------------------ cap enforcement & reservations
    def _check_caps_unlocked(self, estimated_rmb: float) -> None:
        est = float(estimated_rmb)
        if not math.isfinite(est) or est < 0.0:
            raise BudgetExceeded(f"Invalid estimated cost {estimated_rmb!r}")
        used_b = self._budget_spent + self._reserved_budget
        if used_b + est > self.cap_rmb + 1e-12:
            raise BudgetExceeded(
                f"[budget_key={self.budget_key} exp={self.experiment}] budget cap {self.cap_rmb:.4f} RMB reached "
                f"(spent {self._budget_spent:.6f} + reserved {self._reserved_budget:.6f}, next est. {est:.6f})"
            )
        if self.subcap_rmb is not None:
            eff_task = (self._task_spent + self._reserved_task) if self.task_key is not None else used_b
            if eff_task + est > self.subcap_rmb + 1e-12:
                label = f"task={self.task_key}" if self.task_key else f"budget_key={self.budget_key}"
                raise BudgetExceeded(
                    f"[{label}] sub-budget cap {self.subcap_rmb:.2f} RMB reached "
                    f"(spent+reserved {eff_task:.6f}, next call est. {est:.6f})"
                )
        if self.total_cap_rmb is not None:
            used_tot = self._total_spent + self._reserved_total
            if used_tot + est > self.total_cap_rmb + 1e-12:
                raise BudgetExceeded(
                    f"[total] global budget cap {self.total_cap_rmb:.2f} RMB reached "
                    f"(spent+reserved {used_tot:.6f}, next call est. {est:.6f})"
                )

    def ensure_available(self, estimated_rmb: float = 0.0) -> None:
        with self._locked():
            self._refresh_unlocked()
            self._check_caps_unlocked(estimated_rmb)

    def reserve(self, worst_case_rmb: float, role: str = "", meta: Optional[Dict[str, Any]] = None) -> str:
        """Atomically check caps and persist an in-flight reservation before an API call."""
        with self._locked():
            reservations = self._refresh_unlocked()
            self._check_caps_unlocked(worst_case_rmb)
            res_id = uuid.uuid4().hex
            reservations[res_id] = {
                "budget_key": self.budget_key,
                "experiment": self.experiment,
                "task_key": self.task_key,
                "amount_rmb": float(worst_case_rmb),
                "role": role,
                "pid": os.getpid(),
                "ts": time.time(),
                "meta": dict(meta or {}),
            }
            self._write_reservations_unlocked(reservations)
            self._refresh_unlocked()
            return res_id

    def release(self, res_id: str) -> None:
        """Release a reservation ONLY when provably zero remote billing occurred."""
        with self._locked():
            reservations = self._read_reservations_unlocked()
            if res_id in reservations:
                reservations.pop(res_id)
                self._write_reservations_unlocked(reservations)
            self._refresh_unlocked()

    def _append_record_unlocked(
        self,
        role: str,
        usage: Usage,
        model: str,
        cost: float,
        meta: Optional[Dict[str, Any]] = None,
        billing_status: str = "settled",
    ) -> None:
        m = meta.copy() if meta else {}
        if self.task_key and "task_key" not in m:
            m["task_key"] = self.task_key
        rec: Dict[str, Any] = {
            "ts": time.time(),
            "budget_key": self.budget_key,
            "experiment": self.experiment,
            "role": role,
            "model": model,
            **asdict(usage),
            "cost_rmb": float(cost),
            "billing_status": billing_status,
            "meta": m,
        }
        if self.task_key:
            rec["task_key"] = self.task_key
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()

    def settle(
        self,
        res_id: str,
        role: str,
        usage: Usage,
        model: str,
        meta: Optional[Dict[str, Any]] = None,
        next_reserve_rmb: Optional[float] = None,
        next_role: Optional[str] = None,
        next_meta: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, Optional[str]]:
        """Atomically settle ``res_id`` with actual ``usage`` and optionally reserve ``next_reserve_rmb``."""
        with self._locked():
            reservations = self._read_reservations_unlocked()
            reservations.pop(res_id, None)
            cost = self.prices.cost(usage)
            self._append_record_unlocked(role, usage, model, cost, meta=meta, billing_status="settled")
            self._write_reservations_unlocked(reservations)
            reservations = self._refresh_unlocked()

            next_id: Optional[str] = None
            if next_reserve_rmb is not None:
                self._check_caps_unlocked(next_reserve_rmb)
                next_id = uuid.uuid4().hex
                reservations[next_id] = {
                    "budget_key": self.budget_key,
                    "experiment": self.experiment,
                    "task_key": self.task_key,
                    "amount_rmb": float(next_reserve_rmb),
                    "role": next_role or role,
                    "pid": os.getpid(),
                    "ts": time.time(),
                    "meta": dict(next_meta or {}),
                }
                self._write_reservations_unlocked(reservations)
                self._refresh_unlocked()
            return cost, next_id

    def retain_uncertain(
        self,
        res_id: str,
        role: str,
        model: str,
        error: str,
        meta: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Commit the reserved worst-case cost when remote billing status is unknown (fail-safe retention)."""
        with self._locked():
            reservations = self._read_reservations_unlocked()
            entry = reservations.pop(res_id, None)
            retained_cost = float(entry["amount_rmb"]) if entry is not None else 0.0
            m = dict(meta or {})
            m["uncertain_error"] = str(error)[:300]
            self._append_record_unlocked(
                role,
                Usage(0, 0, 0),
                model,
                retained_cost,
                meta=m,
                billing_status="uncertain_retained",
            )
            self._write_reservations_unlocked(reservations)
            self._refresh_unlocked()
            return retained_cost

    def record(self, role: str, usage: Usage, model: str, meta: Optional[Dict[str, Any]] = None) -> float:
        """Direct append helper (acquires lock and updates disk state)."""
        with self._locked():
            cost = self.prices.cost(usage)
            self._append_record_unlocked(role, usage, model, cost, meta=meta, billing_status="settled")
            self._refresh_unlocked()
            return cost
