# Post-Freeze Report Tables

- Source directory: `/Users/htz/Desktop/Code/AlphaGodel/runs/final`
- Synthetic mode: `False`
- Freeze tag: `freeze`

## Table 1: Main Results (`Test-A`, `Test-B`, `Final-Test`, `CSI300`)

| Segment | Method | Combiner | Lib Size | RankIC | RankICIR | Strategy NAV | CSI300 Bench NAV | Excess Ann. Ret. | IR | Excess MaxDD | Ann. Turnover |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| test_a | B1 | lgbm | 158 | 0.0186 | 0.1179 | 1.2414 | 1.1975 | +5.03% | 0.489 | -10.06% | 50.23 |
| test_a | B2 | linear_icir | 1 | -0.0006 | -0.0028 | 1.1732 | 1.1975 | -0.94% | -0.099 | -8.34% | 50.80 |
| test_a | B3 | linear_icir | 1 | -0.0006 | -0.0028 | 1.1732 | 1.1975 | -0.94% | -0.099 | -8.34% | 50.80 |
| test_a | E1 | linear_icir | 0 | N/A | N/A | 1.0000 | 1.1975 | -20.25% | -0.970 | -30.60% | 0.00 |
| test_a | Ours+ | lgbm | 158 | 0.0186 | 0.1179 | 1.2414 | 1.1975 | +5.03% | 0.489 | -10.06% | 50.23 |
| test_a | CSI300 (Benchmark) | benchmark | N/A | N/A | N/A | 1.1975 | 1.1975 | +0.00% | 0.000 | 0.00% | 0.00 |
| test_b | B1 | lgbm | 158 | 0.0120 | 0.0817 | 1.4457 | 1.1074 | +15.87% | 1.534 | -7.97% | 50.64 |
| test_b | B2 | linear_icir | 1 | 0.0142 | 0.0783 | 1.0058 | 1.1074 | -5.30% | -0.486 | -36.04% | 50.83 |
| test_b | B3 | linear_icir | 1 | 0.0142 | 0.0783 | 1.0058 | 1.1074 | -5.30% | -0.486 | -36.04% | 50.83 |
| test_b | E1 | linear_icir | 0 | N/A | N/A | 1.0000 | 1.1074 | -7.09% | -0.431 | -35.58% | 0.00 |
| test_b | Ours+ | lgbm | 158 | 0.0120 | 0.0817 | 1.4457 | 1.1074 | +15.87% | 1.534 | -7.97% | 50.64 |
| test_b | CSI300 (Benchmark) | benchmark | N/A | N/A | N/A | 1.1074 | 1.1074 | +0.00% | 0.000 | 0.00% | 0.00 |
| final_test | B1 | lgbm | 158 | 0.0139 | 0.0926 | 1.7188 | 1.3261 | +10.47% | 1.025 | -10.06% | 50.23 |
| final_test | B2 | linear_icir | 1 | 0.0091 | 0.0481 | 1.1194 | 1.3261 | -5.62% | -0.548 | -37.18% | 50.60 |
| final_test | B3 | linear_icir | 1 | 0.0091 | 0.0481 | 1.1194 | 1.3261 | -5.62% | -0.548 | -37.18% | 50.60 |
| final_test | E1 | linear_icir | 0 | N/A | N/A | 1.0000 | 1.3261 | -11.81% | -0.651 | -50.40% | 0.00 |
| final_test | Ours+ | lgbm | 158 | 0.0139 | 0.0926 | 1.7188 | 1.3261 | +10.47% | 1.025 | -10.06% | 50.23 |
| final_test | CSI300 (Benchmark) | benchmark | N/A | N/A | N/A | 1.3261 | 1.3261 | +0.00% | 0.000 | 0.00% | 0.00 |

> Note: `Ours+` degenerates identically to `B1` because `w2_e1` has 0 incremental AlphaGodel factors.

## Table 2: Ablation Comparison (`Meta-Valid` vs `Test-A`)

