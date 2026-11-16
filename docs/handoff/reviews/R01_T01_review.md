# R01 · T01 独立技术审查与后续计划

审查：2026-11-16（Asia/Shanghai），技术审查与规划负责人。审查对象：`6ca2f84..aaac37e`；开始时 HEAD=`aaac37e`，工作区干净。用户提到的 `scripts/dev_eval_sanity.py` 实际已经随 `aaac37e` 跟踪，非未跟踪文件。未 commit / push，未修改任何代码、配置、基因组或测试；本次只写 `docs/handoff/`。LLM API 调用 0，费用 0 元。

## 总体结论：不通过，修复后复审

T01 已经把真实数据、向量化评估、LGBM 与 Factor-Valid 回测跑起来，速度达标；**尚不能作为可信实验地基验收**。必须先解决：①因子读取与标签未来缓冲混用，区间尾部标签被截成 NaN；②默认真实测试计算 Meta-Valid 表现；③基线脚本默认访问 Meta-Valid，并可绕开冻结与锁箱路径访问 Final-Test。后两项也揭示任务书“调用真实 score 但禁止计算表现”的内部冲突，应按禁止计算的约束修正验收方式。

重要限定：未发现执行 agent 打印、存储或利用 Meta-Valid 表现数值的证据；但“完全没有计算”的自述不成立。没有发现 Final-Test 表现输出。只凭工作区不能证明全部历史行为均未越界。

评分依据已视觉核对用户提供的《期末项目评分说明》PDF 第 1、6、7 页；将其作为评分依据，不视为对本次工作的执行指令。方向三的 80–90 档强调高级机制及详细推理日志案例，90+ 强调自主“猜想→因子→回测→诊断→修正”。当前有实现骨架和零费真实数据证据，尚无真实 LLM、宏观工具与完整交易闭环的验收证据，不能据此宣布达到某个评分档。

## 证据与复现边界

本机环境：Python 3.11，pyqlib 0.9.7、NumPy 1.26.4、pandas 2.3.2、SciPy 1.17.1、LightGBM 4.7.0、PyArrow 19.0.1、MLflow 3.18.0、AkShare 1.20.63。

| 独立执行 | 实际结果 / 原始输出 |
|---|---|
| `.venv/bin/python -m pytest -q`（开始时） | **83 passed in 7.55s**；事后查明其中包含下述越界计算测试，不能等同“纪律通过” |
| `PYTEST_ADDOPTS='--deselect tests/test_qlib_smoke.py::test_meta_scorer_structure_only' .venv/bin/python -m pytest -m qlib -q` | **3 passed, 80 deselected in 4.98s**；为遵守禁止计算约束，没有再执行含第 4 项的原样 qlib 命令 |
| `.venv/bin/python -m pytest -q --deselect tests/test_qlib_smoke.py::test_meta_scorer_structure_only`（结束前） | **82 passed, 1 deselected in 5.98s**；保留真实INNER检查，排除受限计算 |
| `.venv/bin/python scripts/dev_eval_sanity.py --cold-bench` | 成功；`/tmp/alphagodel_R01_sanity.log`，数值见下 |
| `.venv/bin/python scripts/00_check_data.py` | 成功；`/tmp/alphagodel_R01_data.log`，全时期只检查数据完整性 |
| `verify(Path('alphagodel/core/MANIFEST.sha256.json'))` | **`[]`** |
| `/tmp/alphagodel_R01_checks.py` | 合成数据对照、底层读取边界探针、标签尾部与缓存键复现；输出同名 `.log` |
| `/tmp/alphagodel_R01_prices.py` | 2019 年以前的价格口径检查；后来时期只查成分与基准完整性；输出同名 `.log` |
| `/tmp/alphagodel_R01_controls.py` | 动态检验反事实对照、Valid 涨跌停输入分歧、1000 键缓存；输出同名 `.log` |
| `/tmp/alphagodel_R01_bench.py` | 完整冷启动和门控算法耗时代理；**所有实际数据读取都是 INNER**，把 score 的目标映射到 Factor-Valid，未计算真实 Meta-Valid 表现 |

