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

# 4) real runs (lock the kernel first)
python scripts/build_manifest.py
python scripts/calibrate_llm_price.py --n 20             # day 1: calibrate price
python scripts/01_baseline_alpha158.py --eval-segment meta_valid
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

Each segment after the first starts 5 trading days late (embargo). Access is enforced by `alphagodel/core/data.py`.

## Data disclosure

Verified by [00_check_data.py](scripts/00_check_data.py) on `data/qlib_data/cn_data`:

- **Source & snapshot**: `chenditc/investment_data` Qlib daily binary format (copied from course `Qlib/qlib_data/cn_data`, binary snapshot generated `2026-10-04`), covering `2000-01-04` – `2026-09-30` (`6,482` trading days).
- **Price & volume adjustment**: `$open`, `$high`, `$low`, `$close`, and `$vwap` are **already backward-adjusted** (`$close = raw_close * $factor`, normalized to `1.0` on each stock's first trading day in the dataset; `$adjclose / $close` is a stock-specific constant, `std ~ 1e-6`). Ex-rights dates (e.g., `SH600519` on `2014-06-25`, `SH600000` on `2017-05-25`) are smooth with no price cliff, and `$vwap` shares the exact same adjusted scale as `$close`. `$volume` is inverse-factor adjusted (`raw_lots / $factor`) and `$amount` is in thousand RMB (`$amount = 0.1 * $vwap * $volume`). Because cross-sectional raw `$close` reflects cumulative return since 2000/IPO rather than nominal share price, factors and labels (`Ref($close, -2) / Ref($close, -1) - 1`) use relative ratios. Note that `$change` (unused in `data.fields`, used by Qlib `Exchange` for `limit_threshold`) reflects raw unadjusted close change.
- **Constituents**: Point-in-time historical constituent spans (`csi300` = `300` stocks on single trading days across 2012–2026; `csi500` = `500` stocks, `501` on 2024 transition days). Semi-annual rebalances are continuously updated through `2024-06-28`, `2024-12-31`, `2025-06-30`, `2025-12-31`, and `2026-06-30` (`max_end = 2026-09-30`).
- **Missing rates & post-2024 continuity**: Identical NaN masks across all 7 fields reflect trading suspensions: `1.58%–3.47%` (2012–2014), `3.57%–6.77%` (2015–2018 suspension wave, peak `6.77%` in 2015), and `0.01%–0.26%` after 2019 (`2024: 0.12%`, `2025: 0.17%`, `2026: 0.11%`). All 33 months in `2024-01` – `2026-09` (`666` trading days) are populated with zero contiguous gaps (max monthly NaN `0.93%`).
- **Benchmarks**: `SH000300` and `SH000905` have `100%` coverage across `2012-01-01` – `2026-09-30` (`3,581/3,581` trading days; `666/666` trading days in `2024-01` – `2026-09`, `0` NaNs).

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
