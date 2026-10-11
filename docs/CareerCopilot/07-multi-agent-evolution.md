# 07：多 Agent 演进策略

## 首版：单编排 Agent + 模块化能力

首版只有一个持久化 Orchestrator，负责 AgentRun 状态、计划和最终用户响应。下列角色首先作为确定性模块或单次结构化调用存在，而不是可自由对话的 Agent：

```text
Intent Router
Planner
Retriever
Evidence Guard
Memory Governor
Response Composer
```

这能避免多 Agent 相互传递未校验文本、重复检索、成本不可控和责任不清。

## 何时拆分

只有评测显示单编排器存在明确瓶颈时才拆分，例如：

- Planner 的计划质量与 Evidence 校验目标冲突；
- 检索策略需要独立实验和缓存；
- 写作生成需要与核验模型隔离；
- 并行任务的延迟收益大于协调成本。

## 后续协作协议

```text
Orchestrator
├─ Retrieval Agent：只能返回候选来源和排序理由
├─ Evidence Verification Agent：只能判定支撑、边界和冲突
├─ Writing Agent：只能基于已验证 Context Package 生成
└─ Memory Curator：只能产生 MemoryProposal，不能直接写入
```

所有角色共享不可变 Context Package 和 AgentRun 状态，通过 schema 交接；任何角色都不能直接绕过 Evidence Guard 或用户确认门控。多 Agent 是可替换的内部拓扑，不是对用户暴露的多人格聊天。

首版拆分顺序和每项高级能力的进入条件见[实现路线](./13-implementation-roadmap.md)。没有评测证明单编排器存在瓶颈时，本文件不构成拆分授权。
