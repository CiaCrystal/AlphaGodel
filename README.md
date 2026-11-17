# AlphaGodel

**A significance-gated, recursively self-improving LLM alpha-research agent on Qlib (China A-shares).**

> 《量化金融与深度学习》期末项目 · 方向三：AI 前沿框架 —— 递归自我改进（RSI）
> 方案：双层 RSI（思路 B）+ 自我改进收益-风险审计（思路 D）

AlphaGodel 由两层组成。**内层**是一个多角色 Agent Team，完成“因子猜想 → Qlib 表达式 → 回测 → IC 衰减诊断（ReAct 工具调用）→ 修正 → 入库”的闭环。**外层**的 Meta-Agent 每代只改写内层基因组（prompt / policy）中的**一个槽位**，并且要给出可证伪的预期。新版本必须在隔离的 Meta-Valid 区间上，通过**按试验次数加严的配对 Newey-West 显著性检验**，才能替换现任版本；每隔 4 代，Meta-Agent 还可以改写自己。整个过程由 Safe-RSI 审计模块记录：蜜罐、动态因果检验、DSR/PBO 校正、选择 gap 曲线。

```mermaid
flowchart LR
    G[("Genome vk<br/>prompts + policies + meta")] --> I["Inner Agent Team<br/>Blue/Red debate → Engineer → Evaluator → ReAct Diagnostician → Curator"]
    I -->|"failure statistics"| M["Meta-Agent<br/>single-slot patch + falsifiable prediction"]
    M --> V["5-stage validation"] --> P["paired run: champion vs candidate<br/>same library snapshot & seed"]
    P --> S{"significance gate<br/>t_NW > max(1.65, √(2 ln k))"}
    S -->|accept| G
    L[("Factor library")] --> PM["Portfolio Manager → PortfolioOrder"] --> BT["Qlib TopkDropout backtest"]
```

## Repository layout

```text
AlphaGodel/
├── AGENTS.md                 # read-me-first for AI coding agents
├── docs/
│   ├── design/               # 方案文档：00 思路 · 01 总体方案 · 02 架构 · 03 实验 · 04 分工计划
│   └── handoff/HANDOFF.md    # 交接文档（状态、决策、待办、会话日志）—— 每次工作结束必须更新
├── configs/                  # base.yaml + exp/*.yaml（单继承 + 深合并）
├── alphagodel/
│   ├── core/                 # 受保护内核（哈希锁定）：data, dsl, evaluator, composite, backtest, gate, llm, budget, integrity ...
│   ├── tools/                # 受保护的 ReAct 诊断工具
│   ├── agents/               # 内层 Agent Team 运行时
│   ├── meta/                 # 外层：genome, meta_agent, patcher, archive, metaproductivity, outer_loop
│   ├── audit/                # 蜜罐、DSR/PBO、gap 曲线、复杂度、校准度
│   ├── runtime.py            # 组件装配
│   └── synthetic.py          # 离线合成组件（开发/测试用，绝不用于报告结果）
├── genomes/v0/               # 初始基因组（9 个槽位）；archive/ 为运行时生成的版本
├── scripts/                  # 00–06 流水线脚本 + 工具脚本
├── tests/                    # pytest
├── data/                     # qlib_data（不入库，见 data/README.md）、macro 缓存
└── runs/                     # 实验输出（不入库，仅 REGISTRY.md）
```

## Quick start

```bash
# 1) environment (Python 3.11 recommended; on macOS, `brew install libomp` for LightGBM)
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill DEEPSEEK_API_KEY

# 2) data: see data/README.md (expects data/qlib_data/cn_data, 2000-01-04 .. 2026-09-30)
python scripts/00_check_data.py

# 3) offline checks (zero cost, no Qlib needed)
pytest -q
python scripts/02_run_inner.py --mock --synthetic --rounds 3 --run-name demo_inner
python scripts/03_run_rsi.py  --mock --synthetic --generations 2 --run-name demo_rsi --no-manifest

# 4) offline manifest & historical replay checks (zero cost, no API key needed)
python scripts/build_manifest.py
python scripts/build_data_manifest.py --verify-only
python scripts/fetch_macro.py --verify-only
python scripts/02_run_inner.py --historical-manifest configs/replay/r007_t02_real_inner_v4.json --run-name t02r_historical_replay_r007
python scripts/dev_m1_integration.py --mode all --clean

# 5) real runs (lock the kernel first)
python scripts/calibrate_llm_price.py --n 20             # day 1: calibrate price
python scripts/01_baseline_alpha158.py --eval-segment factor_valid
python scripts/03_run_rsi.py --config configs/exp/main_rsi.yaml
python scripts/04_run_ablation.py configs/exp/baseline_fixed_v0.yaml
```

## Reproducing results without an API key

