# T02R + T03R + T04 · 预算保护、统一数据身份、版本化历史回放与 M1 串行集成验收报告

- **任务合并范围**:
  - [T02R_budget_and_replay.md](../tasks/T02R_budget_and_replay.md)（R02-02、R02-03）
  - [T03R_cache_identity.md](../tasks/T03R_cache_identity.md)（R02-04、R02-05）
  - [T04_integration_and_m1.md](../tasks/T04_integration_and_m1.md)（R02-01、R02-06、R02-07 及 M1 零费用闭环验收）
- **负责人**: 修复与集成负责人（串行统一完成 P3 / P2 / P4 / P1 共享集成与验证）
- **完成日期**: 2026-11-17
- **本轮真实 LLM API 调用次数 / 费用**: **0 次 / 0.000000 元**（全程无 Key、零付费请求）
- **历史账本完整性**: `runs/LEDGER.jsonl` 保持 93 笔不变，SHA-256 前后恒为 `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`

---

## 1. R02 审查问题逐项关闭清单与独立证据

| R02 编号 | 问题描述 | 状态 | 核心修复与可复现验证证据 |
|---|---|:---:|---|
| **R02-01** (Blocker) | 内核清单 15 项失配；外层先跑现任内层再验候选清单可能先花钱再记 invalid | **已关闭** | 1) 在 `alphagodel/runtime.py::preflight_integrity`、`OuterLoop.run/generation` 开头及 `02_run_inner.py` / `03_run_rsi.py` / `calibrate_llm_price.py` 启动最前端增加零费用完整性 preflight；<br>2) 保留每代补丁第 5 阶段校验与门控前 `assert_intact`；<br>3) 重建 `alphagodel/core/MANIFEST.sha256.json`（45 项），独立 `verify(...) == []`；<br>4) `tests/test_runtime_preflight.py` 故意篡改临时清单，证明 `inner_calls == 0` 且 `backend_calls == 0` 即刻拦截。 |
| **R02-02** (Major) | 当前 HEAD 因 T03 升级在 `r0/diag/s0` CacheMiss；缺少可恢复版本绑定与请求配置缓存契约 | **已关闭** | 1) `core/llm.py` 将缓存键升级至 `v2`（纳入 `model, messages, temperature, max_tokens, json_mode, thinking, call_tag`），旧 `v1` 缓存隔离在显式 `legacy_cache_protocol=True` 下；<br>2) 新建 `configs/replay/r007_t02_real_inner_v4.json` 版本清单（绑定提交 `3a1765eb57a987cd3f023aacbec7c48aca0e1d61`、`genomes/v0` 树哈希、缓存哈希、Qlib 快照与空初态），`02_run_inner.py --historical-manifest` 在独立临时树剥离 Key、封锁 INET socket 回放成功，`rounds / stats / PM` 100% 一致；<br>3) 当前 HEAD 直接回放旧缓存仍明确 `CacheMiss` 失败退出，绝不联网补调用。 |
| **R02-03** (Major) | `len(content)//3` 非最坏成本上界；`budget_key` 与 `experiment` 混同；多实例无原子预留且 SDK 隐藏重试 | **已关闭** | 1) `core/llm.py::estimate_prompt_tokens_upper_bound` 采用字节级 BPE 严格上界 `UTF-8 字节数 + 每消息封装(16) + 请求/JSON 头开销(64)` + `max_tokens` 输出全价（含 `#fix` 预留）；<br>2) 禁用 OpenAI SDK 隐藏重试（`max_retries=0`），统一由 `LLMClient` 按次执行跨实例/跨进程 `fcntl.flock` 原子预留（`reserve`）→ 结算（`settle`），未知计费异常（超时/5xx）永久保留保守预留（`retain_uncertain`）；<br>3) `core/budget.py` 分离 `budget_key`、`experiment`、`task_key` 三维持久化与累计；93 笔历史流水只读映射至 `dev`（`0.3657444` 元），不可归属旧记录抛出 `BudgetAttributionError`（fail closed）；<br>4) `tests/test_t02r_regressions.py` 全部反例在 `backend.calls == 0` 时拦截。 |
| **R02-04** (Major) | `ToolContext` 共享缓存遗漏 provider/实际区间/隔离边界，假 A=1 / B=9 串值且 `B.load == 0` | **已关闭** | 1) `core/data.py` 提供不可变 `DataIdentity`、`SegmentIdentity`、`PreprocessIdentity`（`v4`）；<br>2) `tools/context.py` 仅对受保护内核验证的 `DataAccess` 实例启用 `_SHARED_MEMO` 并完整绑定 `SegmentIdentity` + `PreprocessIdentity`；异源/异区间/异隔离期及非 `DataAccess` 假对象均完全隔离；<br>3) `tests/test_t03r_cache_identity.py` 验证假对象与真实 Qlib 双源对照：A 返回 `1.0`（load=1），B 返回 `9.0` / `9.02`（load≥1，绝不串用 A）。 |
| **R02-05** (Major) | 日历 hash 冒充数据快照；改价格或成分文件无法失效；`Evaluator` 标签缓存与全局 Qlib provider 未闭环 | **已关闭** | 1) `compute_dataset_snapshot` 同时计算 `calendars/*.txt`、`instruments/*.txt` 与股票池+基准全部 `features/*/*.bin` 内容 SHA-256，并与 `data/qlib_manifest.json` 核验（缺失或篡改读前抛出 `DataIdentityError`，永不回退 `"default"`）；<br>2) `Evaluator` 的因子（128 FIFO）与标签（32 FIFO）缓存同步绑定 `SegmentIdentity`，1000 键淘汰正常；<br>3) `init_qlib` 跟踪 `(provider_uri, content_digest, kernels)`，切换时自动 `H.clear() + qlib.init`，锁定模式下读前抛出 `ProviderConflictError`。 |
| **R02-06** (Major) | 架构仍写 `.15`、缺 T03/预算/回放契约；知识截止叙述与事实冲突 | **已关闭** | 同步更新 `01_overview.md`、`02_architecture.md`、`03_experiments.md`、`README.md`、`data/README.md`、`HANDOFF.md`：准入 `.02/.10`（日频未年化 RankICIR）、`TSF_INC`（亿元流量，`+2M` 滞后）、`v4` 数据身份、三维账本与版本回放，并明确删除“Test-B 已确认在知识截止后”断言，改为公开局限披露。 |
| **R02-07** (Minor) | 用 0 库/早退三轮样本线性外推 35 分钟；B2 误当固定 60 轮；工具脚本覆盖固定目录 | **已关闭** | 1) `dev_tools_sanity.py` 增加 `--out-dir` / `--repair-out-dir` 隔离输出；<br>2) 基于分项实测修订 E1 满负载耗时至 **1.0–1.6 小时（常规）/ 1.8–2.6 小时（p95 慢网）**；<br>3) 明确 **B2 按与 E1 同口径等额账本支出停止**，**B3 为截取 B2 前 60 轮**。 |

