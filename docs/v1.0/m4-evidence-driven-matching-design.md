# M4：证据驱动的岗位匹配设计

> 关联文档：[数据模型](./data-model.md)｜[JD 与 Requirement 设计](./jd-requirement-design.md)｜[候选职业事实抽取设计](./candidate-fact-extraction-design.md)  
> 状态：已实现，待本机迁移与端到端验证  
> 更新时间：2026-09-15

## 1. 目标与边界

M4 建立 CareerTrace 首个端到端可信闭环：将某个 JD Version 的每条 Requirement 与用户职业档案中的 CareerFact、Evidence 进行定向匹配，并产出可解释的 Match。

```text
Requirement
→ CareerFact 窄召回
→ Evidence 按需展开
→ 证据充分性判断
→ Match + 表达边界 / 澄清问题
```

M4 不生成简历修改建议、不自动改写用户材料，也不将模型草稿写入职业事实。

## 2. Analysis 快照

一次 Analysis 是不可变任务快照，至少固定：

- `profile_id`、JD Version、目标材料 Version；
- 当时的 `corpus_revision`；
- Requirement 修订、检索策略版本和模型配置；
- 运行状态、时间、错误码及 Match 结果。

材料、Requirement 或偏好后续变化不会覆盖历史 Analysis；历史结果应显示输入已变化并允许创建新分析。

## 3. Match 结论

| 结论 | 含义 | 输出要求 |
| --- | --- | --- |
| `fully_supported` | 已确认事实与直接 Evidence 足以支撑 Requirement | 展示允许的表达边界与来源 |
| `partially_supported` | 有相关事实或证据，但范围、深度、职责强度或结果不足 | 明确指出不足处 |
| `evidence_gap` | 当前职业档案不存在足够材料依据 | 标记档案/能力缺口，不猜测补全 |
| `needs_clarification` | 存在模糊线索，无法稳定判断 | 提出具体、可回答的澄清问题 |

`fully_supported` 不能仅由候选事实、相似关键词或用户未确认推断支撑。

## 4. 两阶段检索与预算

第一阶段以 Requirement 类型、能力维度和关键词对 CareerFact 窄召回。可信主张通道优先使用：

```text
confirmed / edited_confirmed
+ enabled
+ support_status = valid
```

首版采用事实类型过滤、关键词和规则排序；向量检索、Embedding 与 pgvector 的对比优化延后至 M6。

第二阶段仅展开被召回 CareerFact 的关联 Evidence，并进行去重和预算控制。首版每条 Requirement 的上限为：最多 4 条 CareerFact、6 条 Evidence、约 6,000 字符原文。达到充分条件或预算后停止扩大上下文。

## 5. Match Agent 契约

模型仅接收当前 Requirement、被检索出的 CareerFact、关联 Evidence 及其来源状态；不能读取完整数据库，也不能自行搜索。

结构化输出包括：

- `conclusion`、`sufficiency`、简短理由；
- 实际使用的 `fact_ids` 与 `evidence_ids`；
- `expression_boundary`：允许和不支持的表达强度；
- 可选 `clarification_question`。

所有 ID 必须属于本次最小证据包。模型不得凭常识补全职责、指标、技术细节或成果。

## 6. 服务端硬校验

- 引用不存在、停用或不属于当前 Profile 的 Fact/Evidence 时，结果无效或降级；
- `fully_supported` 缺少已确认事实和直接 Evidence 时，自动降级；
- 用户忽略的 Requirement 不创建 Match；
- Provider 失败标记 Analysis 失败，绝不显示为 `evidence_gap`；
- 澄清答案仅服务当前 Analysis；是否写入长期事实必须由用户明确选择。

## 7. 前端展示

岗位分析模块扩展为：JD 管理、Requirement 审核、匹配结果。

```text
左侧：Requirement 列表与 Match 摘要
中间：当前 Requirement、结论、理由、表达边界、澄清问题
右侧：CareerFact 与 Evidence 来源链
```

每栏延续工作台独立滚动行为。来源标签必须区分“材料支持 · 已确认”“材料原文 · 待审核”“用户声明”和“本次回答”。

## 8. 实施顺序

```text
M4-A Analysis、Match 与来源关联表
→ M4-B Requirement 级检索计划和预算
→ M4-C Kimi Match 判断与硬校验
→ M4-D 匹配页与澄清交互
```