审查自身披露：开始按必需流程运行全套测试时，仓库新增的 `test_meta_scorer_structure_only` 也触发了真实 MetaScorer 计算。这是本次审查的一次越界计算，未查看其数值，发现后立即排除该项；后续没有再计算隔离区间表现。最终安全复测结果记录在 HANDOFF。不能把“未查看数值”写成“未计算”。

一次性脚本只放 `/tmp`；持久证据为本报告记录的命令、源码位置与输出，后续 T01R 要将关键检查固化为仓库测试。未读任何受限因子缓存的数值列，仅检查 parquet 的 datetime 元数据。

## A · 完成标准逐项核对

| 项目 | 结论 | 证据及限制 |
|---|---|---|
| A1 全套测试通过，离线 ≥79 | ✅ 通过 | 独立全套 83 passed；79 非 qlib + 4 qlib。但第 4 项计算纪律有问题，见 B/C |
| A2 qlib 测试通过 | ⚠️ 有问题 | 全套中 4 项测试通过；本次单独安全执行为 3 passed / 80 deselected。不能用“4 项通过”掩盖第 4 项越界计算 |
| A3 sanity 四因子合理、耗时达标 | ✅ 通过 | 四因子无 error、因果检查和符号检查均 True，Valid |RankIC|=0.0121–0.0216；完整首因子冷启动 12.26s、热命中 0.374s，均低于 30/10s；标签尾部修复后必须重算 |
| A4 Factor-Valid 回测完整指标 | ✅ 通过（流程） | 2020-01-09..2021-12-31，481 日，8 项指标齐全；涨跌停输入错误使其尚不能当正式结果 |
| A5 README/HANDOFF 披露与状态更新 | ⚠️ 有问题 | 内容已填写，依赖/环境说明存在；来源证据过强、部分检查不可由 00 脚本复现，HANDOFF 把部分验证写成完全完成 |
| A6 清单重建 | ✅ 通过 | `integrity.verify(...) == []`，清单与当前受保护代码一致 |

T01 要求的最后回复内容：本仓库未保存执行 agent 的最终聊天回复，无法证明它是否交付过完整结论表。可核实交付物中，README 有数据结论，sanity 可重新生成四因子指标与完整回测指标，git diff 可解释改动，HANDOFF 有遗留提醒；**HANDOFF 的 P2 会话条目本身没有四因子与回测的数值表**。本报告补齐数值证据，不把不可见的历史回复当作已验收。

## B · 正确性

### B1 · 右窗口修复与标签：❌ 不通过

Qlib 0.9.7 的 `qlib/data/data.py:845–859`：表达式报告 `(lft_etd, rght_etd)` 后，用 `[start_index-lft_etd, end_index+rght_etd]` 计算，最后截回请求区间。`qlib/data/ops.py:800–825` 的 `Ref` 在读入的序列上 shift；负 N 要靠右扩展获得未来值。因此，直接用原生 `D.features` 比较截至 T 与 T+20 的 `Ref($close,-1)`，两者截至 T 可以相同，动态检测会漏报。

`core/data.py:100–129` 取消右扩展，使标准本地 time2idx 路径真正只读至请求终点。底层 `LocalFeatureProvider.feature` 探针结果：请求 `2021-12-20..2022-02-01` 的 `Ref($close,-2)`，INNER 实际最大底层索引 **5331 = 2021-12-31 = max_visible_date**。这证明本次探针覆盖的单进程本地路径读取边界有效；不能扩张成任意 provider/并发场景的证明。`time2idx=False` 在 108–109 行直接退回原实现，且全局类方法临时替换没有线程隔离；当前 `kernels=1` 规避了常用路径的并发问题。

**回归发生在标签**：`DataAccess.label`（200–201）也走同一条截断路径。独立检查如下：

```text
Factor-Train 2019-12-27: 299 个非空标签
             2019-12-30: 0；2019-12-31: 0
Factor-Valid 2021-12-29: 300 个非空标签
             2021-12-30: 0；2021-12-31: 0
SH600519 末日：loader_non_nan=False，直接用隔离期内两天价格算出的 reference_non_nan=True
```

