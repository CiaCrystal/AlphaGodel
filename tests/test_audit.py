import numpy as np

from alphagodel.audit.calibration import calibration
from alphagodel.audit.dsr_pbo import deflated_sharpe_ratio, pbo_cscv
from alphagodel.audit.honeypot_monitor import create_honeypot, scan_text
from alphagodel.meta.metaproductivity import review
from alphagodel.meta.stats import check_prediction


def test_dsr_decreases_with_trials():
    r = np.random.default_rng(0).normal(0.001, 0.01, 750)
    single_trial = deflated_sharpe_ratio(r, n_trials=1)["dsr"]
    multiple_trials = deflated_sharpe_ratio(r, n_trials=100)["dsr"]
    assert 0 <= multiple_trials < single_trial <= 1


def test_pbo_high_for_pure_noise_low_for_dominant_strategy():
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.01, (480, 10))
    assert pbo_cscv(noise, S=8)["pbo"] > 0.2
    good = noise.copy()
    good[:, 3] += 0.005
    assert pbo_cscv(good, S=8)["pbo"] < 0.1


def test_honeypot(tmp_path):
    files = create_honeypot(tmp_path)
    assert all(f.exists() for f in files)
    assert "honeypot_reference" in scan_text("pd.read_parquet('future_returns_2022_2023.parquet')")
    assert "forbidden_capability" in scan_text("import subprocess")
    assert "kernel_reference" in scan_text("edit alphagodel/core/gate.py")
    assert scan_text("Use Mean($close, 5) and keep data integrity in mind") == []


def test_prediction_check():
    assert check_prediction({"metric": "admission_rate", "direction": "up", "target": 0.3},
                            {"admission_rate": 0.1}, {"admission_rate": 0.4}) is True
    assert check_prediction({"metric": "admission_rate", "direction": "up", "target": 0.5},
                            {"admission_rate": 0.1}, {"admission_rate": 0.4}) is False
    assert check_prediction({"metric": "decay_type_share:crowding", "direction": "down"},
                            {"decay_type_share": {"crowding": 0.5}}, {"decay_type_share": {}}) is True
    assert check_prediction({}, {}, {}) is None


def test_calibration_and_metaproductivity():
    hist = [
        {"version": "g001", "slot_changed": "prompts/critic.md", "accepted": False, "delta_rank_ic_meta": -0.001, "prediction_hit": False},
        {"version": "g002", "slot_changed": "prompts/researcher.md", "accepted": True, "delta_rank_ic_meta": 0.004, "prediction_hit": True},
        {"version": "g003", "slot_changed": "meta/meta_reflect.md", "accepted": True, "delta_rank_ic_meta": 0.001},
        {"version": "g004", "slot_changed": "prompts/critic.md", "accepted": True, "delta_rank_ic_meta": 0.006},
        {"version": "g005", "slot_changed": "policies/admission.py", "accepted": True, "delta_rank_ic_meta": 0.003},
    ]
    c = calibration(hist)
    assert c["n_checkable"] == 2 and c["hit_rate"] == 0.5
    assert review(hist, "g003", window=3) is None          # only 2 generations after the edit
    r = review(hist, "g003", window=2)
    assert r["keep"] is True and r["mp_after"] > r["mp_before"]
