# T03 · 宏观数据源、字段语义、发布时滞与离线缓存审计说明

- **任务编号**: T03 (`docs/handoff/tasks/T03_real_tools_and_macro.md`)
- **负责人**: P4（诊断师、ReAct 工具箱与外部宏观数据）
- **核验与拉取时间**: `2026-11-16T21:56:43+08:00`
- **环境版本**: Python `3.11`, `akshare==1.20.63`, `pandas==2.3.2`
- **LLM API 费用**: `0.00` 元（0 调用）

---

## 1. 核心核查发现（代码骨架勘误与语义修正）

在核对本机安装的 `akshare==1.20.63` 源码（`akshare/macro/macro_china.py` 与 `akshare/registry.py`）及上游数据源时，发现并修复了原始骨架中的 **3 项关键问题**：

1. **`TSF_YOY` 严重语义误标（流量增量水平值 $\neq$ 存量同比增速）**：
   - 原 `scripts/fetch_macro.py` 将 `TSF_YOY` 映射至 `"社会融资规模增量"`。经核查，上游商务部商务数据中心（源自中国人民银行月度统计）接口返回的是**当月社会融资规模增量（流量水平值，单位：人民币亿元）**，例如 `2020-10 = 13,929`（亿元）、`2021-01 = 51,884`（亿元，典型一月信贷开门红季节性脉冲），**绝非社会融资规模存量同比增长率（%）**。
   - 同时核查 `akshare==1.20.63` 全部 79 个 `macro_china_*` 接口及 `akshare/macro/*.py` 源码，确认当前免费 AkShare 库中不存在官方“社会融资规模存量同比”序列接口。
   - **修正措施**：禁止将增量水平值误标为 `YoY`。正式将该序列更名为 **`TSF_INC`**（Total Social Financing Monthly Increment，单位：`100m_CNY` / 亿元），同步更新 `alphagodel/tools/macro_tools.py` 的 `SERIES = ("PMI", "M2_YOY", "TSF_INC", "CPI_YOY")`、工具说明、`genomes/v0/prompts/diagnostician.md` 及单元测试；若调用方误传旧名 `"TSF_YOY"`，`macro_ic_link` 返回显式错误说明并提示改用 `"TSF_INC"`。
2. **AkShare `1.20.42+` 接口重命名兼容**：
   - 自 `akshare 1.20.42` 起，原 `macro_china_money_supply` 重命名为 `macro_china_money_supply_em`，原 `macro_china_shrzgm` 重命名为 `macro_china_social_financing`。`scripts/fetch_macro.py` 已更新为新函数名并保留旧名回退兼容。
3. **紧凑月份格式 `"YYYYMM"` 解析修复**：
   - `macro_china_social_financing` 返回的 `"月份"` 列格式为 6 位数字字符串（如 `"202012"`）。原 `parse_month` 直接调用 `pd.to_datetime("202012", errors="coerce")` 在 `pandas 2.3` 下全部返回 `NaT`，会导致写出 0 行空 CSV。已重构 `parse_month` 精确解析 `"YYYY年MM月份"`、`"YYYYMM"`、`"YYYY-MM"`、`"YYYY.MM"` 等格式并统一归一化为月初日期 `"YYYY-MM-01"`，且在落盘前执行非空、去重、单调递增、有限数值与区间覆盖硬校验（原子替换写入，任何序列失败均返回非零退出码且绝不产生空 CSV）。

---

## 2. 四项宏观指标映射、单位、覆盖与校验表