Every LLM response is cached in `runs/<exp>/llm_cache.jsonl`, keyed by prompt and call position. After the project is frozen, the final caches are committed with `git add -f`. Add `--replay` to any script to rerun it entirely from cache: no network access and no cost.

## Data split (four-way + lockbox)

| Segment | Period | Visible to |
|---|---|---|
| Factor-Train | 2012-01-01 – 2019-12-31 | inner agents / tools |
| Factor-Valid | 2020-01-01 – 2021-12-31 | inner agents / tools |
| Meta-Valid | 2022-01-01 – 2023-12-31 | significance gate only (scalar to Meta-Agent) |
| Final-Test | 2024-01-01 – 2026-09-30 (Test-A 2024, Test-B 2025+) | `scripts/05_final_test.py`, once |

Each segment after the first starts 5 trading days late (embargo). Access is enforced by `alphagodel/core/data.py`. Kernel-constructed labels and forward returns use a bounded embargo buffer up to the day before the subsequent active segment, preventing tail truncation while strictly eliminating lookahead leakage.

## Data disclosure

Systematically audited by [00_check_data.py](scripts/00_check_data.py) on `data/qlib_data/cn_data`:

### 1. Empirically Verified Facts (Programmatically Asserted)
- **Calendar & Coverage**: `2000-01-04` .. `2026-09-30` (`6,482` trading days).
- **First-Day Close Normalization**: The first valid `$close` across representative stocks (`SH600000`, `SH600519`, `SZ000001`, `SZ000002`, `SZ300750`) equals exactly `1.000000`. It represents cumulative backward-adjusted return multiple since first trading date in dataset, not nominal share price.
- **OHLC / VWAP Scale Consistency**: Strict bounds adherence (`low <= vwap <= high` at `100.00%`, `low <= min(open, close)` and `high >= max(open, close)` at `100.00%`). `$adjclose / $close` is a stock-specific constant scale (sample standard deviation `1.14e-6` to `2.07e-5`).
- **Amount Identity**: Across all valid trading days, `$amount / ($vwap * $volume)` has a median of `0.1000000015` with maximum deviation from `0.1` of `<= 2.24e-8`.
- **Constituent Continuity**: Point-in-time CSI300 constituents (`300` per single day, semi-annual rebalance union `308–328`), updated through `2026-06-30`.
- **Dual Benchmarks**: Both `SH000300` and `SH000905` have complete `100%` daily row coverage across `2012-01-01` .. `2026-09-30` (`3,581/3,581` trading days, `0` NaNs).

### 2. Inferred Format Conventions
- **Volume & Amount Units**: The algebraic identity `$amount = 0.1 * $vwap * $volume` is consistent with volume being inverse-factor adjusted (`raw_lots / $factor`) and amount being in thousand RMB.
- **Price Adjustment**: `$open, $high, $low, $close, $vwap` are backward-adjusted; ex-rights dates (e.g. `SH600519` on `2014-06-25`) have continuous backward-adjusted prices without mechanical cliff drops. `$change` stores raw unadjusted price change.

### 3. Unknown Upstream Aspects & Snapshot Identity
- **Upstream Provenance**: Upstream binary generation pipeline from raw exchanges is not verifiable from local binary files alone; canonical zipped snapshot sharing path for external reproduction remains to be populated by humans before final freeze.
- **Timestamp & Cutoff Caveat**: Filesystem timestamp `2026-10-04` is the mtime of unzipped binary files, not cryptographic proof of vendor release date. Official static pre-training knowledge cutoff for `DeepSeek-V4.1-Flash-1017` is not publicly disclosed; `Test-B` (`2025-01..2026-09`) is NOT claimed to be guaranteed post-cutoff, and overfitting protection relies on kernel lockbox permissions, zero test feedback, and offline runtime execution.
- **Snapshot Identity (`v4`)**: Verified via [qlib_manifest.json](data/qlib_manifest.json) (`dataset_snapshot_id=d7c6470aa4d3eb9a77ad8435`), combining `calendars/day.txt` (`941cdb775ed173b1`), constituent tables (`csi300`: `6eb3e764815e5957`), and universe/benchmark `*.bin` feature digests (`csi300`: `d273cffb738444d917d5f4d3`). Calendar hash alone is never treated as a full dataset snapshot.

## Team

| Member | Role |
|---|---|
| P1 | Architect / integration / outer RSI loop |
| P2 | Data, evaluator, backtest |
| P3 | Inner Agent Team, LLM client, budget |
| P4 | Diagnosis tools, ReAct, macro data |
| P5 | Audit, experiments, figures, report |

## References

Core references: R&D-Agent-Quant (NeurIPS 2025), TradingAgents (2024), Gödel Agent (ACL 2025), Darwin Gödel Machine (2025), Huxley-Gödel Machine (2025), AlphaEvolve (2025), AlphaAgent (KDD 2025), ACE (2025), GEPA (2025), Bailey & López de Prado (2014, 2017). Full list in `docs/design/00_ideas.md`.
