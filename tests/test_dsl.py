import pytest

from alphagodel.core.dsl import check_expression, check_with_config, subtree_similarity


@pytest.mark.parametrize("expr", [
    "Mean($close, 5) / $close - 1",
    "-1 * Corr($close, $volume, 10)",
    "Std($close / Ref($close, 1) - 1, 20)",
    "If($close > Mean($close, 20), 1, -1) * Mean($volume, 5) / (Mean($volume, 60) + 1e-12)",
    "Quantile($close, 20, 0.8) / $close",
    "EMA($close, 0.1) / $close",
    "Greater($high - $low, 0) / $close",
])
def test_valid_expressions(expr):
    r = check_expression(expr)
    assert r.ok, r.errors
    assert r.fields


def test_lookahead_is_detected():
    r = check_expression("Ref($close, -1) / $close - 1")
    assert not r.ok and r.lookahead
    assert any("LOOKAHEAD" in e for e in r.errors)


@pytest.mark.parametrize("expr,needle", [
    ("Foo($close, 5)", "not in whitelist"),
    ("$close.__class__", "not allowed"),
    ("__import__('os')", "not in whitelist"),
    ("Mean($close, 500)", "outside"),
    ("Mean($close, 2.5)", "integer"),
    ("Mean($close, $volume)", "numeric constant"),
    ("Mean($close)", "expects 2 args"),
    ("$pe_ratio / $close", "not allowed"),
    ("1 + 2", "constant factor"),
    ("Mean($close, 5", "syntax error"),
    ("Mean($close, N=5)", "keyword"),
])
def test_invalid_expressions(expr, needle):
    r = check_expression(expr)
    assert not r.ok
    assert any(needle in e for e in r.errors), r.errors


def test_depth_limit():
    e = "$close"
    for _ in range(7):
        e = f"Abs({e})"
    r = check_expression(e, max_depth=6)
    assert not r.ok and r.depth == 7


def test_check_with_config_uses_config_fields(cfg):
    assert check_with_config("Mean($vwap, 5) / $close", cfg).ok
    cfg["data"]["fields"] = ["$close"]
    assert not check_with_config("Mean($vwap, 5) / $close", cfg).ok


def test_subtree_similarity():
    a = "Mean($close, 5) / $close - 1"
    assert subtree_similarity(a, a) == 1.0
    assert subtree_similarity(a, "Std($volume, 20)") == 0.0
    assert 0 < subtree_similarity(a, "Mean($close, 5) / $close") < 1