---

## 2. 自动化测试、清单核验与反例验证结果

### 2.1 全套测试与离线清单核验命令及实际输出

| 验证项 | 执行命令 | 实际结果 |
|---|---|---|
| 全套单元测试 + Qlib 集成测试 | `.venv/bin/python -m pytest -q` | **`160 passed, 1 warning in 76.46s`**（0 失败、0 跳过、0 付费调用、0 受限区间表现泄露） |
| Qlib 真实数据专项测试集 | `.venv/bin/python -m pytest -m qlib -q` | **`27 passed, 133 deselected, 1 warning in 72.55s`** |
| 受保护内核 SHA-256 清单校验 | `.venv/bin/python -c "from pathlib import Path; from alphagodel.core.integrity import verify; print(verify(Path('alphagodel/core/MANIFEST.sha256.json')))"` | **`[]`**（45 个受保护文件 100% 匹配） |
| Qlib 数据集二进制/成分清单核验 | `.venv/bin/python scripts/build_data_manifest.py --verify-only` | `csi300 content_digest=d273cffb738444d917d5f4d3`、`csi500 content_digest=ca21987a17ad4119ab343701`（全部 `[OK]`） |
| 宏观离线 CSV 清单核验 | `.venv/bin/python scripts/fetch_macro.py --verify-only` | `PMI / M2_YOY / CPI_YOY / TSF_INC` **4/4 OFFLINE OK** |
| 历史账本只读哈希校验 | `shasum -a 256 runs/LEDGER.jsonl` | `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`（93 行未变） |

### 2.2 预算、缓存与启动前 Preflight 反例验证明细

