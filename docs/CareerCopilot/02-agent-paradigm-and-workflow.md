# 02：Agent 范式与总体工作流

## 选择：受约束的混合 Agent

Copilot 采用 **Plan-and-Execute + 有界 ReAct**，而非无限 Thought-Action 循环。

- Plan-and-Execute 用于多步骤、可恢复任务：JD 分析、批量澄清、建议汇总。
- 有界 ReAct 用于局部信息不足：一次检索后发现证据不够，可按策略扩展一次 Evidence 或转入澄清。
- 确定性服务负责权限、事务、状态、版本和证据校验；LLM 只负责语义路由、计划、上下文选择和受限生成。

## 主状态图

```text
created → routing → planning → retrieving → executing → validating → responding → completed
                              ↘ awaiting_user ──按 resume_target_step 返回相应节点
                              ↘ failed / cancelled
```

## 执行约束

1. Router 将输入归入 `targeted_resume_advice`、`evidence_qa`、`jd_collaboration`、`clarification`、`suggestion_collaboration` 或 `unsupported`。
2. Planner 生成版本化结构化计划：步骤、允许工具、停止条件、最大迭代次数与预算。
3. Executor 只能调用计划允许且当前状态允许的工具。
4. 每个工具 Observation 进入 L1 任务账本，Planner 最多局部修正一次；超出次数转为澄清或保守回答。
5. Evidence Guard 在回答前检查主张、来源和表达边界。

## 典型模式

| 模式 | 步骤 | 停止条件 |
| --- | --- | --- |
| 定点简历建议 | 路由→解析目标→读取当前文本/Analysis→事实召回→Evidence 展开→建议计划→校验→回答 | 建议通过 Guard、目标失效、预算耗尽或需要澄清 |
| 能力问答 | 路由→事实召回→Evidence 展开→校验→回答 | 支持充分、预算耗尽或需要澄清 |
| JD 协作 | 路由→读取/创建 Analysis→汇总→校验 | Analysis 完成或 Provider 失败 |
| 记忆提案 | 路由→多轮信息收集→候选提案→等待确认 | 用户确认、忽略或取消 |

本设计不保存模型 chain-of-thought；保存的是计划摘要、工具输入输出摘要、状态迁移和最终依据。

简单追问不强制经过 LLM Planner。例如“再短一点”在存在有效 Suggestion Context 时可进入确定性快速路径；只有需要跨多个业务对象、动态选择工具或处理不确定性的任务才创建完整计划。

定点建议的详细流程见[定点简历修改协作](./09-targeted-resume-collaboration.md)，状态和实体见[Copilot 数据模型](./10-data-model.md)。