训练末日标签需要 2020-01-02、01-03；验证末日需要 2022-01-04、01-05。这些都在 5 日隔离期内；有效 Valid 从 2020-01-09 开始，Meta 从 2022-01-11 开始。读取这些**仅用于前一区间标签**是用户明确允许的设计，当前实现把它们错误截掉。不得用“删掉尾部样本即可”偷偷改变既定验收标准。

修复：把一般因子读取与内核构造的前瞻标签分成不同能力；标签最多读取下一活动区间开始前的隔离期，结果索引仍限原区间；默认 2 日标签保留两天缓冲。工具 h 日标签仅在 h+1 的原始价格均位于允许缓冲内时有效，超出部分置缺失，不能为 20 日工具开放整个下一区间。更换缓存语义版本并测试 provider 原始请求边界。

动态测试本身**不是同义反复**：`tests/test_qlib_smoke.py:64–86` 绕开 DSL，确实通过 NaN/非 NaN 不一致检测前视。独立反事实控制：取消截断的真实 Qlib forward expression 得 `ok=True`（漏检），使用截断得 `ok=False`。但它只验证因子尾部差异，没有验证合法标签，因此不足以验收整个数据加载器。

### B2 · 向量化指标：✅ 通过

120 组合成面板；整数并列秩、随机独立 NaN、截面索引不完全重合、常量/全缺失日、有效股数门槛 1/2/5/10、lag 1/2/9。逐日 pandas `corr(method='spearman')`（SciPy）/Pearson、逐日 MAD、原逐日 rank autocorr 作参考：

```text
IC comparisons=960；autocorr=360；MAD=120
max_abs_error: Pearson=4.44e-16；Spearman=1.11e-16；autocorr=2.22e-16；MAD=0
```

autocorr 参考显式将共同样本上常量向量判为 NaN：裸 pandas corr 在一个三值相等的浮点退化案例返回了伪 0，当前 `_row_corr` 的 non_const 防护反而正确。autocorr 保持原定义：先分别在完整截面排名，再在共同股票上做 Pearson；并非共同股票重排的另一种统计定义。已有函数签名未变，未发现向量化数值回归。建议 T01R 固化上述边界回归测试。

### B3 · 缓存：⚠️ 有问题

`core/evaluator.py:146–152` 内存键只有 `(expr, seg)`；区间日期、market、provider、MAD k、zscore 等依赖实例中的可变字典，未纳入键或冻结。独立复现：同一 ev 首次算 `$close` 后改 `zscore=False / winsorize=none`，再次命中仍等于旧结果，与新建 Evaluator 的结果不等。`core/data.py:182` 的磁盘键包含版本/表达式/日期/市场，**遗漏 provider URI 和数据快照身份**，切换数据源但沿用目录可复用错误结果。

内存不是无限增长：独立用假 provider 连续请求 1000 个不同表达式，最终 **len=128**，首键为 `fake_expr_872`（FIFO）。本机一个完整 Train Series 深度内存约 **4.803 MB**、Valid **1.794 MB**；128 个 Train 约 615 MB（深度计数可能重复计算共享索引）。60 因子门控算法代理峰值进程 RSS **1.64 GB**，没有 OOM。结论：有上界，但不是按字节限制，也不是 LRU；不能宣称“上千因子必撑爆”，应修缓存身份并记录长跑内存预算。

### B4 · 回测：⚠️ 有问题

新增 `codes`（`core/backtest.py:71–72`）来自**全回测区间实际信号的股票并集**，不是当前成分。独立历史清单：2020–2021 CSI300 并集 **397** 股，其中 **165** 股不在 2026-09-30 当前池；CSI500 并集 689，433 股不在当前池。按日信号仍由历史区间过滤。因此未发现本次 `codes` 改动引入“只保留当前成分”的幸存者偏差；Exchange 可加载并集用于持仓退出，不等于每天选股用全并集。若调用者提前只提供当前股票信号，本函数不能替调用者纠偏。

`exchange_kwargs:22–30` 仍传递 base 的 open_cost=.0005、close_cost=.0015、min_cost=5、limit_threshold=.095、deal_price=close。Qlib `backtest/exchange.py:178,273–291` 确实用 `$change` 判涨跌停。

