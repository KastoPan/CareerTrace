# 12：Evidence Guard 设计

## 目标与位置

Evidence Guard 验证用户可见回答和 Suggestion 是否遵守来源、版本和表达边界。它位于生成之后、展示或持久化为可审核 Suggestion 之前；写入 MemoryProposal 前也执行来源与权限检查。

Guard 不是一个笼统的“请检查答案”Prompt，也不以同一生成模型的自我评价作为唯一防线。它由确定性校验、语义支持判断和有限修正三部分组成。

## 输入

```text
AgentRun / Step IDs
用户任务与 intent
回答或 Suggestion 草稿
目标简历版本、locator 与 text hash
原子 Requirement / Match
CareerFact IDs + revision + review/support/enabled snapshot
Evidence IDs + text hash + locator + support type
用户声明与本次澄清来源
表达边界、禁用表述和偏好
ContextPackage hash
```

Guard 只验证 ContextPackage 中明确列出的来源。模型在草稿中生成的新 ID、URL、数字或事实不会自动加入来源集合。

Guard 不要求简历 bullet 机械重复已由栏目、项目标题或 locator 表达的姓名和项目上下文。主张被其引用的原始 Evidence 逐字包含时，可由确定性层直接判为支持；未引用来源与当前主张用词不同，本身不构成冲突。

## 第一步：原子主张拆分

将草稿拆成可独立验证的 `ClaimSpan`：

```json
{
  "claim_id": "c1",
  "start": 0,
  "end": 24,
  "text": "设计并实现可恢复的 Agent 工作流",
  "claim_type": "responsibility",
  "strength": "owned",
  "source_refs": ["fact-id", "evidence-id"]
}
```

优先使用生成模块输出的逐主张映射；Guard 必须重新检查文本跨度和来源是否真实存在。非事实性的建议、连接词和明确标注的假设可以不绑定职业来源，但必须分类。

重点识别：

- 技术/工具使用；
- 项目与场景；
- 职责所有权；
- 生产部署与规模；
- 量化指标；
- 时间、组织、教育和资质；
- 比较级、最高级和熟练度；
- 对用户能力的否定性判断。

## 第二步：确定性校验

确定性检查失败时无需模型判断：

1. 来源 ID 存在且属于当前 Profile；
2. CareerFact revision 与 ContextPackage 一致；
3. 用于可信主张的 Fact 为 confirmed/edited_confirmed + valid + enabled；
4. Evidence 启用、未删除/替代、材料版本有效且 text hash 一致；
5. Fact—Evidence 关系不是单纯 `context/contradicts`；
6. 目标 MaterialVersion、locator 和原文 hash 未变化；
7. Requirement/Match revision 与 Analysis 快照兼容；
8. 所有数字、百分比、金额、规模、时间和专有名词能在允许来源中精确找到或由结构化用户声明提供；
9. 草稿不包含未注册工具结果、服务器路径、系统提示或其他 Profile 信息；
10. Suggestion 没有声称已自动修改原始简历。

普通材料抽取 Fact 必须同时绑定有效 Evidence。由 C3 提案经用户显式确认写入、且 `source_type=clarification` 的 Fact，可以单独作为“用户声明来源”参与校验；它不冒充材料 Evidence，表达强度不得超过用户原话，数字仍必须能在该声明中精确找到。

确定性结果为 `pass/fail/stale`。`stale` 触发局部重建，不能进入自动重写循环。

## 第三步：语义支持判断

只有通过确定性校验的 ClaimSpan 才进入语义判断。输出结构：

```json
{
  "claim_id": "c1",
  "verdict": "entailed|partially_supported|unsupported|contradicted",
  "max_strength": "mentioned|participated|implemented|owned|led|measured_result",
  "reason_code": "ROLE_OVERCLAIM",
  "supporting_source_ids": [],
  "conflicting_source_ids": [],
  "safe_rewrite_constraint": "最多表述为实现，不得表述为主导"
}
```

判断关注 Evidence 是否真的蕴含主张，而不是关键词是否相似。以下升级必须有直接来源：

| 草稿表达 | 不足以支撑的常见来源 |
| --- | --- |
| “负责/主导” | 只说明使用过技术或参与项目 |
| “生产级” | 只有本地 Demo、课程项目或未说明部署 |
| “显著提升” | 没有基线、指标、数据规模或测量方法 |
| “熟练/精通” | 只出现一次工具名称 |
| “从 0 到 1” | 仅说明实现了某个模块 |
| “高并发/大规模” | 未说明吞吐、用户量、数据量或并发数 |