1. **预算低估反例（`test_r02_03_underestimation_counterexample_rejected_before_backend`）**:
   - 构造 600 个中文字符 Prompt（1,800 UTF-8 字节）：旧 `len//3` 仅估 200 tokens（估计成本 `0.0012` 元 `< cap 0.0020` 元），而合法分词 `1,100 prompt + 100 completion` 实耗 `0.0030` 元。
   - 修复后保守上界估计 `>= 0.0030` 元，在 `cap = 0.0020` 元时直接抛出 `BudgetExceeded`，**`backend.calls == 0`、`ledger.spent == 0.0`**。
2. **同 `budget_key` 跨实验名分账反例（`test_r02_03_same_budget_key_across_different_experiments_enforced`）**:
   - `run_A` 与 `run_B` 实验名不同但共用 `budget_key="dev"`（`cap = 0.01` 元），`run_A` 实花 `0.009` 元后，`run_B` 发起 `0.009` 元请求被前置拦截，**`back_b.calls == 0`**；同时 `summary_by_keys()` 准确区分 `by_budget_key["dev"] = 0.009` 与 `by_experiment = {"run_A": 0.009}`。
3. **多存活账本实例与 6 线程并发抢占反例（`test_r02_03_live_instances_atomic_reservation_and_concurrency`）**:
   - `led1.reserve(0.008)` 尚未结算时，已存活的 `led2` 立即感知在途预留 `0.008` 元并拒绝后续调用（`back2.calls == 0`）；6 线程独立客户端并发冲击 `cap = 0.0095` 元（单次约 `0.0042` 元），严格放行 **2 次**、拦截 **4 次**，总支出 `<= 0.0095` 元。
4. **未知计费失败保留预留反例（`test_r02_03_unified_retry_unbilled_vs_uncertain_billing`）**:
   - HTTP 429（`UnbilledLLMError`）安全释放预留并按预算重试；发包后 `TimeoutError` 将最坏预留永久记入 `uncertain_retained`，当剩余额度不足下一次重试时立即熔断（`b_unc.calls == 1`）。
5. **共享缓存跨源/跨区间反例与日历不变篡改测试（`tests/test_t03r_cache_identity.py`）**:
   - 假数据源与真实 Qlib 双目录对照（同 `cache_dir`、同日历哈希、同预处理）：A 返回 `1.0`（`load=1`），B 准确返回自身数据 `9.0` / `9.02`（`B.load >= 1`），零串值。
   - 保持 `calendars/day.txt` SHA-256 完全不变，原位覆盖 `close.day.bin`（保持相同字节数并恢复原 `mtime`）或修改 `instruments/csi300.txt`：无外部 manifest 时自动生成新 `content_digest` 使旧缓存失效并读出新价格/新成分；带 `qlib_manifest.json` 时在读前直接抛出 `DataIdentityError` 拒绝。
6. **标签尾部与读取边界探针（`test_t03r_real_cn_data_factor_and_embargo_horizon_read_probes` & `dev_tools_sanity.py`）**:
   - 普通因子底层最大读取日期 `<= 2021-12-31`；Train `h=1/5/10/20` 最大读取 `<= 2020-01-08`（末两日 `299/300` 股有效），Valid `h=1/5/10/20` 最大读取 `<= 2022-01-10`（末两日 `300/300` 股有效，严格早于 `meta_valid` 起点 `2022-01-11`）。

---

## 3. 历史版本绑定无 Key 禁网回放结果（T02 `R007` / `3a1765e`）

- **可复制历史回放命令**:
  ```bash
  .venv/bin/python scripts/02_run_inner.py \
    --historical-manifest configs/replay/r007_t02_real_inner_v4.json \
    --run-name t02r_historical_replay_r007
  ```