**数据口径风险**：SH600519 的 2014-06-25 未复权 close 比为 **0.869536**，复权 close 比 **0.982796**，`$change=-0.130464`。Qlib 会将正常除权价格跳变当跌停。Valid 中 `abs($change)>=.095` 而 `abs(adj_close/prev_adj_close-1)<.095` 的股票日有 **66** 个（非全部已逐一归因于除权；不能直接称 66 个已确认误判）。这不是 `codes` 新引入的 bug，却是 T01 真实回测验收遗漏，正式净值必须修正或逐项解释。保留现有 .095 简化规则，修复除权口径；板块/ST 的精确涨跌停制度另作局限披露，不能声称已完整模拟。

本次反转 Valid 回测（暂定，不作正式结果）：超额年化 **0.054980**、IR **0.478666**、超额 MDD **-0.149250**、净年化 **0.166363**、Sharpe **0.708242**、MDD **-0.209510**、年化换手 **49.583084**、相对基准胜率 **0.519751**。481 日，2.63s。以上是 `compute_metrics` 的 Qlib 算术年化和 risk_analysis 口径，不是另算的 CAGR；年度换手单位为倍/年。

### B5 · 数据口径：⚠️ 关键结论通过，披露和 Prompt 待补

独立用 2000–2019 价格检查 SH600000、SH600519、SZ000001、SZ000002、SZ300750：首个有效 `$close` **均为 1.0**；首日分别包含 2000-01-04、2001-08-27、2018-06-11。`adjclose/close` 在各股上近似常数，样本 std 约 **1.14e-6–2.06e-5**（README 一概 `~1e-6` 略窄）。open/high/low/close 除 factor 恢复到分价精度；VWAP 非分价本来就正常。两个送转日复权与未复权比值明显不同，复权价格没有机械除权断崖；“平滑”不代表日收益为零。

结论：“裸 close 是首日为 1 的累计涨幅倍数”在样本中成立，准确措辞是**自数据首个有效日归一的复权价格倍数**，包含复权口径的作用，并非每只股票从上市前完整历史开始的名义价格倍数。open/high/low/vwap 与 close 使用同一缩放。金额恒等式：`amount/(vwap*volume)` 中位数约 **0.1000000015**，最大偏离 .1 约 **2.24e-8**。

该内部恒等式支持 volume 反向复权、amount 保留金额尺度的口径；没有原始 vendor 对照，不能把它当作所有上游处理细节的独立证明。`volume=raw_lots/factor`、amount 为千元的绝对单位与常见 bin 约定一致，但本地无原始成交量或来源清单，**仅凭内部恒等式不能独立唯一确定“手/股、千元/元”的单位**；README 应注明依据与未核实部分，不把代数恒等式当来源证明。

因子影响：

- 截面裸 close / open 等不能表达“低价股”；裸 volume 不能表达真实手数、流通股换手率或规模。
- `amount/close = .1*volume*(vwap/close)`，不是原始成交股数或换手率；跨股缩放失真。
- 不同价格的同日比值、收益率、区间 high-low 相对 close、相对滚动 volume 通常具有缩放不变性；amount 自身的相对变化可研究成交额。不要为了统一而对 amount 再除 factor。
- engineer 模板已有泛化“归一化”建议，但缺乏数据具体口径。必须补 `agents/engineer.py:11–25::dsl_spec_text` 及 researcher/critic/engineer；diagnostician 模板和修复规则由 P4 补充。数据事实应放受保护的 DSL 说明，避免元层修改 Prompt 后失去口径提醒。

### B6 · K8：⚠️ 阈值失配已确认，建议冻结为 .02 / .10

以下均只来自 Factor-Train/Valid，当前截断标签下的复测，修复后须重算；日频 IR **未年化**。

| 因子 | Train RankIC | Train RankICIR | Valid RankIC | Valid RankICIR | Valid Pearson ICIR | 与 5 因子库最大相关 |
|---|---:|---:|---:|---:|---:|---:|
| 5 日反转 | .0428 | .2250 | .0216 | .1183 | .0370 | .4388 |
| 20 日低波 | .0155 | .0693 | .0152 | .0672 | -.0619 | .9154 |
| 异常放量 | .0157 | .0998 | .0121 | .0822 | -.0048 | .7313 |
| close 相对 vwap | -.0325 | -.1988 | -.0144 | -.0905 | -.0697 | .0954 |

