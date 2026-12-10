"""Offline unit tests for RSI v2 root-cause fixes (zero paid LLM calls, zero final_test reads).

Covers:
1. Pure AST polarity detection/normalization (`dsl.has_top_level_negation`, `strip_top_level_negation`,
   `wrap_top_level_negation`, `align_expected_sign`) + InnerLoop initial/repair sign alignment and
   admission-aware `_maybe_repair` selection (distinguishing legitimate `-1 * (...)` flips from
   genuinely wrong-sign bogus factors).
2. `MetaScorer.score({})` zero-baseline Series aligned to valid Meta-Valid dates + `autocorr=1.0`,
   and `paired_gate` behavior on empty-vs-positive-nonempty and empty-vs-empty boundaries.
3. Per-role `role_max_tokens` in `LLMClient` (with exact v2 cache key compatibility when unset) and
   dual-mode `MetaAgent` delimiter (`<<<SLOT_BEGIN>>> ... <<<SLOT_END>>>`) + legacy JSON parsing,
   including self-editing `meta/meta_reflect.md` without truncation or marker corruption.
4. `configs/exp/main_rsi_v2.yaml` + `genomes/v1_canonical` contract checks & mock outer-loop smoke.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from alphagodel.agents.inner_loop import InnerLoop
from alphagodel.config import load_config, resolve_path
from alphagodel.core import dsl
from alphagodel.core.budget import BudgetLedger, PriceTable
from alphagodel.core.composite import MetaScorer
from alphagodel.core.data import AccessLevel
from alphagodel.core.gate import paired_gate
from alphagodel.core.integrity import verify
from alphagodel.core.llm import LLMClient, build_client
from alphagodel.core.mock_llm import SLOT_BEGIN, SLOT_END, MockBackend
from alphagodel.library import FactorLibrary
from alphagodel.meta.archive import Archive
from alphagodel.meta.genome import Genome
from alphagodel.meta.meta_agent import MetaAgent, parse_meta_proposal
from alphagodel.meta.outer_loop import OuterLoop
from alphagodel.playbook import Playbook
from alphagodel.schemas import FactorCard, FactorReport
from alphagodel.synthetic import _SEG_DATES, synthetic_series, synthetic_tool_ctx_factory


# ================================================================== Fix 1: Polarity & Repair
@pytest.mark.parametrize(
    "expr,expected_neg,stripped_contains",
    [
        ("-1 * ($close / Ref($close, 5) - 1)", True, "$close / Ref($close, 5) - 1"),
        ("($close / Ref($close, 5) - 1) * -1", True, "$close / Ref($close, 5) - 1"),
        ("-($close / Ref($close, 5) - 1)", True, "$close / Ref($close, 5) - 1"),
        ("-1 * Max($close / Ref($close, 1), 20) / (Std($close / Ref($close, 1), 20) + 1e-12)", True, "Max("),
        ("Mul(-1, Corr($close, $volume, 10))", True, "Corr($close, $volume, 10)"),
        ("0 - ($close / Ref($close, 5) - 1)", True, "$close / Ref($close, 5) - 1"),
        ("-1 * (-1 * ($close / Ref($close, 5) - 1))", False, ""),
        ("Mean($close, 5) / $close - 1", False, ""),
        ("(-1 * $close / Ref($close, 5)) + ($volume / Mean($volume, 20))", False, ""),
    ],
)
def test_ast_polarity_helpers(expr: str, expected_neg: bool, stripped_contains: str) -> None:
    assert dsl.has_top_level_negation(expr) is expected_neg
    if expected_neg:
        stripped = dsl.strip_top_level_negation(expr)
        assert not dsl.has_top_level_negation(stripped)
        assert stripped_contains in stripped
        assert dsl.align_expected_sign(expr, -1) == 1
        assert dsl.align_expected_sign(expr, 1) == 1
        # wrap toggles off an already negated expression
        assert not dsl.has_top_level_negation(dsl.wrap_top_level_negation(expr))
    else:
        assert dsl.align_expected_sign(expr, -1) == -1
        wrapped = dsl.wrap_top_level_negation(expr)
        assert wrapped.startswith("-1 * (")
        assert dsl.has_top_level_negation(wrapped) is True


class _DeterministicSignEvaluator:
    """Deterministic evaluator: sign of RankIC tracks top-level negation of a base signal."""

    def __init__(self, cfg: dict, base_positive_expr: str, base_ic: float = -0.028, base_ir: float = -0.14):
        self.cfg = cfg
        self.base_positive_expr = base_positive_expr
        self.base_ic = base_ic
        self.base_ir = base_ir

    def evaluate(self, card: FactorCard, library_exprs: Dict[str, str] | None = None) -> FactorReport:
        chk = dsl.check_with_config(card.expression, self.cfg)
        rep = FactorReport(fid=card.fid, ast_depth=chk.depth, n_ops=chk.n_ops)
        if not chk.ok:
            rep.error = "; ".join(chk.errors)
            return rep
        flipped = dsl.has_top_level_negation(card.expression)
        mult = -1.0 if flipped else 1.0
        # If expression includes "weak", return sub-threshold IC so repair is triggered
        scale = 0.4 if "Ref($close, 3)" in card.expression else 1.0
        ic = self.base_ic * mult * scale
        ir = self.base_ir * mult * scale
        rep.rank_ic_train = ic * 1.1
        rep.rank_ic_valid = ic
        rep.rank_icir_valid = ir
        rep.ic_train, rep.ic_valid = ic, ic
        rep.icir_train, rep.icir_valid = ir, ir
        rep.autocorr_1d = 0.75
        rep.max_corr_lib = 0.1
        rep.causality_ok = True
        rep.sign_consistent = bool(
            np.sign(rep.rank_ic_valid) == np.sign(card.expected_sign)
            and np.sign(rep.rank_ic_train) == np.sign(card.expected_sign)
        )
        return rep


def test_double_negation_repair_admitted_while_true_wrong_sign_rejected(cfg, tmp_path) -> None:
    v1_dir = resolve_path("genomes/v1_canonical")
    genome = Genome.load(v1_dir)
    cfg["inner"]["enable_debate"] = False
    cfg["inner"]["repair_max_attempts"] = 1

    # Scenario A: Researcher proposes raw reversal with expected_sign=-1.
    # Initial engineer writes un-negated weak expr (IC=-0.0112 -> sign_consistent=True, weak IC).
    # Repair engineer wraps with `-1 * (...)` and improves window -> IC=+0.028, IR=+0.14.
    # Static alignment flips card2.expected_sign from -1 to +1 -> sign_consistent=True -> ADMITTED!
    eng_calls_a = {"n": 0}

    def eng_a(messages):
        eng_calls_a["n"] += 1
        if eng_calls_a["n"] == 1:
            return json.dumps({"expression": "$close / Ref($close, 3) - 1", "explanation": "raw reversal"})
        return json.dumps({"expression": "-1 * ($close / Ref($close, 5) - 1)", "explanation": "canonical +1 reversal"})

    diag_fix = lambda m: json.dumps({
        "final": {
            "decay_type": "structural",
            "evidence": [{"tool": "ic_by_year", "key_numbers": "weak"}],
            "narrative": "window too short",
            "fix_suggestion": "use 5-day window with canonical +1 polarity",
        }
    })
    backend_a = MockBackend({
        "researcher": lambda m: json.dumps({
            "hypothesis": "5-day reversal", "mechanism": "behavioral",
            "expected_sign": -1, "data_needed": ["$close"], "tags": ["rev"],
        }),
        "engineer": eng_a,
        "diagnostician": diag_fix,
    })
    llm_a = LLMClient(backend_a, "mock", tmp_path / "cache_a.jsonl")
    ev_a = _DeterministicSignEvaluator(cfg, "$close / Ref($close, 5) - 1", base_ic=-0.028, base_ir=-0.14)
    inner_a = InnerLoop(cfg, genome, llm_a, ev_a, synthetic_tool_ctx_factory, None, Playbook())
    res_a, adm_a = inner_a.run(FactorLibrary(), n_rounds=1, seed=0, tag="case_a")
    assert len(adm_a) == 1
    card_a, rep_a = adm_a[0]
    assert card_a.expected_sign == 1
    assert rep_a.sign_consistent is True
    assert res_a.rounds[0]["repaired"] is True
    assert res_a.rounds[0]["admitted"] is True

    # Scenario B: Researcher falsely claims momentum has expected_sign=+1 on `$close / Ref($close, 5) - 1`,
    # whereas true empirical IC of un-negated expression is -0.028 (opposite direction!).
    # Even if repair engineer tries to slap `-1 * (...)` onto it (flipping IC to +0.028), pure static
    # syntactic flip changes expected_sign from +1 to -1, so sign_consistent stays False -> REJECTED!
    eng_calls_b = {"n": 0}

    def eng_b(messages):
        eng_calls_b["n"] += 1
        if eng_calls_b["n"] == 1:
            return json.dumps({"expression": "$close / Ref($close, 5) - 1", "explanation": "momentum"})
        return json.dumps({"expression": "-1 * ($close / Ref($close, 5) - 1)", "explanation": "flipped"})

    backend_b = MockBackend({
        "researcher": lambda m: json.dumps({
            "hypothesis": "false momentum", "mechanism": "behavioral",
            "expected_sign": 1, "data_needed": ["$close"], "tags": ["mom"],
        }),
        "engineer": eng_b,
        "diagnostician": diag_fix,
    })
    llm_b = LLMClient(backend_b, "mock", tmp_path / "cache_b.jsonl")
    inner_b = InnerLoop(cfg, genome, llm_b, ev_a, synthetic_tool_ctx_factory, None, Playbook())
    res_b, adm_b = inner_b.run(FactorLibrary(), n_rounds=1, seed=0, tag="case_b")
    assert len(adm_b) == 0
    assert res_b.rounds[0]["admitted"] is False
    assert "sign inconsistent" in res_b.rounds[0]["admit_reason"]


def test_repair_prefers_admissible_candidate_even_with_slightly_lower_abs_ic(cfg, tmp_path) -> None:
    v1_dir = resolve_path("genomes/v1_canonical")
    genome = Genome.load(v1_dir)
    cfg["inner"]["enable_debate"] = False

    class _RedundancyRepairEval:
        def evaluate(self, card: FactorCard, library_exprs=None) -> FactorReport:
            if "10" in card.expression:
                # Passes admission: lower |IC|=0.024 but low correlation (0.20) & good IR
                return FactorReport(
                    fid=card.fid, rank_ic_train=0.025, rank_ic_valid=0.024, rank_icir_valid=0.13,
                    max_corr_lib=0.20, ast_depth=3, n_ops=3, causality_ok=True, sign_consistent=True,
                )
            # Initial fails admission due to redundancy (0.85 > 0.70) despite higher |IC|=0.030
            return FactorReport(
                fid=card.fid, rank_ic_train=0.032, rank_ic_valid=0.030, rank_icir_valid=0.14,
                max_corr_lib=0.85, ast_depth=3, n_ops=3, causality_ok=True, sign_consistent=True,
            )

    calls = {"n": 0}

    def eng(m):
        calls["n"] += 1
        expr = "Mean($close, 5) / $close - 1" if calls["n"] == 1 else "Mean($close, 10) / $close - 1"
        return json.dumps({"expression": expr, "explanation": "ok"})

    backend = MockBackend({
        "researcher": lambda m: json.dumps({
            "hypothesis": "h", "mechanism": "liquidity", "expected_sign": 1, "data_needed": ["$close"], "tags": ["t"],
        }),
        "engineer": eng,
        "diagnostician": lambda m: json.dumps({
            "final": {"decay_type": "crowding", "evidence": [], "narrative": "crowded", "fix_suggestion": "use 10d"}
        }),
    })
    llm = LLMClient(backend, "mock", tmp_path / "cache_adm.jsonl")
    inner = InnerLoop(cfg, genome, llm, _RedundancyRepairEval(), synthetic_tool_ctx_factory, None, Playbook())
    res, adm = inner.run(FactorLibrary(), n_rounds=1, seed=0, tag="adm")
    assert len(adm) == 1
    assert adm[0][0].expression == "Mean($close, 10) / $close - 1"
    assert res.rounds[0]["repaired"] is True


# ================================================================== Fix 2: Empty-vs-Nonempty MetaScorer & Gate
class _SyntheticGateData:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.level = AccessLevel.GATE
        self._label_tr = synthetic_series("label", "factor_train")
        self._label_mv = synthetic_series("label", "meta_valid")

    def load(self, exprs: Dict[str, str], segment: str, market=None) -> pd.DataFrame:
        lbl = self._label_tr if segment == "factor_train" else self._label_mv
        out = {}
        for k, v in exprs.items():
            # Create a strongly positive predictive signal on both train and meta_valid
            rng = np.random.default_rng(42)
            noise = pd.Series(rng.normal(0.0, 1.5, len(lbl)), index=lbl.index)
            out[k] = lbl * 0.45 + noise
        return pd.DataFrame(out)

    def label(self, segment: str, market=None) -> pd.Series:
        return self._label_tr if segment == "factor_train" else self._label_mv


def test_empty_champion_vs_positive_candidate_gate_promotes(cfg) -> None:
    gate_data = _SyntheticGateData(cfg)
    scorer = MetaScorer(cfg, gate_data)

    # Empty champion returns zero-baseline aligned to Meta-Valid dates and autocorr = 1.0
    ric_empty, ac_empty = scorer.score({})
    assert isinstance(ric_empty, pd.Series)
    assert len(ric_empty) == len(_SEG_DATES["meta_valid"])
    assert ric_empty.index.name == "datetime"
    assert float(ric_empty.abs().max()) == 0.0
    assert ac_empty == 1.0

    # Empty vs Empty -> t_stat == 0.0 <= tau_k -> rejected cleanly (no NaN)
    g_both_empty = paired_gate(
        ric_empty, ric_empty, k=1,
        turnover_cand=max(0.0, 1.0 - ac_empty),
        turnover_champ=max(0.0, 1.0 - ac_empty),
    )
    assert not g_both_empty.accepted
    assert g_both_empty.t_stat == 0.0
    assert g_both_empty.mean_diff == 0.0
    assert g_both_empty.n_days == len(_SEG_DATES["meta_valid"])

    # Empty champion vs positive non-empty candidate -> finite positive t_stat > tau_k -> ACCEPTED
    ric_cand, ac_cand = scorer.score({"f1": "Mean($close, 5) / $close - 1"})
    assert len(ric_cand) == len(_SEG_DATES["meta_valid"])
    g_promote = paired_gate(
        ric_cand, ric_empty, k=1,
        turnover_cand=max(0.0, 1.0 - ac_cand),
        turnover_champ=max(0.0, 1.0 - ac_empty),
    )
    assert np.isfinite(g_promote.t_stat) and g_promote.t_stat > g_promote.tau_k
    assert g_promote.turnover_ok is True
    assert g_promote.accepted is True
    assert g_promote.n_days == len(_SEG_DATES["meta_valid"])


# ================================================================== Fix 3: role_max_tokens & MetaAgent delimiter
def test_role_max_tokens_and_v2_cache_compatibility(cfg, tmp_path) -> None:
    seen_max_tokens = []

    class _SpyBackend(MockBackend):
        def complete(self, messages, model, temperature, max_tokens, json_mode, role):
            seen_max_tokens.append((role, max_tokens, json_mode))
            return super().complete(messages, model, temperature, max_tokens, json_mode, role)

    # 1) Without role_max_tokens: exact legacy v2 cache key using global max_tokens=1200
    c_base = LLMClient(_SpyBackend(), "mock", tmp_path / "base.jsonl", max_tokens=1200)
    msgs = [{"role": "user", "content": "ping"}]
    c_base.chat("meta", msgs, "t_base")
    assert seen_max_tokens[-1] == ("meta", 1200, True)
    expected_key = LLMClient.cache_key("mock", msgs, 0.7, "t_base", max_tokens=1200, json_mode=True, thinking=None)
    assert expected_key in c_base._cache_v2

    # 2) With role_max_tokens: role-specific max_tokens applied to backend, cache key & ledger estimate
    led = BudgetLedger(tmp_path / "L.jsonl", "main_rsi_v2", 2000.0, PriceTable(0.04, 2.0, 8.0))
    c_roles = LLMClient(
        _SpyBackend(),
        "mock",
        tmp_path / "roles.jsonl",
        ledger=led,
        max_tokens=2500,
        role_max_tokens={"meta": 6000, "engineer": 2500},
    )
    assert c_roles.max_tokens_for("meta") == 6000
    assert c_roles.max_tokens_for("engineer") == 2500
    assert c_roles.max_tokens_for("critic") == 2500
    c_roles.chat("meta", msgs, "t_meta", json_mode=False)
    c_roles.chat("critic", msgs, "t_critic", json_mode=True)
    assert seen_max_tokens[-2] == ("meta", 6000, False)
    assert seen_max_tokens[-1] == ("critic", 2500, True)

    # Verify build_client forwards role_max_tokens from main_rsi_v2.yaml
    cfg_v2 = load_config("configs/exp/main_rsi_v2.yaml")
    c_v2 = build_client(cfg_v2, tmp_path / "v2.jsonl", None, None, mock=True)
    assert c_v2.max_tokens == 2500
    assert c_v2.max_tokens_for("meta") == 6000
    assert c_v2.max_tokens_for("engineer") == 2500
    assert c_v2.max_tokens_for("diagnostician") == 2500


def test_meta_agent_dual_mode_delimiter_and_self_edit_no_truncation(tmp_path) -> None:
    # 1) Long Python policy via JSON metadata header + raw delimiter block (no JSON escaping!)
    long_py = (
        '"""Long policy with quotes "hello" and \\n escapes."""\n'
        "def repair_hints(diagnosis):\n"
        '    return ["hint with \\"quotes\\" and newline", "second hint"]\n'
        + "".join(f"# comment line {i}\n" for i in range(80))
    )
    reply_delim = (
        '{"bottleneck": "repair rate 0%", "rationale": "add hints", '
        '"prediction": {"metric": "repair_success_rate", "direction": "up", "target": 0.2}}\n'
        f"{SLOT_BEGIN}\n{long_py}{SLOT_END}\n"
    )
    parsed = parse_meta_proposal(reply_delim)
    assert parsed is not None
    assert parsed["bottleneck"] == "repair rate 0%"
    assert parsed["prediction"]["metric"] == "repair_success_rate"
    assert parsed["new_content"] == long_py

    # 2) Self-editing meta/meta_reflect.md (contains inner <<<SLOT_BEGIN>>> ... <<<SLOT_END>>>!)
    v1_genome = Genome.load(resolve_path("genomes/v1_canonical"))
    reflect_src = v1_genome.read("meta/meta_reflect.md")
    assert SLOT_BEGIN in reflect_src and SLOT_END in reflect_src
    edited_reflect = reflect_src + "\n<!-- tuned meta prompt -->\n"
    reply_self = (
        '{"bottleneck": "meta quality", "rationale": "clarify", '
        '"prediction": {"metric": "admission_rate", "direction": "up", "target": 0.15}}\n'
        f"{SLOT_BEGIN}\n{edited_reflect}{SLOT_END}\n"
    )
    parsed_self = parse_meta_proposal(reply_self)
    assert parsed_self is not None
    assert SLOT_BEGIN in parsed_self["new_content"]
    assert SLOT_END in parsed_self["new_content"]
    assert "<!-- tuned meta prompt -->" in parsed_self["new_content"]

    # 3) Backward-compatible pure JSON mode
    reply_json = json.dumps({
        "bottleneck": "old",
        "rationale": "json mode",
        "new_content": "def admit(report, library, card):\n    return {'admit': False, 'reason': 'x'}\n",
        "prediction": {"metric": "admission_rate", "direction": "up", "target": 0.1},
    })
    parsed_json = parse_meta_proposal(reply_json)
    assert parsed_json is not None
    assert "def admit" in parsed_json["new_content"]

    # 4) Full MetaAgent.propose with v1_canonical uses json_mode=False and parses delimiter output cleanly
    recorded_json_modes = []

    class _DelimBackend(MockBackend):
        def complete(self, messages, model, temperature, max_tokens, json_mode, role):
            recorded_json_modes.append((role, json_mode))
            if role == "meta":
                return reply_self, super().complete(messages, model, temperature, max_tokens, json_mode, role)[1]
            return super().complete(messages, model, temperature, max_tokens, json_mode, role)

    llm = LLMClient(_DelimBackend(), "mock", tmp_path / "meta.jsonl", max_tokens=2500, role_max_tokens={"meta": 6000})
    ma = MetaAgent(llm)
    patch = ma.propose(v1_genome, "meta/meta_reflect.md", {"rounds": 15}, [], "test/meta")
    assert recorded_json_modes[-1] == ("meta", False)
    assert "{{slot_content}}" in patch.new_content
    assert SLOT_BEGIN in patch.new_content and SLOT_END in patch.new_content


# ================================================================== Fix 4: v1_canonical & main_rsi_v2 config
def test_v1_canonical_genome_contract_and_main_rsi_v2_config(tmp_path) -> None:
    cfg_v2 = load_config("configs/exp/main_rsi_v2.yaml")
    assert cfg_v2["experiment"]["name"] == "main_rsi_v2"
    assert cfg_v2["experiment"]["budget_key"] == "main_rsi_v2"
    assert cfg_v2["budget"]["total_rmb"] >= 5000.0
    assert cfg_v2["budget"]["per_experiment_rmb"]["main_rsi_v2"] >= 2000.0
    assert cfg_v2["llm"]["max_tokens"] == 2500
    assert cfg_v2["llm"]["role_max_tokens"]["meta"] == 6000
    assert cfg_v2["inner"]["rounds_per_run"] == 15
    assert cfg_v2["inner"]["react_max_steps"] == 5
    assert cfg_v2["inner"]["repair_max_attempts"] == 2
    assert cfg_v2["inner"]["engineer_max_retries"] == 2
    assert cfg_v2["outer"]["generations"] == 12
    assert cfg_v2["outer"]["seed_genome"] == "v1_canonical"

    # Contract check on genomes/v1_canonical
    v1_dir = resolve_path("genomes/v1_canonical")
    g = Genome.load(v1_dir)
    assert g.version == "v1_canonical"
    assert g.contract_check() == []

    # Manifest verification passes cleanly
    assert verify(resolve_path("alphagodel/core/MANIFEST.sha256.json")) == []

    # Mock outer-loop 2-gen smoke with v1_canonical + MetaScorer empty-to-nonempty promotion
    seed = tmp_path / "genomes" / "v1_canonical"
    shutil.copytree(v1_dir, seed)
    cfg_small = load_config("configs/exp/main_rsi_v2.yaml")
    cfg_small["inner"]["rounds_per_run"] = 2
    cfg_small["outer"]["meta_slot_every"] = 2
    llm = build_client(cfg_small, tmp_path / "smoke.jsonl", None, None, mock=True)
    gate_data = _SyntheticGateData(cfg_small)
    scorer = MetaScorer(cfg_small, gate_data)
    ev = _DeterministicSignEvaluator(cfg_small, "", base_ic=0.03, base_ir=0.15)

    def factory(genome, pb):
        return InnerLoop(cfg_small, genome, llm, ev, synthetic_tool_ctx_factory, None, pb)

    loop = OuterLoop(
        cfg_small, MetaAgent(llm), factory, scorer.score,
        Archive(tmp_path / "archive", seed_version="v1_canonical"),
        seed, tmp_path / "run", smoke_run=lambda gen: [], manifest_path=None,
    )
    loop.run(2)
    hist = loop.archive.history()
    assert [h["version"] for h in hist] == ["g001", "g002"]
    assert all(h["status"] == "evaluated" for h in hist)
    assert hist[1]["slot_changed"].startswith("meta/")
