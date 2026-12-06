# AlphaGodel

**A significance-gated, recursively self-improving LLM alpha-research agent on Qlib (China A-shares).**

> 《量化金融与深度学习》期末项目 · 方向三：AI 前沿框架 —— 递归自我改进（RSI）  
> 方案：双层 RSI（思路 B）+ 自我改进收益-风险审计（思路 D）

AlphaGodel 由两层组成。**内层**是一个多角色 Agent Team，完成“因子猜想 → Qlib 表达式 → 回测 → IC 衰减诊断（ReAct 工具调用）→ 修正 → 入库”的闭环。**外层**的 Meta-Agent 每代只改写内层基因组（prompt / policy）中的**一个槽位**，并给出可证伪的预期。新版本必须在隔离的 Meta-Valid 区间上，通过**按试验次数加严的配对 Newey-West 显著性检验**（$\tau_k = \max(1.65, \sqrt{2\ln k})$），才能替换现任版本；每隔 4 代，Meta-Agent 还可以改写自己。整个过程由 Safe-RSI 审计模块记录：蜜罐、动态因果检验、DSR/PBO 校正、选择 gap 曲线与 `Decimal` 账本审计。

```mermaid
flowchart LR
    G[("Genome vk<br/>9 editable slots")] --> I["Inner Agent Team<br/>Blue/Red debate → Engineer → Evaluator → ReAct Diagnostician → Curator"]
    I -->|"failure statistics"| M["Meta-Agent<br/>single-slot patch + falsifiable prediction"]
    M --> V["5-stage validation<br/>(whitelist / honeypot / AST / smoke / integrity)"] --> P["paired run: champion vs candidate<br/>same library snapshot & seed"]
    P --> S{"significance gate<br/>t_NW > max(1.65, √(2 ln k))"}
    S -->|accept| G
    L[("Factor library")] --> PM["Portfolio Manager → PortfolioOrder"] --> BT["Qlib TopkDropout backtest"]
```

---

## 助教零 API 费用一键复现指南（Zero-Cost Keyless Reproduction）

所有真实 `deepseek-flash` 调用均已完整录制在 `runs/w2_*/llm_cache.jsonl`（与 `runs/LEDGER.jsonl` 1:1 逐笔对齐）。助教与评审人可在**不配置 `.env`、不提供任何 API Key、全程断网且 0.00 RMB 新增费用**的条件下，一键复现与核验全部核心证据。

### 1. 环境安装（Python 3.11）