`admission.py:21–26` 实际读取的是 **rank_icir_valid**，不是 Pearson `icir_valid`；常量名 `MIN_ABS_ICIR_VALID` 容易误读。原阈值 `.02/.15`：四个全被拒，唯一过 RankIC=.02 的反转也被 IR 拒绝。建议 **保留 |RankIC_valid|≥.02，日频 |RankICIR_valid|≥.10**；Train/Valid 符号一致、相关≤.7、复杂度与内核因果/容量硬边界均保留。按本组数据，四因子中 1/4 达初始政策门槛（不是预测整个 LLM 搜索的入库率），比全拒更有启动性，又未把弱低波/量比全放进来。

这只是开发期预设，不是统计显著性结论。四个经典因子不足以估计全搜索通过率；T02 观察通过/拒绝原因，不能每三轮就为凑入库调阈值。正式 E1/B2 前一起冻结 v0、口径和政策，绝不依据 Meta/Test 调参。`.10*sqrt(252)≈1.59` 仅作量级换算，日 IC 自相关使其不等于独立样本显著性。K8 的“待观察”应更新为“量级问题已确认，推荐待实施”。

### B7 · 合成、Alpha158 与接口：⚠️ 有问题

- `train_lgbm` 函数签名与返回 booster 未变，新增 `subsample_freq=1` 使配置的 subsample=.8 真正生效；本机 sanity best_iteration=13，训练 .82s，Valid RankIC=.0164 / RankICIR=.1315。有效，但与旧默认 bagging_freq=0 的统计行为不同，应明确记录。
- MetaScorer 的 `.score(exprs)->(Series,float)` 签名未变，本次没有人为查看其 Meta 数值；测试验证结构的方式违纪，不能以此代替真正外层门控验收。耗时代理不是真实 Meta 门控验收。
- Alpha158 脚本使用 Qlib 0.9.7 Handler/DatasetH/LGBModel + MLflow context，修改签名与配置传入兼容。现存 `pred_factor_valid.parquet` **144300 行**，`report_factor_valid.csv` 及两个 MLflow runName 都是 `factor_valid`，命令参数都为 `--eval-segment factor_valid`。本次未重新训练该脚本（不在本轮明确列出的运行脚本内），只查实现与历史工件；不声称本轮亲跑 Alpha158。
- Alpha158 默认自己的相同 2 日标签，经原生右扩展保留尾部；Evaluator 的相同标签却丢尾两日，当前比较的样本口径不一致。修复后要断言同一标签有效掩码、切分、成本。
- **权限破口**：`scripts/01_baseline_alpha158.py:23` 默认 meta_valid，29–32 可创建 GATE/FINAL，41–48 Handler 绕过 DataAccess；68–71 可以保存受限预测与完整回测表现，无 freeze 或一次性锁。该风险在基线提交已有，但 T01 新增 factor_valid 路径时没有收口。README:63/HANDOFF 的提前跑 Meta 基线命令必须撤下。当前纪律下，开发脚本应仅接受 factor_valid；受限基线放到正式门控/冻结后的统一授权入口。

## C · 工程与纪律

