"""Regression tests for T02R (R02-02 & R02-03): budget upper bounds, key separation, atomic reservations & replay.

Zero paid API calls, zero network access, read-only check on historical runs/LEDGER.jsonl.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys

import pytest

from alphagodel.config import PROJECT_ROOT, load_config, resolve_path
from alphagodel.core.budget import (
    BudgetAttributionError,
    BudgetExceeded,
    BudgetLedger,
    PriceTable,
    Usage,
)
from alphagodel.core.integrity import sha256_file
from alphagodel.core.llm import (
    CacheMiss,
    DeepSeekBackend,
    LLMClient,
    LLMError,
    UnbilledLLMError,
    estimate_prompt_tokens_upper_bound,
)


class _CountingFakeBackend:
    """Zero-cost fake backend whose legitimate BPE token usage reflects UTF-8/CJK density."""

    def __init__(self, reply: str = '{"ok": true}', custom_usage: Usage | None = None, exc: Exception | None = None):
        self.reply = reply
        self.custom_usage = custom_usage
        self.exc = exc
        self.calls = 0

    def complete(self, messages, model, temperature, max_tokens, json_mode, role):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        if self.custom_usage is not None:
            return self.reply, self.custom_usage
        # Realistic BPE token count <= UTF-8 byte upper bound
        raw_bytes = sum(len(m.get("content", "").encode("utf-8")) for m in messages)
        p_tok = max(1, int(raw_bytes * 0.65) + 12 * len(messages))
        c_tok = min(max_tokens, max(1, len(self.reply.encode("utf-8")) // 2))
        return self.reply, Usage(prompt_tokens=p_tok, cached_tokens=0, completion_tokens=c_tok)


# ------------------------------------------------------------------ R02-03 (1): Token upper bound counterexamples
def test_r02_03_underestimation_counterexample_rejected_before_backend(tmp_path):
    """Reproduce R02 counterexample: old len//3 est ~0.0012 RMB < cap 0.002 RMB, actual usage 0.0030 RMB.
    Repaired client must reject BEFORE calling backend (backend.calls == 0).
    """
    prices = PriceTable(input_cache_hit=0.04, input_cache_miss=2.0, output=8.0)
    ledger = BudgetLedger(tmp_path / "L.jsonl", "dev_test", cap_rmb=0.002, prices=prices, budget_key="dev")

    # 600 Chinese chars = 1800 UTF-8 bytes.
    # Old len//3 gave 200 prompt tokens -> (200*2 + 100*8)/1e6 = 0.0012 RMB (< 0.002 cap!).
    # Legitimate tokenizer usage: 1100 prompt tokens + 100 output tokens -> (2200 + 800)/1e6 = 0.0030 RMB (> 0.002 cap!).
    cjk_prompt = "量化因子衰减诊断与组合风险约束" * 40  # 600 CJK chars = 1800 UTF-8 bytes
    legit_usage = Usage(prompt_tokens=1100, cached_tokens=0, completion_tokens=100)
    assert abs(prices.cost(legit_usage) - 0.0030) < 1e-12

    backend = _CountingFakeBackend(custom_usage=legit_usage)
    client = LLMClient(backend, "deepseek-flash", tmp_path / "c.jsonl", ledger=ledger, max_tokens=100)

    est_ub = client.estimate_worst_cost([{"role": "user", "content": cjk_prompt}], max_tokens=100)
    assert est_ub >= prices.cost(legit_usage), f"Worst-case bound {est_ub} failed to bound legitimate cost 0.0030"

    with pytest.raises(BudgetExceeded):
        client.chat("researcher", [{"role": "user", "content": cjk_prompt}], "r0/cjk")

    assert backend.calls == 0
    assert ledger.spent == 0.0


def test_r02_03_special_chars_multi_message_and_json_fix_upper_bound(tmp_path):
    """Verify UTF-8 special symbols, multi-message framing, and #fix reservation all stay conservative."""
    prices = PriceTable(0.04, 2.0, 8.0)
    msgs = [
        {"role": "system", "content": "严禁前视偏差 ∑∏∆∇🚀"},
        {"role": "user", "content": '{"expr": "($close - $vwap) / ($vwap + 1e-12)"}'},
        {"role": "assistant", "content": '{"thought": "检查IC衰减"}'},
        {"role": "user", "content": "Observation: 🚀🚀🚀"},
    ]
    ub = estimate_prompt_tokens_upper_bound(msgs, json_mode=True)
    total_utf8 = sum(len(m["content"].encode("utf-8")) + len(m["role"].encode("utf-8")) for m in msgs)
    assert ub >= total_utf8 + 16 * len(msgs) + 64

    # Tight cap enough for 1 call (~0.0021 RMB) at max_tokens=200, NOT enough for initial + #fix (~0.0055 RMB)
    ledger = BudgetLedger(tmp_path / "L.jsonl", "dev", cap_rmb=0.0035, prices=prices)
    backend = _CountingFakeBackend()
    client = LLMClient(backend, "deepseek-flash", tmp_path / "c.jsonl", ledger=ledger, max_tokens=200)
    with pytest.raises(BudgetExceeded):
        client.chat_json("diagnostician", msgs, "diag/s0", required_keys=("final",))
    assert backend.calls == 0