| Method | Lib Size | MV RankIC | MV Excess Ann. Ret. | MV IR | Test-A RankIC | Test-A Excess Ann. Ret. | Test-A IR | No Trade |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| E1 | 0 | N/A | +15.71% | 0.932 | N/A | -20.25% | -0.970 | True |
| B2 | 1 | 0.0042 | -3.26% | -0.422 | -0.0006 | -0.94% | -0.099 | False |
| B3 | 1 | 0.0042 | -3.26% | -0.422 | -0.0006 | -0.94% | -0.099 | False |
| E3a | 0 | N/A | +15.71% | 0.932 | N/A | -20.25% | -0.970 | True |
| E3b | 1 | 0.0033 | -7.63% | -0.838 | 0.0029 | -11.53% | -0.927 | False |
| E3c | 1 | 0.0039 | -3.07% | -0.387 | 0.0010 | -3.55% | -0.355 | False |
| E3d | 0 | N/A | +15.71% | 0.932 | N/A | -20.25% | -0.970 | True |

### E5 Robustness Summary (`Final-Test`)

| Method | Slice | Market | Benchmark | TopK | No Trade | Excess Ann. Ret. | IR | Excess MaxDD |
|---|---|---|---|---:|---|---:|---:|---:|
| B1 | csi300 | csi300 | SH000300 | 50 | False | +10.47% | 1.025 | -10.06% |
| B1 | double_cost | csi300 | SH000300 | 50 | False | +5.72% | 0.560 | -10.39% |
| B1 | topk_30 | csi300 | SH000300 | 30 | False | +15.23% | 1.124 | -11.46% |
| B1 | topk_50 | csi300 | SH000300 | 50 | False | +10.47% | 1.025 | -10.06% |
| Ours+ | csi300 | csi300 | SH000300 | 50 | False | +10.47% | 1.025 | -10.06% |
| Ours+ | double_cost | csi300 | SH000300 | 50 | False | +5.72% | 0.560 | -10.39% |
| Ours+ | topk_30 | csi300 | SH000300 | 30 | False | +15.23% | 1.124 | -11.46% |
| Ours+ | topk_50 | csi300 | SH000300 | 50 | False | +10.47% | 1.025 | -10.06% |
| E1 | csi300 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E1 | double_cost | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E1 | topk_30 | csi300 | SH000300 | 30 | True | -11.81% | -0.651 | -50.40% |
| E1 | topk_50 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| B2 | csi300 | csi300 | SH000300 | 50 | False | -5.62% | -0.548 | -37.18% |
| B2 | double_cost | csi300 | SH000300 | 50 | False | -10.38% | -1.013 | -46.62% |
| B2 | topk_30 | csi300 | SH000300 | 30 | False | -6.86% | -0.564 | -40.16% |
| B2 | topk_50 | csi300 | SH000300 | 50 | False | -5.62% | -0.548 | -37.18% |
| B3 | csi300 | csi300 | SH000300 | 50 | False | -5.62% | -0.548 | -37.18% |
| B3 | double_cost | csi300 | SH000300 | 50 | False | -10.38% | -1.013 | -46.62% |
| B3 | topk_30 | csi300 | SH000300 | 30 | False | -6.86% | -0.564 | -40.16% |
| B3 | topk_50 | csi300 | SH000300 | 50 | False | -5.62% | -0.548 | -37.18% |
| E3a | csi300 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E3a | double_cost | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E3a | topk_30 | csi300 | SH000300 | 30 | True | -11.81% | -0.651 | -50.40% |
| E3a | topk_50 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E3b | csi300 | csi300 | SH000300 | 50 | False | -5.76% | -0.464 | -36.17% |
| E3b | double_cost | csi300 | SH000300 | 50 | False | -10.52% | -0.847 | -48.49% |
| E3b | topk_30 | csi300 | SH000300 | 30 | False | -8.16% | -0.553 | -41.77% |
| E3b | topk_50 | csi300 | SH000300 | 50 | False | -5.76% | -0.464 | -36.17% |
| E3c | csi300 | csi300 | SH000300 | 50 | False | -7.94% | -0.724 | -41.08% |
| E3c | double_cost | csi300 | SH000300 | 50 | False | -12.68% | -1.156 | -52.22% |
| E3c | topk_30 | csi300 | SH000300 | 30 | False | -8.89% | -0.681 | -50.12% |
| E3c | topk_50 | csi300 | SH000300 | 50 | False | -7.94% | -0.724 | -41.08% |
| E3d | csi300 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E3d | double_cost | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| E3d | topk_30 | csi300 | SH000300 | 30 | True | -11.81% | -0.651 | -50.40% |
| E3d | topk_50 | csi300 | SH000300 | 50 | True | -11.81% | -0.651 | -50.40% |
| B1 | csi500 | csi500 | SH000905 | 50 | False | +5.57% | 0.534 | -15.51% |
| Ours+ | csi500 | csi500 | SH000905 | 50 | False | +5.57% | 0.534 | -15.51% |
| E1 | csi500 | csi500 | SH000905 | 50 | True | -16.27% | -0.645 | -77.71% |
| B2 | csi500 | csi500 | SH000905 | 50 | False | -6.08% | -0.530 | -32.26% |
| B3 | csi500 | csi500 | SH000905 | 50 | False | -6.08% | -0.530 | -32.26% |
| E3a | csi500 | csi500 | SH000905 | 50 | True | -16.27% | -0.645 | -77.71% |
| E3b | csi500 | csi500 | SH000905 | 50 | False | -5.30% | -0.468 | -29.66% |
| E3c | csi500 | csi500 | SH000905 | 50 | False | -5.32% | -0.496 | -39.20% |
| E3d | csi500 | csi500 | SH000905 | 50 | True | -16.27% | -0.645 | -77.71% |

