# M5：证据约束的材料建议与反馈闭环设计

> 关联文档：[M4 证据驱动岗位匹配](./m4-evidence-driven-matching-design.md)｜[数据模型](./data-model.md)｜[Agent 记忆设计](./agent-memory-design.md)  
> 状态：已实现，待端到端验证  
> 更新时间：2026-09-15

## 1. 目标与边界

M5 将已完成的 Analysis 转化为用户可审核、可使用的求职材料建议：在不超出 Match 证据与表达边界的前提下，帮助用户更准确地表达真实经历。

```text
Completed Analysis
→ 选择可生成建议的 Match
→ 读取该 Match 已引用的 Fact / Evidence 与表达边界
→ 生成 Suggestion
→ 用户采纳、编辑后采纳、忽略或标记不喜欢
→ 追加反馈记录；仅按授权更新表达偏好
```

M5 不直接修改用户材料、不导出简历文件、不生成整份简历，也不将模型生成文本直接写入 CareerFact。

## 2. 输入隔离

Suggestion Agent 只能读取当前 Match 的最小输入包：

- Requirement 快照及其重要度；
- Match 结论、理由、表达边界；
- Match 实际引用的 CareerFact 与 Evidence；
- 用户选定的目标 MaterialVersion 中相关原文；
- 已授权的表达偏好。

它不得重新浏览完整职业档案、跨 Match 拼接未经核验的事实，或基于常识补全职责、指标、技术细节和能力等级。M4 负责判定“能不能这样说”，M5 只负责在允许范围内回答“怎样说更准确”。

## 3. Suggestion 类型与结论策略

首版只支持下列三类 Suggestion：

| 类型 | 适用 Match | 内容 |
| --- | --- | --- |
| `rewrite_project` | `fully_supported`、`partially_supported` | 对目标材料中项目经历的替代表述或补充表述 |
| `skill_positioning` | `fully_supported`、`partially_supported` | 技能栏可加入、排序或更准确的表达建议 |
| `gap_action` | `evidence_gap`、`needs_clarification` | 待澄清问题、待导入材料或补强行动；不是简历文案 |

| Match 结论 | 是否生成可复制表述 | 行为 |
| --- | --- | --- |
| `fully_supported` | 可以 | 输出完整但不超界的候选表述 |
| `partially_supported` | 可以，且必须保守 | 指出支撑范围和不可延伸处 |
| `evidence_gap` | 不可以 | 只给补材料、补项目或不写入简历的建议 |
| `needs_clarification` | 暂不可以 | 提出具体可回答的问题；回答是否入库另走确认流程 |

## 4. 结构化输出契约

每条 Suggestion 至少包含：

```text
requirement_id / match_id
suggestion_type
original_text              # 目标材料中的相关原文，可为空
proposed_text              # 候选表述或补强动作
rationale                  # 简短解释
expression_boundary_snapshot
generation_status          # ready / failed
current_decision           # pending / accepted / edited_accepted / ignored / disliked
```

示意：

```text
Requirement：具备 Agent / RAG 应用开发经验
原文：使用 LangChain 完成 CareerTrace 项目。
建议：设计并实现 CareerTrace 的证据约束型职业记忆链路，
      围绕 JD Requirement 执行 CareerFact 窄召回、Evidence 按需展开与来源可追溯匹配。
依据：本 Match 已引用的 CareerFact 与项目 README Evidence。
边界：不得表述为已服务大规模用户，或声称未被材料支持的指标提升。
```

## 5. 服务端硬约束

- `rewrite_project` 与 `skill_positioning` 必须关联 `fully_supported` 或 `partially_supported` Match；
- 生成请求只传递 Match 已关联的来源 ID；模型返回的来源不得超出该集合；
- `proposed_text` 不能包含表达边界的禁止项；发现违反时拒绝持久化或降级为 `gap_action`；
- Suggestion 必须绑定 `analysis_id` 与 `target_material_version_id`，后续材料变化不覆盖历史结果；
- Provider 调用失败应显式返回失败，不得伪造“无建议”或“能力缺口”；
- `evidence_gap` 和 `needs_clarification` 不得产生可复制的简历表述。

## 6. 数据模型

```text
Suggestion
- id, profile_id, analysis_id, requirement_id, match_id
- target_material_version_id
- suggestion_type, original_text, proposed_text, rationale
- expression_boundary_snapshot_json
- status, model_config_json, prompt_version
- created_at

SuggestionFact
- suggestion_id, career_fact_id
- role: supporting

SuggestionEvidence
- suggestion_id, evidence_id
- role: direct / context

SuggestionFeedback
- id, profile_id, suggestion_id
- action: accepted / edited_accepted / ignored / disliked
- final_text, reason
- created_at
```

`Suggestion` 的建议正文是不可变生成快照；重新生成时创建新记录，并通过 `supersedes_suggestion_id` 保留替代关系。`Feedback` 为追加式历史，`Suggestion.current_decision` 仅保存最新决策投影以便查询。`SuggestionFact` 和 `SuggestionEvidence` 使用外键，并且服务端必须验证其来源已被对应 Match 实际引用。采纳文本不自动变成 MaterialVersion，也不自动修改 CareerFact。

## 7. 用户反馈与记忆边界

| 用户操作 | 记录 | 是否更新长期偏好 |
| --- | --- | --- |
| 采纳 | 保存原候选表述 | 可作为弱偏好信号，不自动形成规则 |
| 编辑后采纳 | 保存最终文本与差异 | 可作为弱偏好信号，不自动改写事实 |
| 忽略 | 保存本次未使用 | 否，不代表不喜欢表达风格 |
| 标记不喜欢 | 保存原因 | 用户明确授权时才创建表达偏好规则 |

事实、建议文本和表达偏好必须保持分层，避免用户对一句文案的修改被错误地当作职业事实。

## 8. 前端展示

在岗位分析的 Match 详情中增加“生成建议”。生成后，中间栏按以下顺序展示：

```text
Requirement
→ Match 结论与表达边界
→ Suggestion 卡片
→ 采纳 / 编辑后采纳 / 忽略 / 不喜欢
```

右侧来源链保持可见，展示 Suggestion 实际使用的 Match、CareerFact 和 Evidence。首版只支持复制采纳文本；“创建新的简历材料版本”留待后续版本管理能力。

## 9. 实施顺序

```text
M5-A：Suggestion、SuggestionFact、SuggestionEvidence、SuggestionFeedback 数据模型与 API
→ M5-B：受 Match 约束的结构化模型生成
→ M5-C：来源与表达边界服务端校验
→ M5-D：建议卡片、编辑采纳与反馈交互
```