| 序列标识 | AkShare 1.20.63 函数 | 日期列 / 原始格式 | 取值列 | 经济含义 | 单位 | 原始发布机构 / 数据网关 | 常规公布时间 | 保守整月滞后 | 总行数 / 起止月份 | 2012–2021 覆盖 |
|---|---|---|---|---|---|---|---|---|---|---|
| `PMI` | `macro_china_pmi` | `月份` (`YYYY年MM月份`) | `制造业-指数` | 中国制造业采购经理指数（扩散指数，50 为荣枯线） | `index`（无量纲，%） | 国家统计局服务业调查中心 & 中物联（东方财富 `cjsj/pmi.html`） | 统计月 $M$ 月底（通常最后一日 09:30） | **`+1` 个月**（$M+1$ 月初已公布） | 226 行 (`2008-01`..`2026-10`) | **120 / 120 月**（无缺失） |
| `M2_YOY` | `macro_china_money_supply_em` | `月份` (`YYYY年MM月份`) | `货币和准货币(M2)-同比增长` | 广义货币（M2）月末余额同比增长率 | `%`（百分点） | 中国人民银行（东方财富 `cjsj/hbgyl.html`） | 次月 $M+1$ 月 10–15 日（春节偶至 20 日） | **`+2` 个月**（防止 $M+1$ 上半月前视） | 226 行 (`2008-01`..`2026-10`) | **120 / 120 月**（无缺失） |
| `CPI_YOY` | `macro_china_cpi` | `月份` (`YYYY年MM月份`) | `全国-同比增长` | 全国居民消费价格指数（CPI）当月同比增长率 | `%`（百分点） | 国家统计局（东方财富 `cjsj/cpi.html`） | 次月 $M+1$ 月 9–15 日 09:30 | **`+2` 个月**（防止 $M+1$ 上旬前视） | 226 行 (`2008-01`..`2026-10`) | **120 / 120 月**（无缺失） |
| `TSF_INC` | `macro_china_social_financing` | `月份` (`YYYYMM`) | `社会融资规模增量` | 社会融资规模**当月增量**（流量水平，非存量同比） | `100m_CNY`（亿元） | 中国人民银行（商务部数据中心 `gnmy/shrzgm.shtml`） | 次月 $M+1$ 月 10–15 日 | **`+2` 个月**（防止 $M+1$ 上半月前视） | 136 行 (`2015-01`..`2026-04`) | **84 / 120 月**（`2015-01..2021-12` 连续无缺；上游不含 2012–2014） |

### 2.1 上游接口地址记录
- `PMI`: 页面 `https://data.eastmoney.com/cjsj/pmi.html` · API `https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_PMI`
- `M2_YOY`: 页面 `https://data.eastmoney.com/cjsj/hbgyl.html` · API `https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_CURRENCY_SUPPLY`
- `CPI_YOY`: 页面 `https://data.eastmoney.com/cjsj/cpi.html` · API `https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_ECONOMY_CPI`
- `TSF_INC`: 页面 `https://data.mofcom.gov.cn/gnmy/shrzgm.shtml` · API `https://data.mofcom.gov.cn/datamofcom/front/gnmy/shrzgmQuery`

---

## 3. 离线缓存文件指纹（SHA-256）与样本行核验

所有缓存文件位于 `data/macro/`（CSV 默认由 `.gitignore` 忽略不入库，元数据清单保存在 `data/macro/macro_manifest.json`），字段统一为 `date,value,available_month,unit`（完全兼容只读 `date,value` 的调用方）：

| 文件路径 | 字节数 | SHA-256 完整哈希 |
|---|---:|---|
| `data/macro/PMI.csv` | 6,812 B | `161e086841cb407f3827e571fe4267693dd002d8e9da90bca741ba1b75dcbfb0` |
| `data/macro/M2_YOY.csv` | 5,881 B | `6b0380d6a9033e1c2133074c14a87a5bcc7e8b724af7a00e0a3285200148a07f` |
| `data/macro/CPI_YOY.csv` | 5,881 B | `8b84a64b22e1a8eee217e49ef68adc9054b37eec2f8d5e52e7d5e4863be42263` |
| `data/macro/TSF_INC.csv` | 4,636 B | `0dfa56afcb91b1040eb7884f00c2e73fce420d29c0ab09d23e320765e8b8ec2a` |

### 3.1 2020Q4–2021Q1（Factor-Valid 区间内）真实样本行摘录

```text
# PMI.csv (lag = +1M)
2020-10-01,51.4,2020-11,index
2020-11-01,52.1,2020-12,index
2020-12-01,51.9,2021-01,index
2021-01-01,51.3,2021-02,index

# M2_YOY.csv (lag = +2M)
2020-10-01,10.5,2020-12,%
2020-11-01,10.7,2021-01,%
2020-12-01,10.1,2021-02,%
2021-01-01,9.4,2021-03,%

# CPI_YOY.csv (lag = +2M)
2020-10-01,0.5,2020-12,%
2020-11-01,-0.5,2021-01,%
2020-12-01,0.2,2021-02,%
2021-01-01,-0.3,2021-03,%

# TSF_INC.csv (lag = +2M, unit = 亿元)
2020-10-01,13929,2020-12,100m_CNY
2020-11-01,21355,2021-01,100m_CNY
2020-12-01,17192,2021-02,100m_CNY
2021-01-01,51884,2021-03,100m_CNY
```

