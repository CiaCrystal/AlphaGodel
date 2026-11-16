"""Unit and integration tests for LLM client, budget circuit breaker, JSON parser, and replay.

Verifies:
1. JSON parsing robustness across markdown fences, preamble/postamble braces, trailing commas, python dict syntax
2. Parse failure recovery via #fix retry in chat_json
3. Parse failure abort (LLMError in chat_json and graceful handling in InnerLoop._round)
4. Dynamic pre-call worst-case budget circuit breaker (BudgetExceeded before network call)
5. Cross-process task sub-budget hard cap (<= 1.00 RMB) via ledger scanning
6. Deterministic offline replay cache miss (CacheMiss)
7. Latency tracking in LLMResponse
"""
import json
import pytest

from alphagodel.agents.inner_loop import InnerLoop
from alphagodel.core.budget import BudgetExceeded, BudgetLedger, PriceTable, Usage
from alphagodel.core.llm import CacheMiss, LLMClient, LLMError, LLMResponse, parse_json_object
from alphagodel.core.mock_llm import MockBackend
from alphagodel.library import FactorLibrary
from alphagodel.meta.genome import Genome
from alphagodel.playbook import Playbook
from alphagodel.schemas import PlanAction, RoundLog


def _make_client(tmp_path, backend=None, replay=False, ledger=None, max_tokens=1200):
    cache_file = tmp_path / "llm_cache.jsonl"
    b = backend if backend is not None else MockBackend()
    return LLMClient(b, "mock", cache_file, ledger=ledger, replay=replay, max_tokens=max_tokens)


# ======================================================================
# 1. JSON Parsing Robustness
# ======================================================================

def test_parse_json_object_standard():
    raw = '{"hypothesis": "reversal after liquidity shock", "mechanism": "liquidity", "expected_sign": -1}'
    obj = parse_json_object(raw)
    assert obj == {"hypothesis": "reversal after liquidity shock", "mechanism": "liquidity", "expected_sign": -1}


def test_parse_json_object_fences_anywhere():
    # Markdown fence embedded in surrounding prose
    text = (
        "Here is the requested factor research hypothesis:\n\n"
        "```json\n"
        '{\n  "hypothesis": "short term reversal",\n  "expected_sign": 1\n}\n'
        "```\n\n"
        "Let me know if you would like modifications."
    )
    obj = parse_json_object(text)
    assert obj == {"hypothesis": "short term reversal", "expected_sign": 1}

    # Fence without 'json' tag
    text_no_tag = "Prefix\n```\n{\"a\": 42}\n```\nPostfix"
    assert parse_json_object(text_no_tag) == {"a": 42}


def test_parse_json_object_preamble_postamble_curly_braces():
    # Prose contains curly braces before and after the actual valid JSON block
    text = (
        "Consider set {A, B, C} and function {f(x)}:\n"
        '{"verdict": "PASS", "issues": [], "issue_tags": []}\n'
        "Note that {closing_note} applies."
    )
    obj = parse_json_object(text)
    assert obj == {"verdict": "PASS", "issues": [], "issue_tags": []}


def test_parse_json_object_trailing_commas():
    # Trailing commas in both dict and list
    text = '{"expression": "Mean($close, 5) / $close - 1", "tags": ["reversal", "price", ], }'
    obj = parse_json_object(text)
    assert obj is not None
    assert obj["expression"] == "Mean($close, 5) / $close - 1"
    assert obj["tags"] == ["reversal", "price"]


def test_parse_json_object_python_style_literal():
    # Single quotes and Python True/False
    text = "Based on evaluation: {'verdict': 'REJECT', 'issues': ['high corr'], 'admit': False}"
    obj = parse_json_object(text)
    assert obj == {"verdict": "REJECT", "issues": ["high corr"], "admit": False}


def test_parse_json_object_invalid_returns_none():
    assert parse_json_object("") is None
    assert parse_json_object("Just plain text with no json or braces") is None
    assert parse_json_object("{truncated unclosed string...") is None