# ------------------------------------------------------------------ R02-03 (2): Separate budget_key / experiment / task_key
def test_r02_03_same_budget_key_across_different_experiments_enforced(tmp_path):
    """Two different experiment names sharing budget_key='dev' (cap=0.01) planning 0.009 each: second MUST be rejected."""
    ledger_file = tmp_path / "LEDGER.jsonl"
    prices = PriceTable(0.04, 2.0, 8.0)
    known = ("dev", "main_rsi", "baseline_fixed_v0")

    led_a = BudgetLedger(
        ledger_file, experiment="run_A", cap_rmb=0.01, prices=prices, budget_key="dev", task_key="t_a", known_budget_keys=known
    )
    led_b = BudgetLedger(
        ledger_file, experiment="run_B", cap_rmb=0.01, prices=prices, budget_key="dev", task_key="t_b", known_budget_keys=known
    )

    # run_A spends exactly 0.009 RMB (1125 completion tokens * 8.0 / 1e6 = 0.009)
    back_a = _CountingFakeBackend(custom_usage=Usage(0, 0, 1125))
    cli_a = LLMClient(back_a, "deepseek-flash", tmp_path / "ca.jsonl", ledger=led_a, max_tokens=1100)
    cli_a.chat("researcher", [{"role": "user", "content": "hi"}], "run_a/0")
    assert back_a.calls == 1
    assert abs(led_a.spent - 0.009) < 1e-9

    # run_B shares budget_key='dev' -> sees 0.009 spent even though led_b was instantiated earlier!
    assert abs(led_b.budget_spent - 0.009) < 1e-9
    assert led_b.experiment_spent == 0.0

    back_b = _CountingFakeBackend(custom_usage=Usage(0, 0, 1125))
    cli_b = LLMClient(back_b, "deepseek-flash", tmp_path / "cb.jsonl", ledger=led_b, max_tokens=1100)
    with pytest.raises(BudgetExceeded):
        cli_b.chat("researcher", [{"role": "user", "content": "hi"}], "run_b/0")

    assert back_b.calls == 0
    summary = led_b.summary_by_keys()
    assert abs(summary["by_budget_key"]["dev"] - 0.009) < 1e-9
    assert abs(summary["by_experiment"]["run_A"] - 0.009) < 1e-9
    assert summary["by_experiment"].get("run_B", 0.0) == 0.0