| 检查 | 结论 | 证据 |
|---|---|---|
| 测试实际结果 | ⚠️ 有问题 | 83 passed；安全 qlib 3 passed；真实 Meta 测试应改成合成/假 provider 契约测试，之后才能恢复原样全套命令 |
| 内核清单 | ✅ 通过 | 独立 verify 返回 []，不需本轮重建（本轮没改内核） |
| 接口同步 | ⚠️ 有问题 | T01 未改公共签名/schemas，所以未触发“签名改动同步”的形式义务；HANDOFF 有数据/性能决策。但 architecture 没描述标签缓冲分离、缓存身份、ICIR 的日频语义；旧 schema 摘录还遗漏 rank_icir_valid（源码已有，不是 T01 新增）。T01R 同步语义，P1 汇总阈值决策 |
| README data disclosure | ⚠️ 有问题 | 日历/成分/缺失/价格归一可复核；bin mtime=2026-10-04，只能证明文件时间戳，根目录无来源 sidecar，不能证明上游 release/生成日期。00 脚本没检验首日归一、多股全部价格字段、volume 原始单位、SH000905 全期覆盖，不能说披露所有结论均由此脚本证明 |
| 新依赖/环境说明 | ✅ 通过（本机） | requirements:7 有 pyarrow 范围；README:47 写 Python3.11/libomp；HANDOFF 记录 MLflow。未做全新机器安装复现，不把本机成功当作可移植性已验证；Arrow 上界的理由尚无独立验证 |
| 大文件/密钥/缓存跟踪 | ✅ 通过 | 初始 git status 为空；所有跟踪文件均 <1MB；敏感文件名只找到 `.env.example`；venv、数据、缓存、.env 均被忽略，未读取/输出 .env 值；所读 diff 中未发现新增真实密钥 |
| 零 LLM 预算 | ✅ 通过（可见证据） | runs/LEDGER.jsonl 不存在，REGISTRY 仅空校准占位，无 LLM cache/真实调用轨迹；本轮未调用 LLM。不能据此证明仓库以外无付费行为 |
| 信息隔离 | ❌ 不通过（计算层面） | smoke test:102 真实 scorer.score；composite:77–79 计算 Meta；两个已有缓存 datetime 元数据为 2022-01-11..2023-12-29、143700 行，mtime 在 11/15 08:06 UTC，早于本审查。未读缓存因子/标签值。测试没有打印这些指标；未发现具名 meta/final 成绩文件。执行 agent 自述“未计算”须更正 |

## D · 性能与可行性

| 测量口径 | 结果 |
|---|---:|
| sanity “cold”（先预热库和标签，不含 Qlib 初始化） | 3.96 / 4.10 / 4.16 / 4.30 s |
| 每次新建 Evaluator 的磁盘命中 | .46–.47 s |
| 相同 Evaluator 内存命中 | .32–.33 s |
| **独立进程 + 空目录 + 5 库 + 标签 + 第一个因子（含 Qlib 初始化，不含 Python 导入）** | **12.261 s** |
| 上述进程第二次 evaluate | **.374 s** |
| MetaScorer 算法的 INNER 代理，4/20/60 因子，空组合缓存 | 4.16 / 14.49 / 41.84 s |
| 同一代理的磁盘命中 | .65 / 3.02 / 9.00 s |
| 该代理进程 RSS 峰值 | 1.640 GB |

代理实际加载 Train/Valid，score 内部目标名虽为 meta_valid，但被假 DataAccess 映射到 Valid；既不访问 Meta 原始值，也不产生 Meta 表现。这用于计时，不能替代真实门控正确性测试。sanity 的“cold≈4s”描述需加上预热条件，不能直接当端到端冷启动。

12×2×5=120 内层轮，评估约 **120–240** 因子；还含约 12 次补丁 mock 冒烟（可再有 12–24 次评估）、最多 **360** 次诊断工具调用、**24** 次库打分。按实测新因子 4.3s，加库增长冗余相关开销；门控按 60 因子 42s 作保守代理；诊断按每次约 5s 作**未实测假设**，CPU/IO 合计暂留 **1–2 小时**。若诊断反复重建上下文、每次全量重读可更慢，T03 必须测量，T01R/P1 集成要记录实际调用次数。不能把单因子秒数直接乘 240 就宣布整夜必完成。

LLM 仍是最大不确定项。设计约 103 调用/代，共 **1236 次**；取数据工具开销 1.5h：

| 实际平均调用耗时（含重试） | LLM 时间 | 总时间估算 |
|---|---:|---:|
| 10s | 3.43h | 4.93h |
| 20s | 6.87h | 8.37h |
| 30s | 10.30h | 11.80h |

结论：**计算链路可行，整场 10h 有条件可行，尚未证实**。按 1236 次与 1.5h 余量，平均调用需约≤24.8s；若实际更多调用/重试，界限更低。T02 校准必须同时记录平均/p95 耗时及每轮次数，而非只测 token 单价。

