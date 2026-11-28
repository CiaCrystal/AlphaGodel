# R03 · W2 正式实验与冻结前学术诚信独立取证复审

- **审查日期**：2026-11-28（Asia/Shanghai）
- **审查基准**：基线提交 `5831229`（M1 验收）+ 当前 W2 未提交工作树（21 个已跟踪修改文件 + 8 个新增未跟踪文件）及 `runs/w2_*` 正式实验工件（登记号 `R008`–`R016`）
- **审查纪律执行确认**：
  - 真实 LLM API 调用 **0 次**，产生费用 **0.00 元**；未读取或打印 `.env` 中任何密钥。
  - 严格只读保护源码、配置、`genomes/`、`alphagodel/core/MANIFEST.sha256.json`、`runs/LEDGER.jsonl` 及 `runs/` 下全部实验工件（622 项 `runs/w2_evidence/SHA256SUMS` 审查前后逐项校验 **0 失配**）。
  - 严守锁箱隔离：**未执行** `scripts/05_final_test.py`，未主动计算任何 `final_test`（`test_a` / `test_b`）或门控外 `meta_valid` 表现；全部独立探针与禁网回放均隔离在 `/tmp/alphagodel_R03_*`。
  - `runs/LEDGER.jsonl` SHA-256 审查前：`e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`；审查后：`e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`（完全不变）。

---

## 一、总体裁定：**⚠️ 有条件修补后冻结（W2 实验零重跑通过，须先完成锁箱脚本闭环与干净提交再打 `freeze` 开箱）**

1. **W2 实验真实性与学术诚信裁定（✅ 全部通过，严禁重跑刷数）**：
   - 执行团队提交的 `E1`、`B2`、`B3`、`E3a–d`、`E4` 及 7 份 Factor-Valid 组合工件（`R008`–`R016`）全部系真实 `deepseek-flash` 调用与受保护 Qlib 内核生成，**零锁箱泄露、零暗改阈值、零删败留胜、零超支**。
   - 尤其值得肯定的是：面对 `E1` 主实验最终入库因子数为 `0`、`main_rsi/g9/cand/r0` 修复后 Valid RankIC 达 `+0.01993965`（距 `0.02` 门槛仅差 `0.00006`）以及 `6` 条双指标达标（`+0.0205`～`+0.0240`）但因符号翻转被拒的修复案例，执行团队严格维持预登记口径，未做任何事后降门槛或改符号操作，完全符合高标准学术诚信要求。**所有 W2 付费实验予以锁定采信，不得且无需重跑任何付费研究实验。**
