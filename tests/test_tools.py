import json

import pytest

from alphagodel.synthetic import synthetic_tool_ctx_factory
from alphagodel.tools import TOOL_REGISTRY, call_tool, describe_tools

EXPECTED = {"ic_by_year", "rolling_ic_trend", "ic_horizon_curve", "ic_by_regime", "ic_by_liquidity",
            "ic_by_industry", "crowding", "cost_adjusted_ls", "macro_ic_link"}


def test_registry_and_description():
    txt = describe_tools()
    assert EXPECTED <= set(TOOL_REGISTRY)
    for name in EXPECTED:
        assert name in txt


@pytest.mark.parametrize("name,args", [
    ("ic_by_year", {}), ("rolling_ic_trend", {"window": 60}), ("ic_horizon_curve", {"horizons": [1, 5]}),
    ("ic_by_regime", {"kind": "bull_bear"}), ("ic_by_regime", {"kind": "vol"}), ("ic_by_liquidity", {"n": 3}),
    ("crowding", {}), ("cost_adjusted_ls", {}),
])
def test_tools_return_small_json(name, args):
    ctx = synthetic_tool_ctx_factory("Mean($close, 5) / $close", {"f1": "Std($close, 20)", "f2": "Mean($volume, 5)"})
    out = call_tool(name, args, ctx)
    assert "error" not in out, out
    assert len(json.dumps(out)) < 2000


def test_tool_errors_are_contained():
    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {})
    assert "error" in call_tool("nope", {}, ctx)
    assert "error" in call_tool("ic_by_year", {"bogus": 1}, ctx)
    assert "error" in call_tool("macro_ic_link", {"series": "PMI"}, ctx)   # cache missing


def test_tools_cannot_read_meta_valid():
    ctx = synthetic_tool_ctx_factory("Mean($close, 5)", {})
    with pytest.raises(PermissionError):
        ctx.factor("meta_valid")