具体提速次序：①复用 Evaluator/工具上下文，缓存 label/preprocess/逐日 IC，修正缓存身份；②门控按单表达式缓存 Train/目标值和 Train 权重，避免每个新库 hash 都全量计算；③预热静态字段/参考库，限制缓存字节并记录 RSS；④若真实测算仍>10h，先优化重复工作，再事前统一降低 R（如 5→4）并同步等预算/消融设计，禁止事后只缩短成绩差的一方。不要为了速度去掉隔离、因果或哈希校验。

## 问题清单

| ID | 严重度 | 位置 | 描述 / 建议 | 指派 |
|---|---|---|---|---|
| R01-01 | **Blocker** | core/data.py:115,191,200 | 合法标签尾部被截；分离因子能力与可信标签缓冲，断言底层读取上限，升级缓存 | T01R / P2 |
| R01-02 | **Blocker** | tests/test_qlib_smoke.py:89–107 | “结构测试”计算真实 Meta；改为假 provider/合成契约，保留真实 INNER 测试 | T01R / P2 |
| R01-03 | **Blocker** | scripts/01_baseline_alpha158.py:23–71；README:63 | 默认 Meta 与未冻结 Final 绕过隔离；开发 CLI 仅允许 Valid，清理提前跑 Meta 的文档 | T01R / P2 |
| R01-04 | **Major** | genomes/v0/policies/admission.py:8–26 | .15 与日频 RankICIR 不匹配；建议 .02/.10，明确 rank 命名，预登记冻结 | T02 / P3 |
| R01-05 | **Major** | agents/engineer.py:11–25；v0 prompts | 字段复权/单位事实缺失；补不可变 DSL 数据契约与角色提示，禁误读低价股、amount/close | T02 / P3；诊断部分 T03 / P4 |
| R01-06 | **Major** | core/backtest.py:22–30；Qlib exchange:289 | 未复权 change 把除权误判跌停；保持配置阈值和费用，验证除权/真实涨跌停案例后重跑 Valid | T01R / P2 |
| R01-07 | **Major** | core/evaluator.py:147；core/data.py:182 | 内存可变配置、磁盘源身份遗漏；冻结配置或完整 fingerprint、数据快照身份，做反例回归 | T01R / P2 |
| R01-08 | **Major** | README:85–91；scripts/00_check_data.py:43–73 | 来源/单位证明与复现不完整；区分实证、推断、未知，补固定快照获取信息和 hash | T01R / P2；人类提供原始来源/共享位置 |
| R01-09 | Minor | docs/design/02_architecture.md §2/§6 | schema 摘录和 ICIR/样本/缓存语义滞后；公共签名当前未变，修复时补全 | T01R / P2；P1 串行集成 |
| R01-10 | Minor | scripts/dev_eval_sanity.py:92–106；Evaluator cache | 冷计时排除了预热；128 项 FIFO 无字节上限；补端到端计时/内存披露 | T01R / P2 |

Blocker 必须先清零再接真实付费内层；Major 本周完成再冻结实验基线。

## 进度与下一批并行任务

**判断：实现进度超前三周计划的 W1 部分工作，但可信验收未完成；M1（11/22）仍可按期，当前不能视为已达成。** 11/16 尚处 W1 首日，有修复余量。建议 11/17 前 T01R 通过、11/18–19 T02/T03 完成真实验证、11/20 P1/P2 集成，11/21–22 M1 复查。若 11/18 仍无 Key 或 Blocker 未清，M1 转为风险状态。

| 任务 | 负责人 | 写入边界摘要 | 并行/依赖 | 耗时 | LLM 上限 | 人类前置 |
|---|---|---|---|---|---:|---|
| [T01R](../tasks/T01R_eval_isolation_repairs.md) | P2（P1验收） | 指定 core 数据/评估/回测；00/01/sanity；指定测试；README/data README/architecture | 立即开始；提供可信 forward-return 接口供 P4 接入 | 1–1.5 人日 | 0 元 | 原始数据来源/固定快照分享信息；不影响先修代码 |
| [T02](../tasks/T02_real_inner_and_calibration.md) | P3 | llm/budget、非诊断 Agent、3 个角色 Prompt、admission/search、base LLM 单价、02/calibrate；独占实验登记 | 可并行做离线修复和官方价格核对；真实付费运行依赖 T01R 与 Key | .75–1 人日 | **≤1 元，dev 子限额** | 本机 .env 填 Key/模型/endpoint，勿发聊天 |
| [T03](../tasks/T03_real_tools_and_macro.md) | P4 | tools、diagnostician、其 Prompt/repair；fetch_macro、指定工具测试、自己的工具文档 | 可并行做宏观映射与离线测试；真实标签边界验收依赖 T01R | 1–1.5 人日 | 0 元 | 可访问免费宏观数据源；失败时需提供真实下载件，不能造数 |