- **版本绑定清单**: [r007_t02_real_inner_v4.json](../../../configs/replay/r007_t02_real_inner_v4.json)
- **独立输出目录**: `runs/t02r_historical_replay_r007/`（未覆盖 `runs/t02_real_inner_v4` 或 `runs/t02_real_replay_v4`）
- **核验结果**（见 `runs/t02r_historical_replay_r007/replay_verification.json`）:
  - 绑定录制提交 `3a1765eb57a987cd3f023aacbec7c48aca0e1d61`、`genomes/v0` 树哈希 `765dfabe...`、缓存哈希 `fd8b033b...`（21 条）、Qlib CSI300 内容指纹 `d273cffb738444d917d5f4d3` 及空初态（`library=0, playbook=0`）；
  - 子进程剥离所有 API Key 环境变量并封锁 `AF_INET`/`AF_INET6` 网络套接字；
  - `rounds_match_recorded = True`，`stats_match_recorded = True`，`portfolio_order_match_recorded = True`，`paid_llm_calls = 0`，`spent_rmb = 0.0`，`ledger_unchanged = True`；
  - **边界声明**: 该回放严格复现 T02 在提交 `3a1765e`（T03 合入前）录制的真实运行，**不代表当前 HEAD（T03 新诊断工具口径）下的新实验结果**。在当前 HEAD 直接用旧缓存回放会按预期触发 `CacheMiss` 失败退出。

---

## 4. 零费用 M1 集成验收：非空组合 Valid 回测与正式非空门控冒烟

### 4.1 人工预置经典库 → Mock PM 非空订单 → Factor-Valid 回测与 B1 对比

> **诚实性标注**: 本节使用的 4 个经典因子（`rev_5d`、`low_vol_20d`、`abn_vol_5_60`、`close_vs_vwap`）为 T01/T01R 事先固定在 `dev_eval_sanity.py` 中的文献常见量价因子，仅基于 `Factor-Train` / `Factor-Valid` 评估且零调参，明确标注为 **`human_preset_mock_workflow_library`（人工预置/mock 流程库）**，**绝不冒充为真实 LLM 自主搜索入库成果**。

- **可复制执行命令**:
  ```bash
  .venv/bin/python scripts/dev_m1_integration.py \
    --mode portfolio \
    --portfolio-dir runs/t04_m1_portfolio_valid \
    --clean
  ```
- **生成工件**:
  - 预置库：`runs/t04_m1_portfolio_valid/preset_library.json`
  - 结构化交易指令：`runs/t04_m1_portfolio_valid/portfolio_order.json`（`factors=["rev_5d", "low_vol_20d", "abn_vol_5_60", "close_vs_vwap"]`, `combiner="linear_icir"`, `topk=50`, `n_drop=5`, `max_weight=0.05`）
  - 逐日净值曲线 CSV：`nav_factor_valid_linear_icir.csv`、`nav_factor_valid_lgbm.csv`（含 `return, cost, bench, turnover, strategy_nav, bench_nav, excess_nav`）
  - 完整汇总：`runs/t04_m1_portfolio_valid/m1_portfolio_summary.json`
- **Factor-Valid（`2020-01-09 .. 2021-12-31`，481 个交易日，同切分 / 同标签 / 同成本）实盘回测对比表**:

| 策略 / 方案 | 期末策略净值 | 期末基准净值 (`SH000300`) | 期末超额净值 | 策略年化收益 | 超额年化收益 | 信息比率 (IR) | 夏普比率 | 策略最大回撤 | 超额最大回撤 | 年化换手（倍） | 相对基准日胜率 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Preset 4-Factor + Mock PM (`linear_icir`, Top50/Drop5)** | `1.130443` | `1.201358` | `0.934399` | `+8.29%` (`+0.082857`) | `-2.85%` (`-0.028526`) | `-0.2837` | `0.3942` | `-19.56%` (`-0.195599`) | `-21.24%` (`-0.212426`) | `50.61` | `49.69%` |
| **Preset 4-Factor (`lgbm` 预登记超参, Top50/Drop5)** | `1.238562` | `1.201358` | `1.035791` | `+13.40%` (`+0.133953`) | `+2.26%` (`+0.022570`) | `+0.2218` | `0.5668` | `-21.08%` (`-0.210795`) | `-13.15%` (`-0.131467`) | `51.52` | `50.31%` |
| **B1 基线 (`Alpha158 + LightGBM`, Top50/Drop5)** | `1.622065` | `1.201358` | `1.360221` | `+26.90%` (`+0.268988`) | `+15.76%` (`+0.157604`) | `+1.5238` | `1.1094` | `-18.43%` (`-0.184310`) | `-4.65%` (`-0.046525`) | `50.63` | `53.22%` |