# ======================================================================
# 2. Parse Failure Recovery via #fix Retry
# ======================================================================

def test_chat_json_repair_success(tmp_path):
    call_log = []

    def flaky_critic(messages):
        call_log.append(messages[-1]["content"])
        if len(call_log) == 1:
            return "Sorry, I forgot JSON format: PASS"
        return json.dumps({"verdict": "PASS"})

    client = _make_client(tmp_path, MockBackend({"critic": flaky_critic}))
    obj, resp = client.chat_json("critic", [{"role": "user", "content": "review"}], "call1", ("verdict",))
    assert obj == {"verdict": "PASS"}
    assert len(call_log) == 2
    assert "#fix" in call_log[1] or "Return ONLY the corrected JSON object" in call_log[1]


# ======================================================================
# 3. Parse Failure Abort & InnerLoop Error Handling
# ======================================================================

def test_chat_json_abort_after_failed_repair(tmp_path):
    def stubbornly_broken(messages):
        return "Not JSON at all"

    client = _make_client(tmp_path, MockBackend({"critic": stubbornly_broken}))
    with pytest.raises(LLMError) as exc_info:
        client.chat_json("critic", [{"role": "user", "content": "review"}], "call1", ("verdict",))
    assert "could not obtain valid JSON" in str(exc_info.value)


from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory


def test_inner_loop_gracefully_handles_llm_error(tmp_path, cfg):
    # If an LLM call permanently fails in researcher, the inner loop round must not crash
    def broken_researcher(messages):
        return "I refuse to return JSON"

    client = _make_client(tmp_path, MockBackend({"researcher": broken_researcher}))
    genome = Genome.load("genomes/v0")
    loop = InnerLoop(cfg, genome, client, SyntheticEvaluator(cfg), synthetic_tool_ctx_factory, None, Playbook())
    lib = FactorLibrary()

    # Run one round; should catch LLMError and record failure in RoundLog
    log = loop._round(lib, r=0, seed=42, tag="g0/r0", history=[])
    assert isinstance(log, RoundLog)
    assert log.admitted is False
    assert "llm_error" in log.admit_reason


# ======================================================================
# 4. Budget Pre-Call Circuit Breaker
# ======================================================================

def test_dynamic_pre_call_circuit_breaker(tmp_path):
    # Prices: hit=0.04, miss=2.00, out=8.00 RMB per 1M tokens
    prices = PriceTable(0.04, 2.0, 8.0)
    # Set tight cap of 0.005 RMB
    ledger = BudgetLedger(tmp_path / "ledger.jsonl", "dev", cap_rmb=0.005, prices=prices)

    # Prompt with 3,000 characters (~1,000 tokens) + max_tokens 1200
    # Worst case cost = (1000 * 2.0 + 1200 * 8.0) / 1e6 = (2000 + 9600)/1e6 = 0.0116 RMB
    # 0.0116 RMB > 0.005 RMB cap -> must raise BudgetExceeded BEFORE calling backend
    long_prompt = "x" * 3000
    client = _make_client(tmp_path, ledger=ledger, max_tokens=1200)

    with pytest.raises(BudgetExceeded):
        client.chat("researcher", [{"role": "user", "content": long_prompt}], "tag1")

    # Backend was NOT called, spend is still 0
    assert client.n_calls == 0
    assert ledger.spent == 0.0


def test_chat_json_reserves_fix_retry_budget(tmp_path):
    prices = PriceTable(0.04, 2.0, 8.0)
    # Single call worst-case is ~0.0097 RMB; two calls (initial + fix) is ~0.02 RMB
    # Cap of 0.015 RMB is enough for initial call, but NOT enough for initial + fix
    ledger = BudgetLedger(tmp_path / "ledger.jsonl", "dev", cap_rmb=0.015, prices=prices)
    client = _make_client(tmp_path, ledger=ledger, max_tokens=1200)

    prompt = [{"role": "user", "content": "x" * 600}]
    with pytest.raises(BudgetExceeded):
        client.chat_json("researcher", prompt, "tag_json", ("hypothesis",))

    assert client.n_calls == 0
    assert ledger.spent == 0.0