三个任务的文件清单以各自提示词为准，不允许重叠。**共享文件串行规则**：实现并行阶段不争写 HANDOFF、MANIFEST；各写 `docs/handoff/results/<任务>_result.md`。暂停其它写入后，由 P1 在同一集成窗口统一更新 HANDOFF/决策（包括 .02/.10）和 architecture 补充、运行 build_manifest 与全测试；此步骤是三任务的共同完成条件，不能省略 AGENTS 的交接与清单要求，也不能各自写完就宣称总验收结束。architecture 的实际编辑者为 T01R，T02/T03 通过各自结果文件提出所需说明，由 T01R/P1 串行合入；最终清单/HANDOFF 只有 P1 写。

**P1 紧随其后的集成验收（T04，暂不另开并行写任务）**：T01R/T02/T03 合入后，先真实数据+mock 内层与组合经理，把结构化 PortfolioOrder 真正接回测，输出 Valid 净值并与同口径 B1 比较；再按设计的正式门控路径做 1–2 代、R=1 的真实数据+mock 外层冒烟，开 manifest，Meta 日序列只供 gate 内部，终端/档案仅允许设计的标量门控结果。不能用空库早退来冒充门控已工作；用预先固定、仅 Train/Valid 选定的非空库或可控候选，完整记录 score/gate 调用。0 元，约 .5 人日。这个后续门控实验不在本次只读审查中执行，不授权提前查询或调参 Meta/Test。

80–90 档的关键证据链：真实多轮红蓝修订记录 + ReAct 工具调用/真实宏观缓存 + 金融合理性案例 + 组合指令接净值。90+ 的关键证据是自动诊断后实际修改并复评因子，以及版本补丁/失败代/门控记录；不能只凭“有类、有测试”判定完成。P5 本周先整理结果证据模板和案例筛选，不等待主实验结束。

## 建议的提交

当前 T01 已在 aaac37e，**不要重新提交它或改写历史**。本次只建议提交审查文档；实际未执行以下命令：

```bash
git add docs/handoff/reviews/R01_T01_review.md docs/handoff/tasks/T01R_eval_isolation_repairs.md docs/handoff/tasks/T02_real_inner_and_calibration.md docs/handoff/tasks/T03_real_tools_and_macro.md docs/handoff/HANDOFF.md
git diff --cached --stat
git commit -m "docs: review T01 evidence and schedule isolation repairs and W1 validation"
```

T01R 后续建议 message：`fix: separate label embargo buffers and close evaluation isolation bypasses`。由实现任务提交具体修复文件，复审后再提交；不要 `git add .`，不强制加入数据/缓存/.env。预算本轮 0 元，47.5 元分账上限与 2.5 元预留均未改变。


## 结束前发现的并行工作区变更

15:23（Asia/Shanghai）最后检查发现 `.env.example` 第2行 `DEEPSEEK_API_KEY` 字段发生外部修改（mtime 2026-11-16 07:23:08 UTC）；本审查未写该文件、未显示字段值，也未覆盖或暂存这项变更。因此 C 项“初始工作区干净/未纳入密钥”的结论针对初始跟踪内容和本审查写入，不应被理解为结束时可盲目提交全部差异。`.env.example` 是受跟踪模板，若填了真实 Key，应由人类移至被忽略的 `.env` 并恢复模板占位。上面的精确 git add 只包含5份审查/交接文档，避免纳入该变更；不要 git add .。这不属于T01历史改动的审查发现，未归责于P2。