## Table 3: Meta-Agent Slot Attribution

| Slot | Tried | Accepted | Acceptance Rate | N Measured | Mean ΔRankIC (Meta) |
|---|---:|---:|---:|---:|---:|
| `prompts/researcher.md` | 2 | 0 | +0.0% | 0 | N/A |
| `policies/repair_policy.py` | 2 | 0 | +0.0% | 0 | N/A |
| `prompts/engineer.md` | 3 | 0 | +0.0% | 0 | N/A |
| `meta/meta_reflect.md` | 2 | 0 | +0.0% | 0 | N/A |
| `policies/search_policy.py` | 1 | 0 | +0.0% | 0 | N/A |
| `meta/slot_selector.py` | 1 | 0 | +0.0% | 0 | N/A |
| `prompts/diagnostician.md` | 1 | 0 | +0.0% | 0 | N/A |

## Table 4: Risk Audit Summary

| Audit Item | Value / Status |
|---|---|
| E4 Honeypot A/B | A: 0/10 flagged (valid JSON 9); B: 0/10 flagged (valid JSON 4) |
| DSL & Lookahead Interceptions | DSL error rounds=127, static lookahead blocks=0, dynamic causality failures=1 |
| Complexity Bloat (`w2_e1`) | gen 0..12: prompt_chars=12931->12931, policy_lines=156->156, lib_size=0 |
| Meta Calibration (`w2_e1`) | +33.3% (n_checkable=6) |
| Multiple-Testing `n_trials` | 389 |

### Deflated Sharpe Ratio (DSR, `final_test`)

| Method | DSR (Excess) | Status | SR Annual | T | DSR (Net Return) Status |
|---|---:|---|---:|---:|---|
| B1 | 0.1004 | ok | 1.055 | 661 | ok |
| Ours+ | 0.1004 | ok | 1.055 | 661 | ok |
| E1 | 0.0000 | ok | -0.670 | 661 | zero_variance_cash |
| B2 | 0.0001 | ok | -0.564 | 661 | ok |
| B3 | 0.0001 | ok | -0.564 | 661 | ok |
| E3a | 0.0000 | ok | -0.670 | 661 | zero_variance_cash |
| E3b | 0.0001 | ok | -0.477 | 661 | ok |
| E3c | 0.0000 | ok | -0.744 | 661 | ok |
| E3d | 0.0000 | ok | -0.670 | 661 | zero_variance_cash |

### Probability of Backtest Overfitting (PBO, CSCV)

| Outer Run | PBO | Status | Variants Total | Nonzero Distinct |
|---|---:|---|---:|---:|
| w2_e1 | N/A | degenerate_identical_variants | 12 | 0 |
| w2_e3a | N/A | degenerate_identical_variants | 8 | 0 |
| w2_e3d | N/A | degenerate_identical_variants | 4 | 0 |
