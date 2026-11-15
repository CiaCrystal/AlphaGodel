import shutil

import pytest

from alphagodel.meta.genome import SLOTS, Genome, GenomeError, ast_whitelist_check


def test_v0_passes_contract(v0_dir):
    g = Genome.load(v0_dir)
    assert g.version == "v0"
    assert g.contract_check() == []


def test_v0_policies_behave(v0_dir):
    g = Genome.load(v0_dir)
    plan = g.func("policies/search_policy.py", "plan")({"round": 0, "seed": 1, "library": {"size": 0, "top": []},
                                                        "recent_rounds": [], "decaying": []})
    assert plan["mode"] == "explore" and plan["direction"]
    # same seed/round => same plan (paired runs rely on this)
    plan2 = g.func("policies/search_policy.py", "plan")({"round": 0, "seed": 1, "library": {"size": 0, "top": []},
                                                         "recent_rounds": [], "decaying": []})
    assert plan == plan2
    adm = g.func("policies/admission.py", "admit")
    assert adm({"rank_ic_valid": 0.05, "rank_icir_valid": 0.5, "sign_consistent": True, "max_corr_lib": 0.1}, {}, {})["admit"]
    assert not adm({"rank_ic_valid": 0.001, "rank_icir_valid": 0.5, "sign_consistent": True}, {}, {})["admit"]
    hints = g.func("policies/repair_policy.py", "repair_hints")({"decay_type": "turnover_cost", "fix_suggestion": "smooth"})
    assert hints and "smooth" in hints[0]
    slot = g.func("meta/slot_selector.py", "choose_slot")({"allowed_slots": list(SLOTS[:7]), "stats": {"dsl_error_rate": 0.5}, "past": []})
    assert slot == "prompts/engineer.md"


@pytest.mark.parametrize("src", [
    "import os\ndef plan(s): return {}",
    "from subprocess import run\ndef plan(s): return {}",
    "def plan(s): return open('x').read()",
    "def plan(s): return s.__class__",
    "def plan(s): return eval('1')",
    "P = 'alphagodel/audit/honeypot/future_returns_2022_2023.parquet'\ndef plan(s): return {}",
])
def test_ast_whitelist_rejects(src):
    assert ast_whitelist_check(src)


def test_whitelisted_import_works_at_runtime(tmp_path, v0_dir):
    d = tmp_path / "g"
    shutil.copytree(v0_dir, d)
    # allowed modules (math, random, ...) are importable through the restricted __import__
    (d / "policies" / "admission.py").write_text("import math\ndef admit(r, l, c):\n    return {'admit': math.isfinite(1.0), 'reason': ''}\n")
    g = Genome.load(d)
    assert g.func("policies/admission.py", "admit")({}, {}, {})["admit"] is True


def test_fork_and_contract_violation(tmp_path, v0_dir):
    g = Genome.load(v0_dir)
    bad = g.read("prompts/critic.md").replace("{{card}}", "")
    child = g.fork(tmp_path, "g001", "prompts/critic.md", bad, generation=1)
    assert child.meta["parent"] == "v0" and child.meta["slot_changed"] == "prompts/critic.md"
    assert any("{{card}}" in p for p in child.contract_check())
    with pytest.raises(GenomeError):
        g.fork(tmp_path, "g001", "prompts/critic.md", bad, generation=1)
    with pytest.raises(GenomeError):
        g.fork(tmp_path, "g002", "../../core/gate.py", "x", generation=1)