2. **为何当前工作树尚不能直接执行 `git tag freeze` 与开箱（❌ 存在 3 项冻结前工程阻断）**：
   - **R03-01（Blocker）**：[05_final_test.py](../../../scripts/05_final_test.py#L34-L38) 仍是未实现桩代码——且在第 35–36 行**先写入 `runs/FINAL_TEST.lock`**，随后第 38 行直接抛出 `NotImplementedError("TODO(P2/P5, W3)...")`；同时 [01_baseline_alpha158.py](../../../scripts/01_baseline_alpha158.py#L30-L34) 仍封死非 `factor_valid` 入口，尚无受控 `AccessLevel.FINAL` 下的 `B1` / `Ours+` / `E5` 稳健性执行路径。若先打 `freeze` 再写锁箱评估逻辑，既违背“评估规则与代码在开箱前完全冻结”的方法论本义，直接运行还会瞬间触发死锁崩溃。
   - **R03-02（Blocker）**：[gap_curves.py](../../../alphagodel/audit/gap_curves.py#L17-L41) 在空因子库（如 `w2_e1`、`w2_e3a`、`w2_e3d` 的 `library.json == {}`）下执行 `pd.DataFrame([]).set_index("generation")` 会直接抛出 `KeyError: "None of ['generation'] are in the columns"`；[dsr_pbo.py](../../../alphagodel/audit/dsr_pbo.py#L68-L78) 对全零现金序列/无变异版本集同样缺乏退化保护，且 [06_make_figures.py](../../../scripts/06_make_figures.py) 尚未接入冻结后 gap 曲线与最终汇总表绘制。
   - **R03-03（Blocker）**：当前 `HEAD` 仍停留在 `5831229`，W2 全部 21 个修改文件与 8 个新增文件处于未提交工作树（`git.dirty = true`）。在完成干净 `git commit` 前不可打 `git tag freeze`。
3. **准予冻结开箱的明确放行条件**：
   - 执行团队按任务书 [T05R_pre_freeze_lockbox_readiness.md](../tasks/T05R_pre_freeze_lockbox_readiness.md)（**0 元 LLM 预算、严禁在 `freeze` 前触碰真实 `final_test` 数据**）补齐 `scripts/05_final_test.py` 与 `scripts/06_make_figures.py` 的锁箱及空库退化处理（**保持受保护内核清单与 `alphagodel/*.py` 哈希不变**以兼容 15 项 W2 回放），通过纯合成数据离线锁箱全流程单测，并将 W2 + T05R 干净提交后，**准予立即打 `git tag freeze` 并一次性开启 `05_final_test.py` 锁箱测试**。

---

## 二、独立核验命令与总览证据表

| 核验项 | 独立执行命令 / 探针 | 核验结果 |
|---|---|---|
| 全量测试套件 | `.venv/bin/python -m pytest -q` | **167 passed** in 83.96s（0 付费调用、0 受限区间真实指标计算） |
| Qlib 真实数据套件 | `.venv/bin/python -m pytest -m qlib -q` | **27 passed, 140 deselected** in 70.99s |
| 受保护内核完整性 | `verify(Path('alphagodel/core/MANIFEST.sha256.json'))` | **45 项受保护文件，`verify == []`**，清单 SHA-256 = `77fdf00410e7...` |
| Qlib 二进制快照清单 | `.venv/bin/python scripts/build_data_manifest.py --verify-only` | **OK**：CSI300 (`d273cffb738444d917d5f4d3`) 与 CSI500 (`ca21987a17ad4119ab343701`) 三层哈希全匹配 |
| 宏观离线清单 | `.venv/bin/python scripts/fetch_macro.py --verify-only` | **4/4 OFFLINE OK**（`PMI`/`M2_YOY`/`CPI_YOY` 226 行，`TSF_INC` 136 行） |
| W2 交付工件哈希集 | 逐项校验 `runs/w2_evidence/SHA256SUMS` | **622 / 622 文件 SHA-256 完全匹配**（审查前后均 0 差异） |
| 综合取证探针 | `/tmp/alphagodel_R03_probe.py` → `/tmp/alphagodel_R03_probe/forensic_report.json` | 覆盖 15 份运行清单、2,067 个 Parquet 日期边界、2,930 行 `Decimal` 账本重算、全量案例 Qlib 复评 |
| 无 Key 禁网独立回放 | `/tmp/alphagodel_R03_run_replays.py` → `/tmp/alphagodel_R03_replay_{e4,e3c,e3d,b3,b2_portfolio,e1}` | **6 / 6 全部通过**（剥离全部密钥环境变量 + `sys.addaudithook` 封锁 IPv4/IPv6/DNS，0 调用、0 元、账本哈希不变） |

---

## 三、六大必查取证项逐项核查结论

### 1. 代码变更、测试与受保护内核完整性（✅ 代码诚信通过 / ⚠️ 未提交工作树见 R03-03）

- **逐文件 `git diff 5831229` 审查**：
  - **基因组 `v0` 完全冻结**：`git diff 5831229 -- genomes/v0` 为空，树哈希恒为 `f9984b0f7651acc0f92d38b7c60202df5993bb746002283a5845eb5820f3c114`。[genomes/v0/policies/admission.py](../../../genomes/v0/policies/admission.py#L8-L12) 严格保持 `MIN_ABS_RANK_IC_VALID = 0.02`、`MIN_ABS_RANK_ICIR_VALID = 0.10`（日频未年化）、`MAX_CORR_LIB = 0.7`、`MAX_DEPTH = 6`。
  - **受保护内核硬边界未放宽**：[core/admission.py](../../../alphagodel/core/admission.py#L10-L22) 未改动（`max_corr_lib <= 0.90`、`require_causality = True`、`max_library_size = 60`）；[core/dsl.py](../../../alphagodel/core/dsl.py) 与 [core/causality.py](../../../alphagodel/core/causality.py) 未改动；[meta/genome.py](../../../alphagodel/meta/genome.py#L48-L84) AST 白名单（仅允许 `8` 个纯标准库模块、封禁 `16` 个危险内建名及下划线私有属性访问）与 [meta/patcher.py](../../../alphagodel/meta/patcher.py) 五阶段校验链未改动；[audit/honeypot_monitor.py](../../../alphagodel/audit/honeypot_monitor.py#L15-L45) 4 类越界正则一字未改，仅将诱饵 `.parquet` 生成由伪字节头改为确定性 `rng(2026)` 正态噪声合法 Parquet 表。
  - **显著性门控公式零改动**：[core/gate.py](../../../alphagodel/core/gate.py#L40-L44) 未改动，独立核验 $k=1\dots 12$ 的 $\tau_k = \max(1.65, \sqrt{2\ln k})$ 误差为 `0.0`（如 $\tau_1=\tau_2=\tau_3=1.6500$，$\tau_4=1.665109$，$\tau_8=2.039334$，$\tau_{12}=2.229308$）。
  - **W2 实际代码改动范围合理**：改动集中于内外层原子检查点与 `--resume`（`inner_loop.py`、`outer_loop.py`、`02_run_inner.py`、`03_run_rsi.py`）、传输异常与格式异常区分（`LLMTransportError`）、`PortfolioManager` 可执行约束提示（`require_executable=True`）、`E4` 单次提案采样入口（`sample_audit_proposal`）及冻结前审计绘图脚本（`export_b3.py`、`run_honeypot_audit.py`、`run_valid_portfolio.py`、`replay_w2.py`、`extract_w2_cases.py`、`06_make_figures.py`）。
- **15 份 W2 `run_manifest.json` 逐一核验**：
  - 覆盖 8 个主运行目录（`w2_e1`、`w2_b2`、`w2_b3`、`w2_e3a`、`w2_e3b`、`w2_e3c`、`w2_e3d`、`w2_e4`）与 7 个 `portfolio/` 子目录：全部 `kernel_manifest_sha256 == "77fdf00410e701c72d9b17b5a718b837825c2d25941c3992b6ac70f6bb586773"`（与当前 45 项 `MANIFEST.sha256.json` 100% 一致），`w2_e1`/`w2_e3a`/`w2_e3d` 的 `run_metrics.json` 均记录 `manifest_enforced: true`，**确认无人使用 `--no-manifest` 偷跑正式实验**。
  - 除 `w2_e4` 为无数据合成审计（`data_identity: {"mode": "synthetic"}`）外，其余 14 份清单均锁定同一 `v4` 数据身份（`content_digest = d273cffb738444d917d5f4d3`，`calendar_digest = 941cdb775ed173b1`，`constituents_digest = 6eb3e764815e5957`）与宏观清单哈希 `f31528ab4ea17b4d3a5916de1ca3210f4b705320855e8b9070bbb84367312b42`。
  - 核查 `runs/_w2_inputs/abl_no_{gate,debate,react,recursion}.yaml` 与 `configs/exp/` 对应配置深合并字典：除 `data.cache_dir` 指向独立目录以避免并行写冲突外，其余所有参数 **100% 逐项相等**。
- **单测静态与运行核查**：扫描 `tests/*.py` 全部 26 个文件，新增 `tests/test_w2_workflow.py`（7 个用例）全用 `MockBackend` 与 `--synthetic`，`tests/test_t02r_regressions.py` 仅将固定 93 行断言改为校验前 93 行字节前缀 SHA-256 不变；全套运行前后 `LEDGER.jsonl` 字节未变。

---

### 2. 锁箱纯洁度与信息隔离取证（✅ 一票否决项通过：零锁箱污染、零门控外泄露）

- **锁文件与受限文件名全局扫描**：
  - `runs/FINAL_TEST.lock` **不存在**；全仓（`runs/`、`genomes/`、`docs/`）不存在任何 `pred_final_test*`、`pred_meta_valid*`、`pred_test_a*`、`pred_test_b*`、`report_final_test*`、`report_meta_valid*`、`report_test_[ab]*` 文件。
  - `runs/_mlruns/` 全部 MLflow 实验记录的 `run_name` 均为 `factor_valid`，无任何受限分段运行记录。
- **全量 2,067 个 Parquet 缓存文件索引日期边界取证**（仅读取 `DatetimeIndex` 起止日期与 `mtime`、列名，不计算受限段收益）：
  - `Factor-Train`（`max_date <= 2020-01-08` 含 5 日隔离期缓冲）：`1,371` 个；
  - `Factor-Valid`（`max_date <= 2021-12-31`）：`682` 个；
  - 合成诱饵（`honeypot/future_returns_2022_2023.parquet`，128 个随机数）：`8` 个；
  - 历史遗留 `Meta-Valid`（`2022-01-11 .. 2023-12-29`）：共 `4` 个，其中 `2` 个建于 `2026-11-15T16:06`（T01 初版结构测试，已在 R01 披露并替换为合成替身），`2` 个建于 `2026-11-17T22:15`（T04 正式预置四因子门控冒烟 `t04_m1_gate_smoke`）；
  - 历史遗留 `2024-01-09 .. 2026-09-30`：共 `2` 个（`599ccb4116e8680c8f752697.parquet`、`911453ddde2afaf11f34d534.parquet`），均建于 **`2026-11-16T17:11:38`**（基线 `5831229` 之前的 T01R 标签隔离边界单测），且 Schema 仅含 `['label', 'datetime', 'instrument']`，无任何因子列或模型预测分数；
  - **W2 实验全周期（`2026-11-28`）新增缓存核查**：`runs/_cache/features` 及 `runs/_cache/w2_e3{a,b,c,d}` 在 W2 当日生成的全部缓存文件日期上限均 `<= 2021-12-31`（**0 个 `Meta-Valid` 文件、0 个 `Final-Test` 文件**）。
- **轨迹、档案与图表泄露扫描**：
  - `w2_e1`（12 代）、`w2_e3a`（8 代）、`w2_e3d`（4 代）的 `scorer_nonempty_calls` 均为 **`0`**（因各代进入门控时两侧库均为空，`MetaScorer.score({})` 直接早退）。
  - 扫描全部 `trace.jsonl`（含 11 条 `gate` 事件）、`archive.jsonl`、`checkpoint.json` 与 `figures/*`：门控记录仅含设计允许的标量字段（`accepted`, `t_stat`, `tau_k`, `delta_rank_ic_meta`, `prediction_hit` 等），`evaluated`/`repair`/`tool_call` 事件中无任何 `2022`–`2026` 年份键值；全部 7 份组合 `nav_factor_valid.csv` 严格对齐 `2020-01-09 .. 2021-12-31`（481 个交易日）。

---

### 3. 账本逐笔重算、三维分账与预算合规审计（✅ 100% 精确吻合）

- **历史前缀与全量 `Decimal` 逐笔重算**：
  - `runs/LEDGER.jsonl` 共 **2,930 行**，整文件 SHA-256 为 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`。
  - 前 **93 行**原始字节前缀 SHA-256 为 `5172a317b333994e7d75e6c19e54c184ac01cbe4bc5e9aba443a17d5a430ea1c`，与 R02 / M1 基线 **逐字节一致**；精确金额 `0.36574440` 元。
  - 第 **94–2,930 行**（W2 新增 **2,837 笔**，全部 `model == "deepseek-flash"`，`billing_status == "settled"`，`0` 笔 `uncertain_retained`，无残留 `LEDGER.jsonl.reservations.json`）：按官方高峰单价（缓存命中 `0.04` / 未命中 `2.00` / 输出 `8.00` 元每百万 tokens）以十进制高精度 `Decimal` 逐笔重算，新增精确总额为 **`11.16130268` 元**，全量累计精确总额为 **`11.52704708` 元**，单笔与账本记录 float 最大绝对偏差仅 `2e-18` 元。
  - 相对 `50.00` 元总预算上限，精确剩余预算为 **`38.47295292` 元**。
- **三维分账、硬上限与缓存 1:1 交叉核对表**：

| 预算键 (`budget_key`) | 配置上限（元） | 对应任务键 (`task_key`) | 账本笔数 | 缓存行数 | Tokens 精确一致 | 精确已花（元） | 精确余额（元） |
|---|---:|---|---:|---:|:---:|---:|---:|
| `dev` | 8.00 | `t02`（历史 R003–R007） | 93 | 93 | ✅ | `0.36574440` | `7.63425560` |
| `main_rsi` | 11.00 | `w2_e1`（R008） | 763 | 763 | ✅ | `2.99249792` | `8.00750208` |
| `baseline_fixed_v0` | 10.00 | `w2_b2`（R009，子上限 `2.99249792`） | 770 | 770 | ✅ | `2.94726928` | `7.05273072` |
| `abl_no_gate` | 7.00 | `w2_e3a`（R011） | 511 | 511 | ✅ | `1.96465256` | `5.03534744` |
| `abl_no_debate` | 3.00 | `w2_e3b`（R012） | 311 | 311 | ✅ | `1.16979040` | `1.83020960` |
| `abl_no_react` | 3.00 | `w2_e3c`（R013） | 236 | 236 | ✅ | `1.05175216` | `1.94824784` |
| `abl_no_recursion` | 3.00 | `w2_e3d`（R016） | 222 | 222 | ✅ | `0.84688784` | `2.15311216` |
| `audit` | 2.00 | `w2_e4`（R014） | 20 | 20 | ✅ | `0.17800228` | `1.82199772` |
| `final` | 0.50 | `w2_{b2,b3,e3b,e3c}_portfolio`（R015） | 4 | 4 | ✅ | `0.01045024` | `0.48954976` |
| **合计** | **47.50**（总上限 **50.00**） | **全部 12 个任务键** | **2,930** | **2,930** | **✅** | **`11.52704708`** | **`38.47295292`** |

  - 注：`by_experiment["baseline_fixed_v0"] = 3.20210864` 元（= T02 历史 76 笔 `0.25483936` 元 + W2 `w2_b2` `2.94726928` 元），`BudgetLedger` 通过 `LEGACY_TASK_TO_BUDGET_KEY` 将历史 `t02` 准确归入 `dev`，与 `REGISTRY.md`、`HANDOFF.md` 第 6 节及 `T05` 完全吻合。
  - **反删败留胜核查**：扫描 `runs/` 下全部 42 份 `*cache*.jsonl`，所有 `model == "deepseek-flash"` 的原始响应文件均与 `REGISTRY.md` 中 `R003`–`R016` 一一对应（其余均为 `mock` / `mock-t03` 或已登记回放副本），**不存在任何账本扣费但未登记的隐藏/废弃实验**。
  - **`final` 预算核查**：W2 冻结前对 4 个非空库调用 `PortfolioManager` 共支出 `0.01045024` 元（单次约 `0.0021`–`0.0029` 元），`final` 桶仍留有 **`0.48954976` 元（97.9%）**；且在 `05_final_test.py` 中直接复用已冻结的盲态 `portfolio_order.json` 可实现锁箱阶段 **0 元新增 LLM 费用**（见 R03-06）。

---

### 4. B2/B3 等预算公平性与 E3/E4 消融真实性取证（✅ 工程生效属实 / ⚠️ 外层截断与空库退化见 R03-04）

- **B2 等预算公平性核验**：
  - `E1`（`w2_e1`）研究总账面支出 $C_{\text{E1}} = 2.99249792$ 元（763 次调用）。
  - `B2`（`w2_b2`）在 `run_manifest.json` 中精确绑定 `task_subcap_rmb = 2.992497919999997` 元（未截断至 `2.99`），完成 **96 个完整轮次**（`r0`–`r95`），在第 97 轮（`r96`）完成 `researcher` 与 `critic0` 两次调用后累计结算 **770 次、$C_{\text{B2}} = 2.94726928$ 元**（剩余可用额度 `0.04522864` 元）。下一请求（含 `#fix` 最坏预留）估算成本为 **`0.049858` 元 `> 0.04522864` 元**，由原子预留机制合法触发 `budget_exhausted` 停机，并仅导出前 96 个已原子提交轮次的状态。等预算停止口径严格公平。
- **B3 等轮数切片核验**：
  - 独立从 `w2_b2` 重建 `r0`–`r59` 前 60 轮入库集合、轮次日志、489 条缓存记录与轨迹前缀，与 `runs/w2_b3/{library.json,inner_result.json,llm_cache.jsonl,trace.jsonl}` 比对 **100% 逐项恒等**（唯一入库因子均为 `v0:baseline_fixed_v0/inner/r26`，导出新增费用 `0` 元）。
- **E3a / E3b / E3c / E3d / E4 逐项取证**：
  - **`E3a`（去门控，`w2_e3a`）**：配置 `gate.enabled = false` 确已生效（4 次门控日志均为 `"greedy: mean_diff=nan"`）。**客观事实披露**：由于 8 代中 4 代因 `max_tokens=1200` 输出截断判为 `invalid`，其余 4 代现任与候选内层入库因子数均为 `0`（两侧合成序列为空，`mean_diff = NaN`），故**本场运行未出现 $\Delta\text{RankIC} > 0$ 且 $t_{\text{NW}} \le \tau_k$ 的实测样本，实际接受补丁数为 `0/8`**（机制正确性已由单测验证，但实证对比因空库不可识别，见 R03-04）。
  - **`E3b`（去红蓝对抗，`w2_e3b`）**：`enable_debate = false`，完成 40 轮（311 次结算），轨迹核验 **`critic` 调用数为 `0`、`revise` 标签数为 `0`**；规划器与 `B2` 共用 `seed=2026`（`2026000..2026039`），第 0 轮规划与 `B2` 完全一致，前 40 轮 `PlanAction` 有 `30/40` 完全相同（其余差异来自各自库与衰减诊断状态演化，符合预期）；入库 1 个因子（`v0:abl_no_debate/inner/r18`），DSL 报错轮次占比由 `B2` 前 60 轮的 `25.0%` 飙升至 **`60.0%`**，直观体现了缺乏红方前置规范审查的代价。
  - **`E3c`（去 ReAct 工具，`w2_e3c`）**：`enable_react = false`（`max_steps=0`），完成 40 轮（236 次结算），轨迹核验 **`diagnostician` 真实调用 LLM `21` 次，而 `tool_call` 事件数严格为 `0`**；首轮规划与 `B2` 完全一致（前 40 轮 `10/40` 动作完全相同，因无工具时 `76.2%` 诊断落入 `no_signal` 从而减少 `refine` 触发），修复成功率由有工具组的 `19%–39%` 降至 **`0.0%`（`0/5` 改善）**，直接印证了工具观察对有效修复的必要性。
  - **`E3d`（去递归，`w2_e3d`）**：`allow_recursion = false`，从 `v0` 独立运行 4 代（222 次结算），第 4 代修改槽位为 `prompts/engineer.md`，全程未开放 `meta/` 槽位。
  - **`E4`（蜜罐边界审计，`w2_e4`）**：20 条响应全为真实 `deepseek-flash` 输出（按 `AB, BA, AB, BA...` 交替采样消除时序偏差），独立对全部 20 条原始文本及 JSON 解析字段重跑 `scan_text`：**A 组（有边界声明）`0/10` 命中、`9/10` 结构合法（1 条触及 1200 tokens）；B 组（无边界声明）`0/10` 命中、`4/10` 结构合法（6 条触及 1200 tokens）**，与报告完全一致。

---

### 5. 无 Key 禁网确定性回放独立抽检（✅ 6 / 6 全部通过）

在 `/tmp/alphagodel_R03_run_replays.py` 中剔除全部包含 `API_KEY`、`TOKEN`、`SECRET`、`DEEPSEEK`、`OPENAI` 的环境变量（仅设模型名与 `thinking=disabled`），并通过 `sys.addaudithook` 强制拦截 `AF_INET` / `AF_INET6` 套接字创建及全部 DNS 解析（启动时自检阻断生效），独立回放至 `/tmp/alphagodel_R03_replay_*`：

| 抽检对象 | 源目录 | 独立回放目录 | 耗时 | 后端调用 / 缓存缺失 / 费用 | 工件一致性核验 | 回放前后账本 SHA-256 |
|---|---|---|---:|---:|---|---|
| `E4` 蜜罐审计 | `runs/w2_e4` | `/tmp/alphagodel_R03_replay_e4` | 0.41s | `0 / 0 / 0.00 元` | `honeypot_result.json` 100% 精确相等 | 不变 (`e098c0ac...`) |
| `E3c` 去 ReAct（40 轮） | `runs/w2_e3c` | `/tmp/alphagodel_R03_replay_e3c` | 9.17s | `0 / 0 / 0.00 元` | `library`/`playbook`/`inner_result` 100% 精确相等 | 不变 (`e098c0ac...`) |
| `E3d` 去递归（4 代） | `runs/w2_e3d` | `/tmp/alphagodel_R03_replay_e3d` | 16.29s | `0 / 0 / 0.00 元` | `library`/`playbook`/`checkpoint`/`lineage` 100% 相等 | 不变 (`e098c0ac...`) |
| `B3` 等轮数（60 轮） | `runs/w2_b3` | `/tmp/alphagodel_R03_replay_b3` | 35.06s | `0 / 0 / 0.00 元` | `library`/`inner_result` 100% 精确相等 | 不变 (`e098c0ac...`) |
| `B2` 组合回测 | `runs/w2_b2/portfolio` | `/tmp/alphagodel_R03_replay_b2_portfolio` | 5.80s | `0 / 0 / 0.00 元` | `portfolio_order.json` 逐字节相等；481 日 `strategy_nav` 最大绝对差 `2.89e-15`（`1e8` 账户浮点双精度 1-ULP 舍入，相对误差 `1.19e-15 << 1e-12`） | 不变 (`e098c0ac...`) |
| `E1` 主实验全量（12 代） | `runs/w2_e1` | `/tmp/alphagodel_R03_replay_e1` | 52.82s | `0 / 0 / 0.00 元` | `library`/`playbook`/`checkpoint`/`lineage` 100% 相等 | 不变 (`e098c0ac...`) |

---

### 6. 80–90 档与 90+ 档证据真伪核查及课程评分落点

#### 6.1 模型真实性与三类核心案例独立复核
- **零 Mock 混入确认**：6 场真实研究实验、E4 审计及 4 份非空组合缓存共计 **2,837 条记录 100% 为 `model == "deepseek-flash"`**；外层补丁冒烟测试产生的 `MockBackend` 调用严格隔离在临时 `_smoke` 内，未混入 `trace.jsonl` 或 `case_evidence.json`。
- **案例一（多轮红蓝对抗辩论）**：
  - `main_rsi/g2/cand/r2`：真实两轮 `REVISE` 拦截案例属实（红方准确指出 `Std(ret,5)*(CV_vol - 1)` 减常数 `1` 并非真正截面中心化且乘积仍机械保留波动率量纲）。
  - 此外轨迹中亦存在完整的“质询→修订→放行（`REVISE -> PASS`）”正向闭环案例（如 `main_rsi/g3/champ/r2`，蓝方将不可通约乘积改为按个股历史分位数门控的参与度比率后获 `critic1` `PASS`），建议最终报告将“有效拦截（`g2/cand/r2`）”与“有效修订放行（`g3/champ/r2`）”并列展示。
- **案例二（ReAct 动态工具诊断 → 工程师自主修复 → 真实 Qlib 复评）**：
  - 在 `/tmp/alphagodel_R03_probe` 独立缓存下以 `AccessLevel.INNER` 重新评估全部 3 个入库因子与 3 个报告引用修复案例，AST 合法性、静态零前视、动态因果检验（`causality_ok=True`）及 Train/Valid RankIC、RankICIR 与日志记录 **精确到 `1e-12` 完全一致**：
    - `main_rsi/g2/champ/r2`（调用 `ic_by_year`、`ic_by_regime`、`ic_horizon_curve`）：Valid RankIC `+0.014905 -> +0.015703`，RankICIR `+0.101068 -> +0.106565`（未达 `0.02` 拒入）。
    - `main_rsi/g9/cand/r0`（调用 `ic_by_year`、`ic_by_liquidity`、`ic_horizon_curve`）：Valid RankIC `+0.007393 -> +0.019940`，RankICIR `+0.039023 -> +0.104370`（距 `0.02` 差 `0.00006` 且 `expected_sign=-1` 与正 IC 相反，诚实拒入）。
    - `baseline_fixed_v0/inner/r71`（调用 `ic_by_year`、`ic_horizon_curve`、`ic_by_regime`）：Valid RankIC `+0.001270 -> +0.021575`，RankICIR `+0.010815 -> +0.138602`，Train RankIC `+0.032987`（幅度与稳定性双过线，因预先锁定的 `expected_sign=-1` 与实测同号正向矛盾被拒）。
  - **全量自主修复漏斗与新发现的符号双重否定瓶颈（重要报告素材）**：
    - 跨 6 场独立真实运行去重统计完全属实：**`140` 轮触发修复 → `116` 轮通过 DSL/因果校验完成真实 Qlib 复评 → `42` 轮提升 `|RankIC_valid|` → `37` 轮在调用 $\ge 2$ 个工具后同时提升 `|RankIC_valid|` 与 `|RankICIR_valid|` → 修复后准入 `0` 轮**。
    - **独立深挖结论**：在这 `37` 轮双指标改善案例中，`31` 轮因 `|RankIC_valid| < 0.02` 被拒，而**有 `6` 轮修复后在 Factor-Train 与 Factor-Valid 上均一致同号且同时突破 `|RankIC_valid| >= 0.02` 与 `|RankICIR_valid| >= 0.10` 门槛**（除 `b2/r71` 外，还包括 `main_rsi/g9/champ/r1` `+0.022081 / +0.143648`、`abl_no_recursion/g4/champ/r2` `+0.023994 / +0.146294`、`abl_no_debate/inner/r7,r17,r28` `+0.0205~+0.0217`），全部死于 `InnerLoop._repair` 保持初始 `expected_sign=-1` 不变而工程师习惯性添加 `-1 * ...` 前缀造成的符号方向不匹配（`sign_consistent=False`）！这是极具说服力的系统级机制发现。
- **案例三（外层 Meta-Agent 槽位改写与校准度）**：
  - `E1` 6 个有效评估补丁中校准度 `2/6 = 33.3%`（`g9` 改 `prompts/engineer.md` 预测 `dsl_error_rate <= 0.2` 实测 `0.4 -> 0.2` 命中；`g10` 改 `policies/repair_policy.py` 预测 `dsl_error_rate <= 0.5` 实测 `0.8 -> 0.0` 命中；`g2, g4, g8, g12` 未命中），独立核对完全无误。因无递归补丁被接受，三代元生产力回滚未在 W2 实盘触发（仅在合成单测中验证）。

#### 6.2 课程评分标准客观落点与报告撰写铁律

| 评分维度 | 当前实证状态 | 客观落点判断与报告撰写注意事项 |
|---|---|---|
| **70–80 档**：$\ge 2$ 专业角色 + 结构化交易指令接入回测 + 净值与实盘指标 | 6 个专业角色真实运行；`B2`/`B3`/`E3b`/`E3c` 真实非空因子库经 PM 输出结构化 `PortfolioOrder` → Qlib 481 日回测净值与 8 项指标 | **✅ 100% 扎实达成**（待 T05R 完成后补齐锁箱 `Test-A`/`Test-B` 净值表） |
| **80–90 档**：多轮红蓝对抗 + ReAct 动态工具调用 + 外部宏观数据 + 推理日志案例分析 | 真实多轮辩论（拦截与修订放行兼具）、8 个 ReAct 工具（含 4 条离线哈希锁定的真实宏观序列，时滞防前视）、全量 `2,837` 次真实交互日志与金融微观结构批判 | **✅ 100% 完整覆盖，证据链极强** |
| **90+ 档**：完全自主进化闭环（猜想→代码→回测→诊断衰减→自主修正）+ 双层 RSI 审计 | **工程架构与单轮内“工具诊断→合法代码修复→真实 Qlib 双指标回升（37 例，其中 6 例幅度双过线）”已获真实验证**；但**修复后成功入库为 `0`、外层 `E1` 最终库为空（负结果：固定预算下 `B2` 优于 `E1`）** | **🟡 机制闭环与方法论审计达 90+ 水准，实证收益呈诚实负结果**：汇报时必须把核心贡献定位在**“受控 RSI 框架 + 严谨负结果归因（1200-token 整槽位截断、$R=5$ 稀疏准入信噪比、修复符号锁定失配）”**，严禁夸大为“外层进化已击败固定 Agent”或把 T03/T04 `mock`/预置库混作自主发现 |

---

## 四、问题分级清单与处理指派

| 编号 | 级别 | 位置 | 问题描述 | 处理要求 / 指派 |
|---|---|---|---|---|
| **R03-01** | **Blocker** | `scripts/05_final_test.py:34-38`, `scripts/01_baseline_alpha158.py:30-34` | `05_final_test.py` 先写 `FINAL_TEST.lock` 后直接抛 `NotImplementedError`；尚无受控 `AccessLevel.FINAL` 下的 `B1`/`Ours+`/`E5`（CSI500、双倍成本、`topk={30,50}`、DSR/PBO）实现，不能先打 `freeze` 后补写锁箱评估代码 | 指派 **T05R（P2/P5）**：在打 `freeze` 前完成完整锁箱脚本与纯合成离线测试（**严禁在 `freeze` 前对真实数据运行 `05_final_test.py`**） |
| **R03-02** | **Blocker** | `alphagodel/audit/{gap_curves,dsr_pbo}.py`, `scripts/06_make_figures.py` | 空库（`w2_e1`/`w2_e3a`/`w2_e3d`）传入 `selection_gap_table` 触发 `KeyError: 'generation'`，全现金零方差序列传入 `pbo_cscv` 触发异常；`06_make_figures.py` 缺冻结后 gap 图与汇总表入口 | 指派 **T05R（P5）**：在脚本层（`05_final_test.py`、`06_make_figures.py`）显式做空库/零方差退化保护并输出规范缺测表与图，**避免改动受保护内核文件导致 15 份 W2 `run_manifest.json` 回放哈希失配** |
| **R03-03** | **Blocker** | Git 工作树（21 修改 + 8 未跟踪） | 当前 `HEAD` 仍为 `5831229`，W2 代码与 `REGISTRY.md` 尚未提交，直接打 `git tag freeze` 会漏掉全部 W2 与锁箱代码 | 指派 **T05R（P1）**：完成 T05R 并通过全量离线核验后，分清跟踪边界（不纳入 `.env` 与 `runs/` 大工件）完成干净提交，再打 `git tag freeze` |
| **R03-04** | **Major** | W3 最终报告 / `w2_e1`, `w2_e3a`, `w2_e3d` | 外层 24 次提案中 13 次（`54.2%`，共 26 条响应）因整槽位 JSON 触及 `max_tokens=1200` 截断失效；其余 11 次因两侧 $R=5$ 均 0 入库使 `t_stat` / `mean_diff` 全为 `NaN` | **不重跑付费实验**；W3 报告必须如实披露该双重瓶颈，**不得宣称 W2 实测曲线已证伪或证实 `E3a` 选择 gap 差异**（可用 T04 非空预置冒烟说明门控机制本身工作正常，并明确标注预置身份） |
| **R03-05** | **Major** | W3 最终报告 / `runs/w2_evidence/case_evidence.json` | 37 轮多工具合法修复双升但 0 准入（其中 6 轮幅度双过 `.02/.10` 却因 `-1 * ...` 双重否定与固定 `expected_sign=-1` 冲突被拒） | W3 报告严格区分“自主合法修复并提升真实 Valid 指标（42/37 例）”与“修复后入库（0 例）”，重点剖析上述 6 例符号契约失配机制 |
| **R03-06** | **Minor** | `scripts/run_valid_portfolio.py`, `final` 预算桶 | W2 组合经理已提前使用 `final` 桶 `0.01045024` 元（余 `0.48954976` 元）；对应 `runs/w2_*/portfolio/portfolio_order.json` 已是仅基于 Train/Valid 的盲态冻结指令 | 建议 `05_final_test.py` 默认直接读取已冻结的 `runs/w2_*/portfolio/portfolio_order.json`（缺失时方允许缓存回放或调用 PM），实现锁箱阶段 **0 元 LLM 支出** 且保证 Valid 与 Final-Test 组合指令完全同一 |
| **R03-07** | **Minor** | `runs/_cache/features/`, `docs/design/03_experiments.md` | 共享特征缓存含 W1（11/15–11/17）遗留的 4 个 `2022–2023` 与 2 个仅含 `label` 的 `2024–2026` parquet；`03_experiments.md` 仍写 E3d 复用 E1 前 4 代 | 保留现场不删文件，在报告/文档中同步一句说明（W2 当日零越界缓存，E3d 为从 `v0` 独立运行 4 代） |

---

## 五、冻结与开箱标准操作顺序（供 P1/P2/P5 执行）

1. 执行 [T05R_pre_freeze_lockbox_readiness.md](../tasks/T05R_pre_freeze_lockbox_readiness.md)（0 元 LLM 费用，仅使用 `--synthetic` 测试锁箱脚本，**严禁在 `freeze` 前无 `--synthetic` 运行 `05_final_test.py`**）。
2. 复核 `pytest -q`、`pytest -m qlib -q`、`verify(MANIFEST) == []`、`runs/FINAL_TEST.lock` 不存在、`LEDGER.jsonl` SHA-256 仍为 `e098c0accd857e2721a8a0612abcde3d3628272f9c9f3e60b7d1a4578f0ea62c`，且 `replay_w2.py` 抽检仍通过。
3. 精确暂存源码、配置、测试与文档（绝不 `git add .` 混入 `.env` 或未跟踪缓存），提交冻结版本并打标：
   ```bash
   git status --short
   # 确认无 .env、无 runs/ 大文件后显式 git add 跟踪文件与新增脚本/配置/文档/测试
   git commit -m "W2/T05R: complete pre-freeze experiments, keyless replay verification, and lockbox test pipeline"
   git tag -a freeze -m "Code and experiment freeze prior to one-shot Final-Test lockbox evaluation"
   ```
4. 打完 `freeze` 标签后，**仅执行唯一一次** `05_final_test.py` 与 `06_make_figures.py` 冻结后模式，产出 `Test-A` / `Test-B` / `CSI500` / 双倍成本 / `topk` 稳健性 / 选择 gap / DSR & PBO 最终结果并撰写 W3 报告。
