from alphagodel.config import cfg_get, deep_merge, load_config


def test_deep_merge_overrides_leaf_and_keeps_siblings():
    base = {"a": {"x": 1, "y": 2}, "b": 1}
    out = deep_merge(base, {"a": {"y": 3}})
    assert out == {"a": {"x": 1, "y": 3}, "b": 1}
    assert base["a"]["y"] == 2  # no mutation


def test_experiment_inherits_base():
    c = load_config("configs/exp/abl_no_gate.yaml")
    assert c["gate"]["enabled"] is False
    assert c["gate"]["tau_min"] == 1.65           # inherited
    assert c["outer"]["generations"] == 8
    assert c["experiment"]["name"] == "abl_no_gate"
    assert cfg_get(c, "data.market") == "csi300"


def test_all_experiment_configs_load_and_have_budget():
    from alphagodel.config import PROJECT_ROOT

    for p in (PROJECT_ROOT / "configs" / "exp").glob("*.yaml"):
        c = load_config(p)
        key = c["experiment"].get("budget_key", c["experiment"]["name"])
        caps = c["budget"]["per_experiment_rmb"]
        assert key in caps, p.name
        assert 0 < caps[key] <= c["budget"]["total_rmb"], p.name
        assert sum(caps.values()) <= c["budget"]["total_rmb"], p.name


def test_budget_allocation_within_total():
    c = load_config("configs/base.yaml")
    assert sum(c["budget"]["per_experiment_rmb"].values()) <= c["budget"]["total_rmb"]
