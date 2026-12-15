from alphagodel.agents.base import render
from alphagodel.agents.inner_loop import InnerLoop
from alphagodel.library import FactorLibrary
from alphagodel.meta.genome import Genome
from alphagodel.meta.stats import summarize_rounds
from alphagodel.playbook import Playbook
from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory


def test_render_is_single_pass():
    out = render("A {{x}} B {{y}} {{unknown}}", x="{{y}}", y={"k": 1})
    assert out.startswith("A {{y}} B")
    assert "{{unknown}}" in out


def _inner(cfg, mock_llm, v0_dir, **inner_overrides):
    cfg["inner"].update(inner_overrides)
    return InnerLoop(cfg, Genome.load(v0_dir), mock_llm, SyntheticEvaluator(cfg), synthetic_tool_ctx_factory, None, Playbook())


def test_inner_loop_end_to_end_mock(cfg, mock_llm, v0_dir):
    inner = _inner(cfg, mock_llm, v0_dir)
    res, admitted = inner.run(FactorLibrary(), n_rounds=4, seed=7, tag="t")
    assert len(res.rounds) == 4
    assert all(r["critic_verdicts"] == ["PASS"] for r in res.rounds)
    assert all(r["fid"] for r in res.rounds)
    assert all(r["decay_type"] for r in res.rounds)
    assert len(inner.playbook.bullets) == 4                # curator ADD each round
    assert len(admitted) == len(res.new_factors)
    stats = summarize_rounds(res.rounds)
    assert stats["rounds"] == 4 and 0 <= stats["admission_rate"] <= 1


def test_ablation_flags(cfg, mock_llm, v0_dir):
    inner = _inner(cfg, mock_llm, v0_dir, enable_debate=False, enable_react=False)
    res, _ = inner.run(FactorLibrary(), n_rounds=2, seed=1, tag="abl")
    assert all(r["critic_verdicts"] == [] for r in res.rounds)
    roles = [c[0] for c in mock_llm.backend.calls]
    assert "critic" not in roles
