"""Offline tests for JSON parsing, retries, budget enforcement and replay."""

import json
import sys
from types import SimpleNamespace

import pytest

from alphagodel.agents.inner_loop import InnerLoop
from alphagodel.core.budget import BudgetExceeded, BudgetLedger, PriceTable, Usage
from alphagodel.core.llm import CacheMiss, LLMClient, LLMError, LLMResponse, parse_json_object
from alphagodel.core.mock_llm import MockBackend
from alphagodel.library import FactorLibrary
from alphagodel.meta.genome import Genome
from alphagodel.playbook import Playbook
from alphagodel.schemas import RoundLog
from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory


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


def test_inner_loop_gracefully_handles_llm_error(tmp_path, cfg, v0_dir):
    # If an LLM call permanently fails in researcher, the inner loop round must not crash
    def broken_researcher(messages):
        return "I refuse to return JSON"

    client = _make_client(tmp_path, MockBackend({"researcher": broken_researcher}))
    genome = Genome.load(v0_dir)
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
    prices = PriceTable(0.1, 1.0, 4.0)
    ledger = BudgetLedger(tmp_path / "usage.jsonl", "dev", cap_rmb=0.005, prices=prices)
    client = _make_client(tmp_path, ledger=ledger, max_tokens=1200)
    prompt = [{"role": "user", "content": "x" * 3000}]
    assert client.estimate_worst_cost(prompt) > ledger.cap_rmb

    with pytest.raises(BudgetExceeded):
        client.chat("researcher", prompt, "tag1")

    assert client.n_calls == 0
    assert ledger.spent == 0.0


def test_chat_json_reserves_fix_retry_budget(tmp_path):
    prices = PriceTable(0.1, 1.0, 4.0)
    ledger = BudgetLedger(tmp_path / "usage.jsonl", "dev", cap_rmb=0.008, prices=prices)
    client = _make_client(tmp_path, ledger=ledger, max_tokens=1200)
    prompt = [{"role": "user", "content": "x" * 600}]
    required = ("hypothesis",)
    initial = client.estimate_worst_cost(prompt)
    retry = client.estimate_fix_retry_worst_cost(prompt, required)
    assert initial < ledger.cap_rmb < initial + retry

    with pytest.raises(BudgetExceeded):
        client.chat_json("researcher", prompt, "tag_json", required)

    assert client.n_calls == 0
    assert ledger.spent == 0.0


def test_cross_process_task_subcap_enforcement(tmp_path):
    """Independent clients sharing a task must honor its cap across experiments."""
    path = tmp_path / "usage.jsonl"
    prices = PriceTable(0.1, 1.0, 4.0)
    usage = Usage(completion_tokens=2500)
    cost = prices.cost(usage)
    limit = 1.25 * cost
    first = BudgetLedger(path, "explore", 1.0, prices, subcap_rmb=limit, task_key="shared")
    assert first.record("researcher", usage, "mock") == pytest.approx(cost)
    assert first.task_spent == pytest.approx(cost)

    second = BudgetLedger(path, "refine", 1.0, prices, subcap_rmb=limit, task_key="shared")
    assert second.task_spent == pytest.approx(cost)
    assert second.remaining == pytest.approx(limit - cost)
    with pytest.raises(BudgetExceeded, match="sub-budget cap"):
        second.ensure_available(cost)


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
    from alphagodel.core.llm import DeepSeekBackend

    captured = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
                usage=SimpleNamespace(prompt_tokens=100, prompt_cache_hit_tokens=64, completion_tokens=20),
            )

    def fake_client(**kwargs):
        assert kwargs["max_retries"] == 0
        return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=fake_client))
    backend = DeepSeekBackend("dummy-key", "https://example.invalid", thinking="disabled")
    content, usage = backend.complete([{"role": "user", "content": "hi"}], "mock", 0.7, 1200, True, "probe")
    assert content == '{"ok": true}'
    assert usage == Usage(100, 64, 20)
    assert captured["extra_body"] == {"thinking": {"type": "disabled"}}
    assert captured["response_format"] == {"type": "json_object"}