- **经济学与工程解读（不做任何迎合结果的事后调参）**:
  - 仅含 4 个未经筛选阈值的教科书单因子在 `linear_icir` 静态线性加权下（其中 `close_vs_vwap` 单日换手极快、Valid IC 衰减显著）跑输 `SH000300` 2.85%/年，而经 `LightGBM` 非线性组合与早停后取得 `+2.26%` 超额年化（期末净值 `1.2386 > 1.2014`），仍显著低于包含 158 个多尺度特征的强基线 B1（`+15.76%`）。这完全符合量化常识，也客观印证了入库质量过滤（`.02/.10`）与内层多轮特征挖掘的必要性。
  - **订单约束核验**: `factors=[]` 精确生成零交易纯现金净值（`strategy_nav=1.0`, `turnover=0.0`）；不兼容单股上限指令（`topk=20, max_weight=0.02`，等权目标 `0.05 > 0.02`）被 `OrderConstraintError` 显式拦截拒绝。

### 4.2 正式非空门控冒烟验收（真实数据 + Mock LLM，2 代，`R=1`，Manifest 开启）

- **可复制执行命令**:
  ```bash
  .venv/bin/python scripts/dev_m1_integration.py \
    --mode gate-smoke \
    --portfolio-dir runs/t04_m1_portfolio_valid \
    --gate-run-name t04_m1_gate_smoke \
    --clean
  ```
  （底层等价调用：`.venv/bin/python scripts/03_run_rsi.py --config configs/exp/t04_smoke.yaml --mock --generations 2 --seed-library runs/t04_m1_portfolio_valid/preset_library.json --run-name t04_m1_gate_smoke`）
- **门控标量输出与运行遥测**（见 `runs/t04_m1_gate_smoke/m1_gate_smoke_summary.json`，**仅含设计允许的标量，零 Meta 日序列或分年指标**）:
  - `manifest_enforced = True`（使用真实 `alphagodel/core/MANIFEST.sha256.json`）；
  - 完成 2 代演化（`g001` 修改 `policies/admission.py`，`g002` 修改 `prompts/researcher.md`），候选与现任均未新增通过 `.02/.10` 门槛的 mock 因子，两侧 `MetaScorer.score` 均在 **4 个预置非空因子**上真实运行（`scorer_calls = 4`, `scorer_nonempty_calls = 4`, `scorer_expr_counts = [4, 4, 4, 4]`）；
  - `paired_gate` 执行 2 次：两侧集合相同故配对差 `delta_rank_ic_meta = 0.0`, `t_stat = 0.0 <= tau_k = 1.65`，两代均按门控规则正常拒绝（`accepted = False`, `champion = "v0"`），`archive.jsonl`、`checkpoint.json`、`lineage.mmd` 完整落盘；
  - 分项计数与耗时：总墙钟 **`19.70s`**，其中 `Evaluator` 6 次共 `2.61s`（`v4` 磁盘热命中）、`ReAct` 工具调用记录 **4 次**、非空 `MetaScorer + gate` 4 次共 `2.75s`、候选 `smoke_run` 2 次共 `1.15s`、`MockBackend` 调用 26 次、**真实付费调用 0 次（0.00 元）**、峰值内存 **`688.50 MB`**。

---

## 5. 分项实测汇总与 E1 / B2 / B3 实验时间及预算重算

### 5.1 实测分项基准（Apple Silicon, Python 3.11, `kernels=1`）

| 环节 | 实测耗时 / 资源 | 数据依据 |
|---|---|---|
| 单新因子真实冷评估（Train+Valid IC + 动态因果 + 5 库相关） | **`4.06 – 4.43s`**（首因子含 Qlib 初始化 `14.45s`；磁盘热命中 `0.59–0.73s`，内存热命中 `0.35–0.45s`） | `dev_eval_sanity.py --cold-bench` |
| ReAct 诊断 8 工具全扫 | 首次冷扫 **`15.10s`**；磁盘热扫 `2.20s`；同上下文 / `_SHARED_MEMO` 热命中 **`0.57s`**（3 步诊断约 `0.2–0.5s`） | `dev_tools_sanity.py --cold-bench --out-dir runs/t03r_tools_sanity` |
| 非空 `MetaScorer`（双侧）+ `paired_gate` | 4 因子热缓存 **`1.38s / 代`**；外推 30–60 因子库含新入库因子加载约 **`8–18s / 代`** | `t04_m1_gate_smoke/run_metrics.json` |
| 真实 `deepseek-flash`（`thinking: disabled`）单次延迟与高峰成本 | 均值 **`1.94 – 2.09s`**（`p95 = 2.77 – 3.46s`）；高峰账面均值 **`0.0023 – 0.0035 元 / 次`** | T02 `R003b` & `R007` 实测 |
| 峰值物理内存（Peak RSS） | **`646 – 729 MB`**（受 128 项 FIFO 缓存严格约束） | T03R / T04 各脚本实测 |

