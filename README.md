# AlphaGodel

**基于 Qlib 的量化因子发现与组合研究多智能体框架**

AlphaGodel 把受控递归自我改进（Controlled Recursive Self-Improvement，RSI）用于因子研究。内层智能体提出可证伪的经济假设，编写表达式并诊断失效原因。外层 Meta-Agent 根据失败记录，每代只修改一个研究策略或提示词槽位。候选版本与现任版本从同一起点出发，接受同一套受保护的评估规则。

[离线运行](#离线运行) · [双层架构](#双层架构) · [组合与边际增益](#组合与边际增益) · [接入自有环境](#接入自有环境) · [目录结构](#目录结构)

## 离线运行

建议在 Linux 或 macOS 上使用 Python 3.11。从仓库根目录创建虚拟环境并安装依赖。LightGBM 需要 OpenMP 运行库，macOS 上可通过 `brew install libomp` 安装。

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

安装后，以下命令无需密钥、网络或本地行情。`--mock` 使用确定性的模型替身，`--synthetic` 使用合成行情和评估组件。运行外层循环时请同时传入这两个选项。

```bash
# 正向极性与分隔符补丁
python scripts/03_run_rsi.py --config configs/exp/main_rsi_v2.yaml \
  --mock --synthetic --generations 2 --run-name demo_canonical

# 机制均衡与低换手护栏
python scripts/03_run_rsi.py --config configs/exp/main_rsi_v3.yaml \
  --mock --synthetic --generations 2 --run-name demo_turnover

# 独立演示基准、因子组合及增量比较，向标准输出写入 JSON
python scripts/eval_ours_plus_valid.py --synthetic
```

先查看 `runs/demo_turnover/run_metrics.json` 中的 `status`、`generations_completed` 和 `manifest_enforced`。再通过 `trace.jsonl` 追踪某轮诊断与修复，在 `lineage.mmd` 中查看版本谱系。再次运行请换用新的 `--run-name`。中断后可为原命令追加 `--resume`，从最近一次完整检查点继续。

**合成示例只验证流程。** 增量演示使用模拟特征和人为注入的信号，不能用来判断因子收益或实际成交表现。

## 双层架构

```mermaid
flowchart TB
    Seed["种子基因组 · 9 个可演化槽位"] --> Champ["现任版本"]
    subgraph Inner["内层 · 因子研究"]
        Plan["机制均衡规划"] --> Debate["蓝方提出假设 · 红方质询"]
        Debate --> Eng["因子工程师 · AST 极性对齐"]
        Eng --> Eval["DSL 静态检查 · 动态因果检验"]
        Eval --> Diag["ReAct 金融诊断"]
        Diag --> Admit{"满足准入规则？"}
        Admit -->|可修复| Eng
        Admit -->|结束本轮| Curate["更新因子库与研究手册"]
    end
    Champ --> Plan
    Curate --> Stats["现任版本的研究统计"]
    subgraph Outer["外层 · 受控递归"]
        Stats --> Meta["Meta-Agent · 选择槽位与提出补丁"]
        Meta --> Check["五阶段校验与蜜罐审计"]
        Check --> Candidate["候选版本 · 从同一快照重跑内层"]
        Candidate --> Gate{"MetaScorer · 配对门控"}
        Gate -->|通过| Keep["采纳候选版本"]
        Gate -->|拒绝| Stay["保留现任版本"]
        Keep --> Review["元槽位延迟复核与回滚"]
    end
    Curate -->|现任组合| Gate
    Stay --> Champ
    Review --> Champ
    Kernel["受保护内核 · SHA-256 完整性预检"] -.-> Eval
    Kernel -.-> Check
    Kernel -.-> Gate
    Gate --> Library["胜方因子库"] --> Order["PortfolioOrder · 组合回测"]
    Library --> Plus["Alpha158 与 Ours+ 边际增益"]
```

### 可修改的范围

运行时，Meta-Agent 只能替换基因组中的一个完整槽位。四份角色提示词控制研究、质询、工程和诊断，三份策略控制搜索、准入和修复，两个元槽位分别控制反思提示词与槽位选择。

| 种子 | 配置 | 研究侧重点 |
| --- | --- | --- |
| [`v0`](genomes/v0) | [`main_rsi.yaml`](configs/exp/main_rsi.yaml) | 基线策略，使用纯 JSON 补丁 |
| [`v1_canonical`](genomes/v1_canonical) | [`main_rsi_v2.yaml`](configs/exp/main_rsi_v2.yaml) | 统一正向选股极性，支持原文分隔符补丁 |
| [`v2_low_turnover`](genomes/v2_low_turnover) | [`main_rsi_v3.yaml`](configs/exp/main_rsi_v3.yaml) | 推荐起点，兼顾机制覆盖、低换手与纯多头选股 |

[`MANIFEST.sha256.json`](alphagodel/core/MANIFEST.sha256.json) 记录受保护模块的 SHA-256 摘要。默认启动流程在创建模型客户端和运行现任版本前校验清单，发现文件新增、缺失或变化即中止。候选版本在进入门控前还会复核完整性。

### 内层如何筛选和修复因子

1. **规划与辩论。** 推荐种子优先探索库中较少出现的机制，包括风险补偿、流动性、微观结构、信息扩散与行为偏差。蓝方形成因子卡，红方质询前视风险、经济逻辑和冗余。
2. **编译与验证。** 工程师把假设写成 Qlib DSL。若反转信号已写为 `-1 * (...)` 且原预期为负，内核通过纯 AST 检查将预期对齐到 `+1`，避免双重否定。修复前后若顶层符号改变，预期符号同步调整。这个过程不读取收益。静态检查约束字段、算子、窗口和前视引用，动态检验比较截断与延长样本后同一历史区间的因子值。
3. **诊断与修复。** ReAct 工具箱检查分年和滚动 RankIC、持有期曲线、市场状态、流动性分层、拥挤度、换手成本与宏观关联。修复候选优先比较能否入库，再比较方向一致性、RankIC 与 RankICIR。策展人把经验写入研究手册，供后续轮次使用。
4. **执行准入。** 低换手种子要求 `autocorr_1d >= 0.50`、`max_corr_lib <= 0.65`。基因组策略通过后，内核继续检查因果性、相关性、库容量和指标有效性。

### 外层如何接受或回滚修改

- **生成补丁。** `llm.role_max_tokens` 按角色设置输出 Token 预算。Meta-Agent 可返回含 `new_content` 的纯 JSON，也可在 JSON 元数据头后用 `<<<SLOT_BEGIN>>>` 与 `<<<SLOT_END>>>` 包住原文。解析器取最外层分隔符，保留元提示词内部的标记示例，支持递归编辑。
- **五阶段校验。** 依次检查槽位白名单、蜜罐与越界引用、策略 AST 与接口契约、离线模拟运行、内核清单。无效补丁会被归档，现任版本本代的研究成果仍可保留。
- **配对比较。** 两个版本共享初始因子库、研究手册快照和规划种子。真实数据路径中，`MetaScorer` 对空库返回与有效交易日对齐的全零 RankIC 序列，使首个非空候选也能参与配对。门控对逐日 RankIC 差计算 Newey–West 修正的 t 统计量。在第 $k$ 次试验时，统计量必须超过以下默认阈值。

$$
\tau_k = \max(1.65, \sqrt{2 \ln k}).
$$

- **换手与回滚。** 当现任换手代理为正时，门控还限制候选的相对换手增幅。代理量为 `max(0, 1 - autocorr_1d)`。元槽位按配置周期开放，系统在后续若干次普通修改后复核元生产力，即接受率乘以窗口内 `max(0, ΔRankIC)` 的平均值。若未提高，只恢复相应元槽位，保留其间的其他改进。

## 组合与边际增益

四段时间切分由 [`configs/base.yaml`](configs/base.yaml) 定义。相邻区间保留交易日隔离期，前瞻标签只能使用允许的缓冲区。

| 时间段 | 用途 |
| --- | --- |
| Factor-Train | 拟合合成权重和模型 |
| Factor-Valid | 诊断与准入、模型早停、验证组合 |
| Meta-Valid | 外层配对门控和独立的增量比较。内层智能体不能读取这里的日序列 |
| Final-Test | 冻结研究方案后供独立锁箱流程使用，离线演练与增量比较均不使用 |

[`top_k_long_excess`](alphagodel/core/evaluator.py) 逐日计算得分最高的 K 只股票的等权前瞻收益，减去当日有效股票池的等权收益。该指标衡量纯多头选股能力。组合回测另行处理交易成本与持仓约束，[`run_valid_portfolio.py`](scripts/run_valid_portfolio.py) 通过结构化 `PortfolioOrder` 指定因子、合成方法、持仓数、调出数和单股权重上限。空库对应现金组合。

[`eval_ours_plus_valid.py`](scripts/eval_ours_plus_valid.py) 在相同的验证区间比较 Alpha158 基准、仅用发现因子的独立策略，以及把发现因子加入 Alpha158 的 **Ours+**。读取 `methods` 下各组合的 `ours_plus.segments`，其中 `marginal_vs_b1` 给出相对基准的 RankIC、Top-K 超额增量及配对统计量。空库明确标记为与基准相同。

## 接入自有环境

### 本地 Qlib 数据

将 Qlib 日频数据放在 `data/qlib_data/cn_data/`，或在配置中设置 `data.provider_uri`。检查交易日历、历史成分股、基准指数、量价字段和日期覆盖范围。默认种子面向沪深 300，并假设复权价格按个股首日归一。更换市场时需同步核对提示词、标签和回测约束。内核按日历、成分表和特征文件计算数据身份，缓存按数据和预处理参数隔离。

可以先保留模拟模型，只替换行情。下列示例要求已配置本地数据。

```bash
python scripts/03_run_rsi.py --config configs/exp/main_rsi_v3.yaml \
  --mock --generations 2 --run-name local_research
python scripts/eval_ours_plus_valid.py --runs runs/local_research \
  --out runs/local_research/comparison.json
```

宏观诊断可选。需要时单独运行 `python scripts/fetch_macro.py` 联网准备数据，再用 `python scripts/fetch_macro.py --verify-only` 校验本地缓存。宏观关联只作描述性诊断。

### OpenAI 兼容模型

将 [`.env.example`](.env.example) 复制为本地 `.env`，填写 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL` 和 `DEEPSEEK_MODEL`。这些变量名由 `llm` 配置指定。若端点不支持 `thinking` 扩展，将 `llm.thinking` 设为 `null`。

移除 `--mock` 前，请按供应商设置 `llm.price_rmb_per_m` 并核对 `budget` 中的总上限和各实验上限。仓库里的数值仅供配置示例。客户端在请求前预留额度，结算时按使用量更新，计费状态不明确时保留预留额。凭据、缓存和运行目录应保留在本地。

## 目录结构

```text
alphagodel/
  core/       数据权限、DSL、评估、门控、预算与完整性校验
  agents/     内层角色与因子研究流程
  tools/      ReAct 诊断工具
  meta/       补丁校验、配对运行、版本档案与回滚
  audit/      蜜罐、选择偏差、复杂度与预测校准
  schemas.py  因子卡、评估报告、组合指令与补丁契约
  runtime.py  组件装配和运行清单
configs/      基础配置与可继承的实验配置
genomes/      三套种子与本地生成的版本档案
scripts/      研究、组合、评估与审计命令
tests/        合成数据测试与可选 Qlib 集成测试
data/         本地行情与宏观缓存
runs/         本地轨迹、检查点与评估输出
```

开发者有意修改受保护的 Python 模块后，应审查改动并运行 `python scripts/build_manifest.py` 更新清单。运行 `python -m pytest -m "not qlib" -q` 可离线验证内核、基因组契约与研究流程。