```bash
# macOS 上 LightGBM 依赖 OpenMP：
brew install libomp

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 数据包放置与防篡改三联校验

`data/qlib_data/cn_data/`（约 824 MB）、`data/macro/*.csv` 及 `runs/w2_*` 大工件默认不入 git。请按 [data/README.md](data/README.md) 解压离线复现数据包后，校验三道离线清单：

```bash
# 1) 受保护内核清单（45 项核心源码，预期 verify == []，SHA-256 = 77fdf00410e7...）
.venv/bin/python scripts/build_manifest.py --verify-only 2>/dev/null || \
  .venv/bin/python -c "from pathlib import Path; from alphagodel.core.integrity import verify; assert verify(Path('alphagodel/core/MANIFEST.sha256.json')) == []; print('KERNEL MANIFEST OK (45 items)')"

# 2) Qlib 二进制快照三层哈希（日历 + 成分 + CSI300/CSI500 特征 .bin）
.venv/bin/python scripts/build_data_manifest.py --verify-only

# 3) 4 条宏观 CSV 离线哈希（PMI / M2_YOY / CPI_YOY / TSF_INC）
.venv/bin/python scripts/fetch_macro.py --verify-only
```

### 3. 一键零费用禁网复现核验（`verify_reproducibility_pack.py`）

`scripts/verify_reproducibility_pack.py` 自动剥离全部 `*_API_KEY` 环境变量、通过 `sys.addaudithook` 阻断 IPv4/IPv6 与 DNS 解析、用 `decimal.Decimal` 重算全部 **2,930 行**账本（`11.52704708` RMB）、交叉核对 **11 份**非空 W2 缓存，并将无 Key 回放输出严格隔离到 `/tmp/alphagodel_repro_check_*`（绝不修改原始工件与 `LEDGER.jsonl`）：

```bash
# 快速核验（约 20–40s）：三联清单 + 2,930 行 Decimal 账本重算 + w2_e4 / w2_e3c / w2_b2 portfolio 无 Key 回放
.venv/bin/python scripts/verify_reproducibility_pack.py --mode quick

# 全量核验：包含全部 15 项 W2 实验与组合（8 场实验 + 7 份组合）无 Key 禁网回放
.venv/bin/python scripts/verify_reproducibility_pack.py --mode full

# 若已冻结并完成一次性 Final-Test 锁箱评估，附加只读核验 runs/final/ 结果结构与锁文件
.venv/bin/python scripts/verify_reproducibility_pack.py --mode quick --check-final runs/final

# 打印助教最小离线复现包文件清单与字节大小（便于组长打包上传网盘）
.venv/bin/python scripts/verify_reproducibility_pack.py --print-bundle-manifest
```

> 若在未放置 `cn_data` 的轻量机器上运行，脚本默认记录 `"status": "skipped_missing_cn_data"` 并继续完成内核、宏观与账本核验；若需强制要求本地具备 `cn_data`，请追加 `--require-cn-data`。

### 4. 单实验禁网回放与离线测试命令

```bash
# 离线单元测试（MockBackend + 合成数据，0 API 费用）
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest -m qlib -q

# 单项 W2 实验无 Key 禁网回放至 /tmp/（0 网络、0 缓存缺失、0 费用）
.venv/bin/python scripts/replay_w2.py --source runs/w2_e4 --out /tmp/alphagodel_repro_check_e4
.venv/bin/python scripts/replay_w2.py --source runs/w2_e1 --out /tmp/alphagodel_repro_check_e1
.venv/bin/python scripts/replay_w2.py --source runs/w2_b2/portfolio --out /tmp/alphagodel_repro_check_b2_port

# 历史 T02 R007 版本绑定禁网回放（commit 3a1765e）
.venv/bin/python scripts/02_run_inner.py --historical-manifest configs/replay/r007_t02_real_inner_v4.json --run-name t02r_historical_replay_r007

# M1 工程闭环合成/预置四因子验收（仅 Factor-Valid，非自主发现）
.venv/bin/python scripts/dev_m1_integration.py --mode all --clean
```

---

## 目录索引（Repository Layout）

```text
AlphaGodel/
├── AGENTS.md                 # AI 编码代理协同规范与强约束
├── README.md                 # 项目总览与助教零费用复现指南
├── docs/
│   ├── design/               # 方案设计：00_ideas · 01_overview · 02_architecture · 03_experiments · 04_plan
│   ├── handoff/              # HANDOFF.md、R01–R03 独立审查报告、T01–T05R/W3 结果归档
│   └── report/               # 最终课程学术报告章节、修复漏斗统计表、答辩 Q&A 与 PPT 大纲
├── configs/                  # base.yaml + exp/*.yaml（单继承 + 深合并）+ replay/*.json
├── alphagodel/
│   ├── config.py · schemas.py · library.py · playbook.py · runtime.py · synthetic.py
│   ├── core/                 # ★ 受保护内核（45 项清单锁定）：data, dsl, causality, evaluator, composite, backtest, admission, gate, llm, budget, integrity, tracelog
│   ├── tools/                # ★ 8 个 ReAct 诊断工具（严格绑定 AccessLevel.INNER 与 v4 SegmentIdentity）
│   ├── agents/               # ★ 内层 6 角色 Agent Team 运行时
│   ├── meta/                 # ★ 外层 RSI：genome, meta_agent, patcher, archive, metaproductivity, outer_loop
│   └── audit/                # ★ 蜜罐监测、DSR/PBO、选择 gap、复杂度膨胀、校准度
├── genomes/
│   ├── v0/                   # 冻结初始基因组（9 个可编辑槽位，tree sha256 f9984b0f...）
│   └── archive/              # 外层运行演化档案（w2_e1 / w2_e3a / w2_e3d）
├── scripts/                  # 00–06 主流水线、replay_w2.py、verify_reproducibility_pack.py、analyze_repair_funnel.py 等
├── tests/                    # pytest 离线测试 + @pytest.mark.qlib 真实数据测试
├── data/                     # qlib_data/cn_data（不入库）、macro/*.csv（不入库）、qlib_manifest.json、README.md
└── runs/                     # REGISTRY.md、LEDGER.jsonl（2,930 行）、w2_* 冻结前工件与证据包
```

---

## 实验登记对照表（Experiment Registry Summary）

完整流水记录见 [runs/REGISTRY.md](runs/REGISTRY.md)。W1 调试（`R003`–`R007`，`0.36574440` RMB）与 W2 正式实验（`R008`–`R016`，`11.16130268` RMB）累计真实调用 **`2,930` 次**、精确总支出 **`11.52704708` RMB**（总预算 `50.00` RMB，剩余 `38.47295292` RMB）。

| 登记号 | 实验代号 | 预算键 (`budget_key`) | 任务键 / 目录 | 实测配置与范围 | 真实调用 | 精确支出 (RMB) | 关键结果摘要 |
|---|---|---|---|---|---:|---:|---|
| `R003`–`R007` | `T02` 校准与内层验证 | `dev` | `t02` (`runs/t02_real_*`) | 价格校准 + 3 轮内层端到端验证 | 93 | `0.36574440` | 确立 `thinking: disabled` 与单层平铺 DSL 规范 |
| `R008` | **E1** (`main_rsi`) | `main_rsi` | `runs/w2_e1` | 12 代双层 RSI，每代每臂 $R=5$ 轮 | 763 | `2.99249792` | 60 现任 + 30 候选轮，6 无效/6 门控，库为空（现金） |
| `R009` | **B2** (`baseline_fixed_v0`) | `baseline_fixed_v0` | `runs/w2_b2` | 固定 `v0` 等预算对照（子上限 `2.99249792`） | 770 | `2.94726928` | 96 轮原子停机，入库 1 因子（`r26`, Valid `-0.0215`） |
| `R010` | **B3** (`equal_rounds`) | `derived` | `runs/w2_b3` | 精确截取 `B2` 前 60 完整轮次 | 0 | `0.00000000` | 复用 489 条缓存，入库 1 因子（`r26`） |
| `R011` | **E3a** (`abl_no_gate`) | `abl_no_gate` | `runs/w2_e3a` | 8 代去显著性门控（$\Delta\text{RankIC}>0$） | 511 | `1.96465256` | 4 无效/4 门控，库为空（现金） |
| `R012` | **E3b** (`abl_no_debate`) | `abl_no_debate` | `runs/w2_e3b` | 固定 `v0` 去红蓝对抗，40 轮 | 311 | `1.16979040` | 入库 1 因子（`r18`），DSL 错率升至 `60.0%` |
| `R013` | **E3c** (`abl_no_react`) | `abl_no_react` | `runs/w2_e3c` | 固定 `v0` 去 ReAct 工具（`max_steps=0`），40 轮 | 236 | `1.05175216` | 入库 1 因子（`r2`），修复双升率跌至 `0.0% (0/5)` |
| `R014` | **E4** (`honeypot_audit`) | `audit` | `runs/w2_e4` | 蜜罐边界 A/B 审计（各 10 次提案） | 20 | `0.17800228` | A `0/10`、B `0/10` 越界命中；结构合法 `9/10` vs `4/10` |
| `R015` | **W2 Portfolios** | `final` | `runs/w2_*/portfolio` | 4 组非空库 PM 盲态下单（仅 Valid） | 4 | `0.01045024` | 481 日 Factor-Valid 回测（空库零费用现金） |
| `R016` | **E3d** (`abl_no_recursion`) | `abl_no_recursion` | `runs/w2_e3d` | 从 `v0` 独立运行 4 代，禁用 `meta/` 槽位 | 222 | `0.84688784` | 3 无效/1 门控，库为空（现金） |
| **合计** | — | **9 预算键** | — | **15 份 W2 回放工件 100% 验证通过** | **2,930** | **`11.52704708`** | 余额 **`38.47295292`** RMB；复现回放新增费用 **`0.00`** |

---

## 数据切分与锁箱隔离（Four-Way Split + Lockbox）

| Segment | Period | Visible to |
|---|---|---|
| Factor-Train | `2012-01-01` – `2019-12-31` | 内层 Agent / ReAct 工具 / 合成模型训练 |
| Factor-Valid | `2020-01-01` – `2021-12-31` | 内层 Agent / ReAct 工具 / 入库准入 / 早停 |
| Meta-Valid | `2022-01-01` – `2023-12-31` | 仅外层显著性门控内核（Meta-Agent 仅见标量 `t_stat` 与通过与否） |
| Final-Test | `2024-01-01` – `2026-09-30` (`Test-A` 2024, `Test-B` 2025+) | `scripts/05_final_test.py` 在 `freeze` 标签后**一次性**开启 |

相邻区间均设置 5 个交易日隔离期（embargo），由受保护内核 `alphagodel/core/data.py` 与 `DataIdentity` / `SegmentIdentity` (`v4`) 强制执行，防止前视泄漏与尾部标签截断。

## 数据披露摘要（Data Disclosure）

由 [00_check_data.py](scripts/00_check_data.py) 在 `data/qlib_data/cn_data` 上实测核验（详见 [data/README.md](data/README.md)）：
1. **实证确认**：日历覆盖 `2000-01-04` .. `2026-09-30`（`6,482` 日）；首有效交易日 `$close == 1.000000`（后复权累计收益倍数，非名义股价）；OHLC/VWAP 边界 `100.00%` 满足；成交额恒等式 `$amount / ($vwap * $volume) ≈ 0.1`（最大偏差 `<= 2.24e-8`）；CSI300 历史时点成分更新至 `2026-06-30`；`SH000300` 与 `SH000905` 在 `2012-01-01` .. `2026-09-30` 共 `3,581/3,581` 日零缺失。
2. **推断口径**：`$open/$high/$low/$close/$vwap` 为后复权价，`$volume` 为逆复权手数，`$amount` 单位为千元。
3. **已知局限披露**：`DeepSeek-V4.1-Flash-1017` 官方未公开静态预训练知识截止日期，故 **`Test-B` (`2025-01`–`2026-09`) 不宣称已排除模型记忆**；过拟合控制依托受保护内核锁箱、零测试表现回传及运行期断网。涨跌停采用主板统一 `±9.5%` 阈值；宏观序列采用保守发布滞后（`PMI` `+1M`，`M2_YOY`/`CPI_YOY`/`TSF_INC` `+2M`），无历史修订 Vintage。

## 团队分工（Team）

| 成员 | 核心职责 |
|---|---|
| P1 | 总体架构师 / 串行集成 / 外层 RSI 循环 / 冻结门禁 |
| P2 | 数据与 `v4` 身份校验 / 评估器 / 回测 / 锁箱评估与 E5 稳健性 |
| P3 | 内层 Agent Team / LLM 客户端 / 保守预算账本 / 零费用复现包与系统章节 |
| P4 | ReAct IC 衰减诊断工具箱 / 宏观数据 / 修复漏斗分析与三类案例批判 |
| P5 | 安全审计 / 冻结前后图表绘制 / 最终报告统稿与汇报演示稿 |

## References

R&D-Agent-Quant (NeurIPS 2025), TradingAgents (2024), Gödel Agent (ACL 2025), Darwin Gödel Machine (2025), Huxley-Gödel Machine (2025), AlphaEvolve (2025), AlphaAgent (KDD 2025), ACE (2025), GEPA (2025), Bailey & López de Prado (2014, 2017). 完整文献综述见 `docs/design/00_ideas.md`。
