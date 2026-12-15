"""Offline tests for low-turnover admission, mechanism diversity and Ours+ evaluation."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from alphagodel.config import load_config, resolve_path
from alphagodel.core.evaluator import top_k_long_excess, top_k_summary
from alphagodel.core.integrity import verify
from alphagodel.meta.genome import Genome
from scripts.eval_ours_plus_valid import evaluate_ours_plus_valid, main


def test_v2_low_turnover_genome_contract_and_autocorr_guardrail() -> None:
    g = Genome.load(resolve_path("genomes/v2_low_turnover"))
    assert g.version == "v2_low_turnover"
    assert g.contract_check() == []

    admit_fn = g.func("policies/admission.py", "admit")
    base_rep = {
        "error": None,
        "rank_ic_valid": 0.025,
        "rank_icir_valid": 0.14,
        "sign_consistent": True,
        "max_corr_lib": 0.25,
        "ast_depth": 5,
    }
    # High-turnover single-day factor (autocorr=0.08) MUST be rejected
    rej_hi_to = admit_fn({**base_rep, "autocorr_1d": 0.08}, {}, {})
    assert rej_hi_to["admit"] is False
    assert "turnover" in rej_hi_to["reason"].lower()

    # Smooth low-turnover factor (autocorr=0.72) MUST be admitted
    acc_lo_to = admit_fn({**base_rep, "autocorr_1d": 0.72}, {}, {})
    assert acc_lo_to["admit"] is True

    # Stricter redundancy bound (0.68 > 0.65) rejected
    rej_corr = admit_fn({**base_rep, "autocorr_1d": 0.75, "max_corr_lib": 0.68}, {}, {})
    assert rej_corr["admit"] is False


def test_search_policy_balances_underrepresented_mechanisms() -> None:
    g = Genome.load(resolve_path("genomes/v2_low_turnover"))
    plan_fn = g.func("policies/search_policy.py", "plan")

    # When library is already saturated with behavioral factors, explore MUST target non-behavioral mechanisms
    state = {
        "round": 0,
        "seed": 42,
        "library": {
            "size": 2,
            "top": [{"fid": "f1"}, {"fid": "f2"}],
            "mechanism_counts": {"behavioral": 5},
        },
        "recent_rounds": [],
        "decaying": [],
    }
    picked_notes = []
    for r in range(10):
        st = {**state, "round": r}
        act = plan_fn(st)
        assert act["mode"] == "explore"
        picked_notes.append(act["note"])
    assert all("mechanism=behavioral" not in note for note in picked_notes)
    assert any(m in " ".join(picked_notes) for m in ("risk_premium", "liquidity", "microstructure", "information_diffusion"))


def test_top_k_long_excess_detects_long_side_vs_short_side_alpha() -> None:
    dates = pd.bdate_range("2020-01-02", periods=40)
    insts = [f"S{i:03d}" for i in range(60)]
    idx = pd.MultiIndex.from_product([dates, insts], names=["datetime", "instrument"])
    rng = np.random.default_rng(7)
    # Construct factor where top-10 stocks earn +2%/day and bottom-50 earn 0%
    f_vals = np.tile(np.arange(60, dtype=float), len(dates))
    y_vals = np.tile(np.where(np.arange(60) >= 50, 0.02, 0.0), len(dates)) + rng.normal(0, 1e-4, len(idx))
    f = pd.Series(f_vals, index=idx)
    y = pd.Series(y_vals, index=idx)

    ex = top_k_long_excess(f, y, k=10, min_stocks=30)
    assert len(ex) == len(dates)
    s = top_k_summary(ex)
    # Universe mean = 10/60 * 0.02 = 0.003333 -> Top-10 excess ~= 0.016667
    assert abs(s["mean_daily"] - (0.02 - 0.02 / 6.0)) < 1e-3
    assert s["hit_rate"] == 1.0
    assert s["ir"] > 10.0


def test_main_rsi_v3_config_and_ours_plus_valid_synthetic() -> None:
    cfg = load_config("configs/exp/main_rsi_v3.yaml")
    assert cfg["experiment"]["name"] == "main_rsi_v3"
    assert cfg["experiment"]["budget_key"] == "main_rsi_v3"
    assert cfg["outer"]["seed_genome"] == "v2_low_turnover"
    assert "main_rsi_v2" in cfg["budget"]["per_experiment_rmb"]
    assert "main_rsi_v3" in cfg["budget"]["per_experiment_rmb"]

    assert verify(resolve_path("alphagodel/core/MANIFEST.sha256.json")) == []

    res = evaluate_ours_plus_valid(
        cfg,
        [("synth_v3", {"f1": "-1 * Corr($close / Ref($close, 1), $volume, 20)", "f2": "EMA(($close - $vwap) / ($high - $low + 1e-12), 10)"})],
        bt_configs=((15, 3),),
        synthetic=True,
    )
    assert res["final_test_touched"] is False
    assert res["access_level"] == "GATE"
    assert res["segments_evaluated"] == ["factor_valid", "meta_valid"]
    op = res["methods"]["synth_v3"]["ours_plus"]
    assert op["effective_discovered"] >= 1
    assert op["discovered_gain_share"] > 0.0
    mv_m = op["segments"]["meta_valid"]["marginal_vs_b1"]
    assert mv_m["delta_rank_ic"] > 0.0
    assert mv_m["rank_ic_nw_tstat"] > 0.0
    assert mv_m["delta_top_k_ann_excess"] > 0.0


def test_ours_plus_synthetic_cli_without_run_artifacts(capsys) -> None:
    main(["--synthetic"])
    result = json.loads(capsys.readouterr().out)
    assert result["synthetic"] is True
    assert result["segments_evaluated"] == ["factor_valid", "meta_valid"]
    assert result["b1_alpha158"]["n_features"] > 0
    method = result["methods"]["demo"]
    assert method["standalone_linear_icir"]["segments"]
    assert method["standalone_lgbm"]["segments"]
    assert method["ours_plus"]["n_discovered"] == 2


def test_ours_plus_missing_library_is_not_an_empty_portfolio(tmp_path, capsys) -> None:
    with pytest.raises(SystemExit) as error:
        main(["--runs", str(tmp_path), "--synthetic"])
    assert error.value.code == 2
    assert "missing factor library" in capsys.readouterr().err