### 5.2 12 代主实验（E1）满负载耗时修订与 B2 / B3 公平停止规则

1. **修正 T02 过强外推**: T02 `R007` 三轮 48s 中有两轮在 DSL/辩论阶段提前退出，不能代表满负载。按**满负载保守模型**（80% 轮次完整执行初始评估 + 3 步工具 + 1 次修复复评 = 每轮约 `9.3s` 本地计算 + `9–10` 次 LLM 调用）：
   - 常规网络（单次 `2.1s`）：单轮约 `28s`，**E1（12 代 × 10 轮 + 12 次 Meta/门控）预计 `60 – 95 分钟`（1.0 – 1.6 小时）**；
   - 晚高峰慢网抖动（按 `p95 = 3.5s` + 60 因子库相关性与门控开销）：预计 **`1.8 – 2.6 小时`**，作为夜间调度的待实测工作范围（远低于 10 小时窗口，但不做脱离负载假设的 35 分钟绝对承诺）。
2. **E1 / E2 / E3 预算充裕度**:
   - E1 120 轮 + 12 次 Meta 高峰口径预计 **`3.8 – 7.5 元`**（完全在 `main_rsi = 11.00 元` 硬上限内；夜间闲时实际扣费约减半）。
3. **B2 与 B3 预登记公平规则**:
   - **B2（`baseline_fixed_v0`，等预算对照）**：严禁写死 60 轮！待 E1 跑完取得确切高峰口径账本总支出 $C_{\text{E1}}$ 后，以完全相同的 `PriceTable(0.04, 2.0, 8.0)` 设定 `--task-budget-rmb` 为 $C_{\text{E1}}$ 运行固定 `v0` 内层，直至账本预留触顶自然停止。
   - **B3（等轮数对照）**：直接截取 B2 前 **60 轮**（`12 × 5`）入库快照，零额外 API 费用。

---

## 6. M1 达标判定与剩余真实实验 / 人类事项

- **M1（计划 2026-11-22）结论：✅ 已于 2026-11-17 提前达标（70–80 档闭环完整打通，80–90 档机制与外层门控基础设施就绪）**
  - 已具备：真实 `deepseek-flash` API 校准与三轮内层闭环（含真实红蓝对抗拦下符号矛盾、真实 3 步 ReAct 工具调用、真实 Qlib 评估）、版本绑定无 Key 禁网确定性回放、8 个真实诊断工具与 4 项离线宏观缓存、受保护 `v4` 数据身份与三维原子预算账本、启动前完整性 preflight（`verify=[]`）、非空 `PortfolioOrder` → Valid 净值与 B1 同口径对比、以及 2 代真实非空正式 gate 冒烟。
- **诚实保留的 90+ 档证据缺口与后续事项（绝不夸大已达成 90+）**:
  1. **真实 LLM 自主合法修复→复评提升案例仍待 W2 产生**: T02 `R007` Round 0 修复表达式因 AST depth=7 回退，T03 的 3 条成功修复轨迹与 T04 的经典四因子库均为 `MockBackend` / 人工预置验证；尚需在 W2 正式付费实验（E1 / B2）中采集真实模型自主修复并通过复评的日志案例。
  2. **W2–W3 正式付费实验待运行**: E1（12 代主实验）、E2（等预算 B2 及前 60 轮截取 B3）、E3a–d 消融、E4 蜜罐审计，以及 `2026-12-01` 代码冻结打标 `freeze` 后一次性执行 `05_final_test.py`。
  3. **人类协作待补事项**: （1）在 DeepSeek 控制台核对 T02 93 笔调用的实际财务扣费金额（与账面高峰估算 `0.3657444` 元对照）；（2）在最终报告冻结前补充团队网盘/固定数据包（`cn_data` 压缩包与 `data/macro/*.csv`）的助教下载链接说明。