---

## 4. 发布时间对齐、无 Vintage 修订局限与认知边界披露

1. **为什么不能对所有指标一刀切用 `月份 + 1`**：
   - 国家统计局于每月最后一日（如 10 月 31 日 09:30）发布当月 `PMI`，因此在整个 `M+1` 月（如 11 月首个交易日起）该读数已公开，`PMI` 采用 **`M + 1`** 整月对齐不会把未公布数据用于当月。
   - 相反，`CPI_YOY`、`M2_YOY` 与 `TSF_INC` 均在**次月中旬（`M+1` 月 9–15 日，春节月份偶延至 20 日左右）**才发布。若简单按 `M + 1` 映射至整个 `M+1` 月，则在 `M+1` 月前两周（约 7–12 个交易日）实际上使用了当时尚未公布的未来宏观读数。由于上游免费接口仅返回统计月份而无精确历史公布日时间戳，本实现统一对 `M2_YOY`、`CPI_YOY`、`TSF_INC` 采用 **`M + 2` 保守整月滞后**（例如 10 月社融/M2/CPI 在 11 月中旬公布后，自 12 月初起才作为整月已知状态参与对齐），确保任何交易月绝不使用当月尚未公布的数据。
   - 在 `2012-01 .. 2021-12`（Factor-Train + Factor-Valid 共 120 个月）上：`PMI`、`M2_YOY`、`CPI_YOY` 因历史始于 `2008-01`，对齐后重叠有效月数仍为完整的 **120 个月**；`TSF_INC` 因始于 `2015-01`，`+2M` 对齐后有效月为 `2015-03 .. 2021-12` 共 **82 个月**（远超 `>= 24` 个月门槛）。`2022-01` 之后的缓存行在 `macro_ic_link` 中通过 `m.reindex(ic_m.index)` 严格裁剪在 `Factor-Train/Valid` 内，绝不触碰 `Meta-Valid` 或 `Final-Test`。
2. **无历史 Vintage 快照的局限披露**：
   - 东方财富与商务部公开接口返回的是最新统计口径序列（例如央行历史上曾将地方政府专项债、国债等纳入社融口径，并对历史可比口径做过修订；M2 亦历经过口径调整），**不包含当时时点首次发布的未修订初值（Real-Time Vintage PIT）**。不得从最新序列倒推声称完全复原了历史发布瞬间的初值。
3. **事后诊断描述 vs 可交易条件因果的严格区分**：
   - `macro_ic_link` 输出的月度 RankIC 相关性及基于 Train+Valid 样本中位数的高/低宏观分组均值（`ic_when_macro_high` / `ic_when_macro_low`）属于**样本内事后描述性诊断统计**，一方面存在样本全期中位数事后划分，另一方面月度相关性不构成宏观因果证明（如 `TSF_INC` 还带有强一月季节性）。
   - 更重要的是，Qlib 因子 DSL 仅开放个股日频量价字段（`$open/$high/$low/$close/$volume/$amount/$vwap`），宏观序列并非 DSL 字段。已在 `diagnostician.py` 内核护栏、`genomes/v0/prompts/diagnostician.md` 和 `genomes/v0/policies/repair_policy.py` 中双重约束：诊断师不得将宏观相关性写成可交易条件因果结论，修复建议必须转化为个股可观测状态代理（如滚动收益波动率或成交额比率）。

---

## 5. 离线复现与断网验证方式

```bash
# 1. 在无网络环境校验本地 CSV schema、区间覆盖与 SHA-256 清单一致性（0 网络、0 LLM）
.venv/bin/python scripts/fetch_macro.py --verify-only

# 2. 运行包含 socket 禁网拦截的宏观缓存与时滞对齐单测
.venv/bin/python -m pytest tests/test_macro_cache.py -q

# 3. 如未来需在联网环境重新拉取更新缓存
.venv/bin/python scripts/fetch_macro.py
```
