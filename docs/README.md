# Docs

| 目录 / 文件 | 内容 | 何时读 |
|---|---|---|
| [handoff/HANDOFF.md](handoff/HANDOFF.md) | **交接文档**：模块状态、任务看板、决策日志、已知问题、预算台账、会话日志 | 每次开始工作前，**必读** |
| [handoff/tasks/](handoff/tasks/) | 执行任务提示词（T01、T02……），交给执行 agent | 派活时 |
| [handoff/prompts/review_and_plan.md](handoff/prompts/review_and_plan.md) | 审查与规划 agent 的可复用提示词模板 | 每个任务完成后 |
| handoff/reviews/ | 审查报告（R01、R02……），由审查 agent 生成 | 合并或提交前 |
| [design/00_ideas.md](design/00_ideas.md) | 第一阶段：文献速览与 5 个候选思路（选定 B+D） | 了解背景 |
| [design/01_overview.md](design/01_overview.md) | 总体方案：研究问题、系统总览、关键决策、创新点、评分对照 | 入组第一天 |
| [design/02_architecture.md](design/02_architecture.md) | 架构与接口：仓库结构、数据结构、内外层流程、工具、回测 | 写代码前 |
| [design/03_experiments.md](design/03_experiments.md) | 实验设计：切分、对比方法、消融、审计、预算 | 跑实验前 |
| [design/04_plan.md](design/04_plan.md) | 5 人分工、三周计划、风险预案、协作约定 | 每周规划 |

文档维护约定：设计文档的接口改动要同时记入 HANDOFF 的决策日志；HANDOFF 保持“当前状态”，不堆积历史。