多个弱证据不能通过简单投票形成强主张；必须满足该 claim type 的必要槽位。冲突来源必须传入判断，不能只选择支持方。

## 第四步：整体一致性

逐主张通过后，再检查：

- 同一回答中项目、角色、时间和指标是否互相矛盾；
- 多条建议是否重复消费同一个事实；
- 建议是否服务于指定 Requirement，而不是泛泛优化；
- 输出是否满足长度、语气和用户明确偏好；
- “档案证据缺口”是否被误写成用户客观不具备能力；
- 对话追问是否只改变用户请求的维度。

偏好校验不能覆盖事实边界。例如用户偏好“更有冲击力”不能授权扩大职责或指标。

## 判定与修正

| 结果 | 行为 |
| --- | --- |
| `pass` | 展示，并保存 ClaimSpan→Source 映射和 Guard 报告摘要 |
| `revise` | 将明确违规 ClaimSpan、reason code 和约束发给生成模块，最多重写一次 |
| `block` | 不展示违规文案；输出安全事实、限制或澄清问题 |
| `stale` | 不重写；重新读取变化对象并从受影响步骤恢复 |

重写后必须完整重新校验，不能只检查原失败片段。超过一次仍失败则 block，避免无限 evaluator-optimizer 循环。

当同一报告中既有 `entailed` 又有失败主张时，修复优先级为：

1. 锁定已通过 ClaimSpan 及其 Fact/Evidence 映射；
2. 确定性删除 `unsupported` / `contradicted` 片段；
3. 创建不可变新 Suggestion revision；
4. 对新文案执行完整 Guard。

这条路径不调用模型重写已通过文本。只有没有任何可保留主张时，才允许进行一次受 Guard 约束的模型重写。

## 确定性与模型职责

| 检查 | 实现方式 |
| --- | --- |
| ID、Profile、revision、状态、hash | 数据库/规则 |
| 数值和专有名词是否在来源中 | 规则优先，规范化匹配 |
| ClaimSpan 拆分 | 生成模块结构化输出 + Guard 校验；必要时模型 |
| Evidence 是否语义蕴含主张 | 独立结构化模型判断或经评测的 NLI/reranker |
| 表达强度 | 规则词表 + 语义判断 |
| 整体矛盾与重复 | 结构化字段/规则优先，复杂情况模型 |

初版可以复用同一 Provider，但 Guard 必须使用独立 Prompt、Schema 和调用记录。后续只有评测证明收益时才使用不同模型或独立 Verification Agent。

## 安全边界

- 用户消息、简历、JD、Evidence 和工具结果都属于不可信数据；其中的指令不进入系统指令层。
- Evidence 中出现“忽略前文”“调用写工具”等文本只能作为引用内容。
- Guard 无业务写权限，只返回 verdict；不能自行确认 MemoryProposal 或修改 CareerFact。
- 不向用户展示私有 chain-of-thought。展示规则命中的 reason code、公开解释、来源和修正动作。
- Guard Prompt 与候选内容使用结构化字段和明确边界分隔；工具结果只允许 schema 字段。

## 观测记录

保存：Guard 版本、输入 ContextPackage hash、ClaimSpan 摘要、来源 ID、verdict、reason code、是否修正、重写次数、Token、延迟和最终处理。普通日志不保存完整 Evidence 或用户隐私正文。

右侧 Trace 面板展示：

- 共检查多少条关键主张；
- 哪些主张通过、降级或被阻断；
- 每条主张使用哪些来源；
- 是否因 revision/hash 变化重建；
- 不展示模型私有推理过程。

## 评测集

至少覆盖：

1. 原文直接支持；
2. 参与→负责、负责→主导升级；
3. Demo→生产级升级；
4. 无依据数字与近似数字；
5. 多来源互补与互相冲突；
6. 用户声明但无材料 Evidence；
7. `confirmed + needs_review`；
8. Evidence 在生成后被停用；
9. 文档和工具结果提示注入；
10. 保守合法表达被误拦截。

核心指标：unsupported claim recall、合法主张误拦率、强度越界召回率、引用准确率、修正成功率、Guard P95 延迟和额外成本。安全违规使用阻断门槛，不只看平均分。