def test_cross_process_task_subcap_enforcement(tmp_path):
    ledger_path = tmp_path / "LEDGER.jsonl"
    prices = PriceTable(0.04, 2.0, 8.0)

    # Process 1: calibration run with task_key="t02" and subcap_rmb=1.00
    p1_ledger = BudgetLedger(
        ledger_path,
        experiment="calibration",
        cap_rmb=8.0,
        prices=prices,
        subcap_rmb=1.00,
        task_key="t02",
    )
    # Record spend of 0.85 RMB in process 1
    # Usage to generate 0.85 RMB cost: e.g. 106,250 completion tokens at 8.0/1M
    u = Usage(prompt_tokens=0, cached_tokens=0, completion_tokens=106250)
    cost1 = p1_ledger.record("calibration", u, "deepseek-flash")
    assert abs(cost1 - 0.85) < 1e-6
    assert abs(p1_ledger.task_spent - 0.85) < 1e-6

    # Process 2: inner loop run under different experiment name, but same task_key="t02" and subcap_rmb=1.00
    p2_ledger = BudgetLedger(
        ledger_path,
        experiment="inner_loop_run",
        cap_rmb=10.0,
        prices=prices,
        subcap_rmb=1.00,
        task_key="t02",
    )
    # Process 2 must recognize previous 0.85 RMB task spend across processes
    assert abs(p2_ledger.task_spent - 0.85) < 1e-6
    assert abs(p2_ledger.remaining - 0.15) < 1e-6

    # Try an operation that would cost 0.20 RMB -> exceeds 1.00 RMB subcap
    with pytest.raises(BudgetExceeded) as exc_info:
        p2_ledger.ensure_available(0.20)
    assert "sub-budget cap 1.00 RMB reached" in str(exc_info.value)


# ======================================================================
# 5. Offline Replay & Latency Tracking
# ======================================================================

def test_offline_replay_cache_miss(tmp_path):
    # In replay mode with no backend, unseen call tags must raise CacheMiss
    client = _make_client(tmp_path, backend=None, replay=True)
    with pytest.raises(CacheMiss) as exc:
        client.chat("critic", [{"role": "user", "content": "hello"}], "unseen_tag")
    assert "no cached response" in str(exc.value)


def test_llm_response_latency_tracking(tmp_path):
    client = _make_client(tmp_path)
    resp = client.chat("critic", [{"role": "user", "content": "hello"}], "tag_lat")
    assert isinstance(resp, LLMResponse)
    assert resp.latency_s >= 0.0
    assert resp.from_cache is False

    # Second call hits cache
    cached_resp = client.chat("critic", [{"role": "user", "content": "hello"}], "tag_lat")
    assert cached_resp.from_cache is True
    assert cached_resp.cost_rmb == 0.0


def test_deepseek_backend_thinking_disabled_extra_body(monkeypatch):
    from types import SimpleNamespace
    from alphagodel.core.llm import DeepSeekBackend

    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
                usage=SimpleNamespace(prompt_tokens=100, prompt_cache_hit_tokens=64, completion_tokens=20),
            )

    backend = DeepSeekBackend("dummy-key", "https://api.deepseek.com", thinking="disabled")
    backend.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    content, usage = backend.complete([{"role": "user", "content": "hi"}], "deepseek-flash", 0.7, 1200, True, "probe")
    assert content == '{"ok": true}'
    assert usage == Usage(100, 64, 20)
    assert captured["extra_body"] == {"thinking": {"type": "disabled"}}
    assert captured["response_format"] == {"type": "json_object"}
