import pytest

from alphagodel.core.budget import BudgetExceeded, BudgetLedger, PriceTable, Usage


def test_price_and_resume(tmp_path):
    p = PriceTable(input_cache_hit=0.1, input_cache_miss=2.0, output=6.0)
    u = Usage(prompt_tokens=3000, cached_tokens=1000, completion_tokens=500)
    assert abs(p.cost(u) - (1000 * 0.1 + 2000 * 2.0 + 500 * 6.0) / 1e6) < 1e-12
    led = BudgetLedger(tmp_path / "L.jsonl", "exp", cap_rmb=1.0, prices=p)
    for _ in range(3):
        led.record("researcher", u, "m")
    led2 = BudgetLedger(tmp_path / "L.jsonl", "exp", cap_rmb=1.0, prices=p)
    assert led2.calls == 3 and abs(led2.spent - led.spent) < 1e-12
    other = BudgetLedger(tmp_path / "L.jsonl", "other", cap_rmb=1.0, prices=p)
    assert other.spent == 0


def test_cap_enforced(tmp_path):
    led = BudgetLedger(tmp_path / "L.jsonl", "exp", cap_rmb=0.01, prices=PriceTable(0, 10.0, 10.0))
    led.record("x", Usage(500, 0, 400), "m")   # 0.009
    with pytest.raises(BudgetExceeded):
        led.ensure_available(0.002)


def test_from_config(cfg):
    led = BudgetLedger.from_config(cfg)
    assert led.cap_rmb == cfg["budget"]["per_experiment_rmb"]["dev"]