# ------------------------------------------------------------------ R02-03 (3): Atomic reservations & unified retry
def test_r02_03_live_instances_atomic_reservation_and_concurrency(tmp_path):
    """In-flight reservation on led1 immediately blocks led2 before led1 settles; concurrent threads never breach cap."""
    ledger_file = tmp_path / "LEDGER.jsonl"
    prices = PriceTable(0.04, 2.0, 8.0)

    led1 = BudgetLedger(ledger_file, "exp1", cap_rmb=0.01, prices=prices, budget_key="dev", subcap_rmb=0.01, task_key="t_race")
    led2 = BudgetLedger(ledger_file, "exp2", cap_rmb=0.01, prices=prices, budget_key="dev", subcap_rmb=0.01, task_key="t_race")

    res_id = led1.reserve(0.008, role="researcher")
    assert abs(led2.reserved - 0.008) < 1e-9

    back2 = _CountingFakeBackend()
    cli2 = LLMClient(back2, "deepseek-flash", tmp_path / "c2.jsonl", ledger=led2, max_tokens=500)
    with pytest.raises(BudgetExceeded):
        cli2.chat("researcher", [{"role": "user", "content": "hello"}], "race/2")
    assert back2.calls == 0

    led1.release(res_id)
    assert led2.reserved == 0.0

    # Concurrent race across 6 threads with distinct BudgetLedger + LLMClient instances:
    # Each call worst-case is ~0.0042 RMB (max_tokens=500 -> 0.0040 + ~0.0002 input); cap=0.0095 allows at most 2 calls!
    race_file = tmp_path / "RACE.jsonl"
    race_backend = _CountingFakeBackend(custom_usage=Usage(50, 0, 500))  # 0.0041 RMB settled

    def _worker(idx: int) -> str:
        l_i = BudgetLedger(race_file, f"w_{idx}", cap_rmb=0.0095, prices=prices, budget_key="dev")
        c_i = LLMClient(race_backend, "deepseek-flash", tmp_path / f"cw_{idx}.jsonl", ledger=l_i, max_tokens=500)
        try:
            c_i.chat("researcher", [{"role": "user", "content": "short"}], f"w/{idx}")
            return "ok"
        except BudgetExceeded:
            return "blocked"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_worker, range(6)))

    assert outcomes.count("ok") == 2
    assert outcomes.count("blocked") == 4
    assert race_backend.calls == 2
    final_led = BudgetLedger(race_file, "check", cap_rmb=0.0095, prices=prices, budget_key="dev")
    assert final_led.spent <= 0.0095


def test_r02_03_unified_retry_unbilled_vs_uncertain_billing(tmp_path):
    """Unbilled 429 releases reservation; uncertain timeout retains conservative spend and prevents unbudgeted retry."""
    prices = PriceTable(0.04, 2.0, 8.0)

    # 1) Unbilled error (e.g. HTTP 429) releases reservation cleanly
    led_unbilled = BudgetLedger(tmp_path / "U1.jsonl", "dev", cap_rmb=0.01, prices=prices)
    b_unbilled = _CountingFakeBackend(exc=UnbilledLLMError("429 rate limited"))
    c_unbilled = LLMClient(b_unbilled, "deepseek-flash", tmp_path / "cu1.jsonl", ledger=led_unbilled, max_tokens=500, max_retries=1, retry_backoff_s=0.0)
    with pytest.raises(LLMError):
        c_unbilled.chat("critic", [{"role": "user", "content": "hi"}], "u1")
    assert b_unbilled.calls == 2
    assert led_unbilled.spent == 0.0
    assert led_unbilled.reserved == 0.0

    # 2) Uncertain billing error (e.g. network timeout after send) RETAINS conservative reservation
    # Cap 0.006 allows 1 attempt (~0.0042 RMB), NOT a second retry once attempt 0's uncertain spend is retained!
    led_unc = BudgetLedger(tmp_path / "U2.jsonl", "dev", cap_rmb=0.006, prices=prices)
    b_unc = _CountingFakeBackend(exc=TimeoutError("read timed out after request body sent"))
    c_unc = LLMClient(b_unc, "deepseek-flash", tmp_path / "cu2.jsonl", ledger=led_unc, max_tokens=500, max_retries=3, retry_backoff_s=0.0)
    with pytest.raises(BudgetExceeded):
        c_unc.chat("critic", [{"role": "user", "content": "hi"}], "u2")
    # Attempt 0 ran and retained ~0.0042 RMB; Attempt 1 was blocked pre-call by BudgetExceeded!
    assert b_unc.calls == 1
    assert led_unc.spent > 0.004
    assert led_unc.reserved == 0.0

    # 3) DeepSeekBackend disables hidden OpenAI SDK retries (max_retries=0)
    ds = DeepSeekBackend("dummy-key", "https://api.deepseek.com", thinking="disabled")
    assert ds.client.max_retries == 0


