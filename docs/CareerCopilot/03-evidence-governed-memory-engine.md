# 03：证据治理型职业记忆引擎

## 五层记忆

```text
L0 Interaction Buffer      当前会话最近消息与临时观察
L1 Task Ledger             AgentRun、计划、步骤、Context Package、恢复点
L2 Verified Claim Memory   已确认且支持有效的 CareerFact
L3 Evidence Vault          Material、Version、Evidence 与来源位置
L4 Preference & Decision   偏好、Suggestion Feedback、JD/任务历史
```

| 层 | 存储 | 可支撑职业主张 | 生命周期 |
| --- | --- | --- | --- |
| L0 | 会话消息窗口 | 否 | 会话/任务 |
| L1 | PostgreSQL 任务账本 | 否 | 可恢复任务 |
| L2 | CareerFact | 可以，仍需检查状态 | 长期 |
| L3 | Evidence | 最终原始依据 | 长期版本化 |
| L4 | 反馈与偏好 | 仅影响表达 | 长期 |

## 读取策略

```text
Intent + Task State
→ Memory Read Plan
→ L2 窄召回（confirmed / enabled / valid）
→ L3 按需展开
→ 读取相关 L4 偏好与历史结果
→ L0/L1 压缩摘要
→ Context Package
```

不是固定 top-k：不同任务使用不同检索预算、事实类型、Evidence 上限和停止条件。向量检索是后续候选召回信号，不取代 L2/L3 的可信判定。

## 写入策略

对话内容先分类为临时上下文、候选事实、偏好信号或无关内容。候选事实必须形成 `MemoryProposal`，包含原子表述、类型、来源、可能关联的 Evidence、抽取置信提示和写入理由。置信提示只用于安排审核优先级，不能提升可信等级。用户确认后才通过 v1.0 的 CareerFact 审核链写入 L2；“不喜欢某种文案”只有在用户明确授权时才写为 L4 稳定偏好。

材料抽取与对话提案采用不同的粒度约束。简历材料中的一条完整 bullet 默认形成一条 CareerFact，以保留行动、方法、技术和结果之间的语境；普通长段落只在包含独立经历时拆分。Evidence Guard 的 `GuardClaim` 才是逐项判真的原子校验单元。这样既避免职业事实审核卡片过度碎片化，也不牺牲生成阶段的细粒度来源校验。

## 存储选择

PostgreSQL 是可信记忆的主存储：它能同时保证事实、Evidence、版本、审核和任务状态的事务关系。pgvector 后续用于候选检索；Redis 只可作为缓存、限流或流式临时缓冲，不能是职业记忆的唯一事实来源。

Conversation Transcript 可以长期保存供用户回看，但不属于 L2/L3 可信职业记忆；每次模型调用只选择有限窗口和版本化摘要。详细实体与确认授权见[Copilot 数据模型](./10-data-model.md)。
