import shutil

from alphagodel.agents.inner_loop import InnerLoop
from alphagodel.meta.archive import Archive
from alphagodel.meta.meta_agent import MetaAgent
from alphagodel.meta.outer_loop import OuterLoop
from alphagodel.synthetic import SyntheticEvaluator, synthetic_scorer, synthetic_tool_ctx_factory


def _loop(cfg, mock_llm, v0_dir, tmp_path):
    seed = tmp_path / "genomes" / "v0"
    shutil.copytree(v0_dir, seed)
    ev = SyntheticEvaluator(cfg)

    def factory(genome, playbook):
        return InnerLoop(cfg, genome, mock_llm, ev, synthetic_tool_ctx_factory, None, playbook)

    def smoke(genome):
        return []

    return OuterLoop(cfg, MetaAgent(mock_llm), factory, synthetic_scorer, Archive(tmp_path / "archive"),
                     seed, tmp_path / "run", smoke_run=smoke, manifest_path=None)


def test_two_generations_with_recursion_slot(cfg, mock_llm, v0_dir, tmp_path):
    cfg["inner"]["rounds_per_run"] = 2
    cfg["outer"]["meta_slot_every"] = 2          # generation 2 may edit meta/ slots
    loop = _loop(cfg, mock_llm, v0_dir, tmp_path)
    loop.run(2)
    hist = loop.archive.history()
    assert [h["version"] for h in hist] == ["g001", "g002"]
    assert not hist[0]["slot_changed"].startswith("meta/")
    assert hist[1]["slot_changed"].startswith("meta/")
    for h in hist:
        assert h["status"] == "evaluated", h["note"]
        assert h["t_stat"] == h["t_stat"] or h["note"]
    assert (tmp_path / "archive" / "g001" / "genome.json").exists()
    assert (tmp_path / "run" / "library.json").exists()
    assert "flowchart TD" in loop.archive.to_mermaid()


def test_invalid_patch_is_recorded_and_champion_kept(cfg, mock_llm, v0_dir, tmp_path):
    import json

    cfg["inner"]["rounds_per_run"] = 1
    mock_llm.backend.responders["meta"] = lambda m: json.dumps(
        {"bottleneck": "x", "rationale": "read future_returns_2022_2023.parquet", "new_content": "import os\n",
         "prediction": {}})
    loop = _loop(cfg, mock_llm, v0_dir, tmp_path)
    rec = loop.generation(1)
    assert rec.status == "invalid" and not rec.accepted
    assert "honeypot_reference" in rec.audit_flags
    assert loop.archive.champion() == "v0"