# ------------------------------------------------------------------ R02-03 (4): Historical 93 records & fail-closed
def test_r02_03_historical_93_ledger_preserved_and_unattributable_fails_closed(tmp_path):
    real_ledger = resolve_path("runs/LEDGER.jsonl")
    assert real_ledger.is_file()
    sha_before = sha256_file(real_ledger)
    # The historical records remain immutable even as preregistered runs append to the live ledger.
    prefix_ledger = tmp_path / "LEDGER.jsonl"
    prefix_ledger.write_bytes(b"".join(real_ledger.read_bytes().splitlines(keepends=True)[:93]))
    assert sha256_file(prefix_ledger) == "5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c"

    cfg = load_config("configs/base.yaml")
    cfg["experiment"] = {"name": "audit_dev_check", "budget_key": "dev", "task_key": "t02"}
    led = BudgetLedger.from_config(cfg, runs_dir=tmp_path)
    s = led.summary_by_keys()
    assert s["total_calls"] == 93
    assert abs(s["total_rmb"] - 0.3657444) < 1e-12
    assert abs(s["by_budget_key"]["dev"] - 0.3657444) < 1e-12
    assert abs(s["by_task_key"]["t02"] - 0.3657444) < 1e-12
    assert set(s["by_experiment"].keys()) == {"dev", "baseline_fixed_v0"}
    assert sha256_file(real_ledger) == sha_before

    # Unattributable legacy record fails closed (never defaults to 0 spend)
    bad_ledger = tmp_path / "BAD.jsonl"
    bad_ledger.write_text('{"experiment": "mystery_unregistered_exp", "cost_rmb": 0.25}\n', encoding="utf-8")
    with pytest.raises(BudgetAttributionError):
        BudgetLedger(
            bad_ledger,
            experiment="new_dev_run",
            cap_rmb=8.0,
            prices=PriceTable(0.04, 2.0, 8.0),
            budget_key="dev",
            known_budget_keys=("dev", "main_rsi"),
        )


