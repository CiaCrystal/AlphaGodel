import json

import pytest

from alphagodel.core.budget import BudgetLedger, PriceTable
from alphagodel.core.llm import CacheMiss, LLMClient, LLMError, parse_json_object
from alphagodel.core.mock_llm import MockBackend


def _client(tmp_path, backend=None, replay=False, ledger=None):
    return LLMClient(backend if backend is not None else MockBackend(), "mock", tmp_path / "c.jsonl", ledger=ledger, replay=replay)


def test_cache_then_replay(tmp_path):
    c = _client(tmp_path)
    msgs = [{"role": "user", "content": "hi"}]
    r1 = c.chat("critic", msgs, "t1")
    assert not r1.from_cache and c.n_calls == 1
    r2 = c.chat("critic", msgs, "t1")
    assert r2.from_cache and r2.content == r1.content and c.n_calls == 1
    # different call position => different cache entry
    c.chat("critic", msgs, "t2")
    assert c.n_calls == 2
    rep = LLMClient(None, "mock", tmp_path / "c.jsonl", replay=True)
    assert rep.chat("critic", msgs, "t1").content == r1.content
    with pytest.raises(CacheMiss):
        rep.chat("critic", msgs, "never-seen")


def test_chat_json_repairs_once(tmp_path):
    calls = {"n": 0}

    def flaky(messages):
        calls["n"] += 1
        return "not json" if calls["n"] == 1 else json.dumps({"verdict": "PASS"})

    c = _client(tmp_path, MockBackend({"critic": flaky}))
    obj, _ = c.chat_json("critic", [{"role": "user", "content": "x"}], "t", ("verdict",))
    assert obj["verdict"] == "PASS" and calls["n"] == 2


def test_chat_json_gives_up(tmp_path):
    c = _client(tmp_path, MockBackend({"critic": lambda m: "{}"}))
    with pytest.raises(LLMError):
        c.chat_json("critic", [{"role": "user", "content": "x"}], "t", ("verdict",))


def test_ledger_records_paid_calls_only(tmp_path):
    led = BudgetLedger(tmp_path / "L.jsonl", "e", 1.0, PriceTable(0.1, 2.0, 6.0))
    c = _client(tmp_path, ledger=led)
    m = [{"role": "user", "content": "hello"}]
    c.chat("critic", m, "a")
    c.chat("critic", m, "a")
    assert led.calls == 1 and led.spent > 0


@pytest.mark.parametrize("text", ['{"a": 1}', '```json\n{"a": 1}\n```', 'Sure! {"a": 1} hope it helps'])
def test_parse_json_object(text):
    assert parse_json_object(text) == {"a": 1}