# ------------------------------------------------------------------ R02-02: Cache v2 request settings & historical replay
def test_r02_02_cache_v2_request_settings_and_legacy_v1_protocol(tmp_path):
    cache_file = tmp_path / "cache.jsonl"
    b = _CountingFakeBackend(reply='{"verdict": "PASS"}')
    c_rec = LLMClient(b, "deepseek-flash", cache_file, temperature=0.7, max_tokens=1200, thinking="disabled")
    msgs = [{"role": "user", "content": "check hypothesis"}]
    c_rec.chat("critic", msgs, "g0/critic0", json_mode=True)
    assert b.calls == 1

    # Matching v2 settings -> replay hit
    c_ok = LLMClient(None, "deepseek-flash", cache_file, replay=True, temperature=0.7, max_tokens=1200, thinking="disabled")
    assert c_ok.chat("critic", msgs, "g0/critic0", json_mode=True).from_cache is True

    # Altered thinking -> CacheMiss
    c_think = LLMClient(None, "deepseek-flash", cache_file, replay=True, temperature=0.7, max_tokens=1200, thinking="enabled")
    with pytest.raises(CacheMiss):
        c_think.chat("critic", msgs, "g0/critic0", json_mode=True)

    # Altered max_tokens -> CacheMiss
    c_mt = LLMClient(None, "deepseek-flash", cache_file, replay=True, temperature=0.7, max_tokens=600, thinking="disabled")
    with pytest.raises(CacheMiss):
        c_mt.chat("critic", msgs, "g0/critic0", json_mode=True)

    # Altered json_mode -> CacheMiss
    with pytest.raises(CacheMiss):
        c_ok.chat("critic", msgs, "g0/critic0", json_mode=False)

    # Legacy v1 entry does NOT match default v2 client unless legacy_cache_protocol=True
    v1_file = tmp_path / "legacy_v1.jsonl"
    v1_key = LLMClient.legacy_v1_cache_key("deepseek-flash", msgs, 0.7, "legacy/0")
    v1_file.write_text(
        f'{{"key": "{v1_key}", "role": "critic", "tag": "legacy/0", "model": "deepseek-flash", '
        f'"content": "{{\\"ok\\": 1}}", "usage": {{"prompt_tokens": 10, "cached_tokens": 0, "completion_tokens": 5}}}}\n',
        encoding="utf-8",
    )
    c_strict = LLMClient(None, "deepseek-flash", v1_file, replay=True, temperature=0.7, legacy_cache_protocol=False)
    with pytest.raises(CacheMiss):
        c_strict.chat("critic", msgs, "legacy/0")

    c_legacy = LLMClient(None, "deepseek-flash", v1_file, replay=True, temperature=0.7, legacy_cache_protocol=True)
    assert c_legacy.chat("critic", msgs, "legacy/0").from_cache is True


def test_r02_02_head_mismatch_fails_explicitly_without_network(tmp_path):
    """Replaying pre-T03 cache directly on current HEAD (even with --legacy-cache-v1) must fail at diag/s0 without network."""
    cache_src = resolve_path("runs/t02_real_inner_v4/llm_cache.jsonl")
    if not cache_src.is_file() or not resolve_path("data/qlib_data/cn_data").is_dir():
        pytest.skip("T02 cache or Qlib dataset absent")

    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "02_run_inner.py"),
            "--rounds", "1",
            "--run-name", str(tmp_path / "head_mismatch_check"),
            "--replay",
            "--legacy-cache-v1",
            "--cache-source", str(cache_src),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "CacheMiss" in proc.stderr


@pytest.mark.qlib
def test_r02_02_historical_manifest_keyless_offline_replay(tmp_path):
    """Verify full keyless, socket-blocked historical replay of R007 (3a1765e) matches recorded rounds/stats/PM."""
    import json

    man_path = resolve_path("configs/replay/r007_t02_real_inner_v4.json")
    if not man_path.is_file() or not resolve_path("runs/t02_real_inner_v4/llm_cache.jsonl").is_file():
        pytest.skip("R007 historical replay artifacts absent")

    out_dir = tmp_path / "hist_r007_replay"
    proc = subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "02_run_inner.py"),
            "--historical-manifest", str(man_path),
            "--run-name", str(out_dir),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Historical replay failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    ver = json.loads((out_dir / "replay_verification.json").read_text(encoding="utf-8"))
    assert ver["status"] == "VERIFIED_HISTORICAL_REPLAY"
    assert ver["is_current_head_experiment"] is False
    assert ver["keyless_enforced"] is True
    assert ver["network_socket_blocked"] is True
    assert ver["paid_llm_calls"] == 0
    assert ver["spent_rmb"] == 0.0
    assert ver["ledger_unchanged"] is True
    assert ver["rounds_match_recorded"] is True
    assert ver["stats_match_recorded"] is True
    assert ver["portfolio_order_match_recorded"] is True
