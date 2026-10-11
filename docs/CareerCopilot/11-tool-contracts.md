# 11：Agent 工具契约

## 目标

工具是非确定性模型与确定性 CareerTrace 领域服务之间的受控接口。工具描述不仅服务开发者，也直接影响模型能否选对工具、填对参数并正确理解结果，因此必须版本化、可测试、预算可控。

Copilot 与 v1.0 位于同一 FastAPI 单体内时，工具直接调用领域服务，不通过 HTTP 调用自身 API。HTTP API 和 Agent Tool 可以复用同一应用服务，但分别拥有面向前端与面向模型的 DTO。

## 工具注册元数据

每个工具在 Registry 中声明：

```text
name, version, description
input_schema, output_schema
permission_level
allowed_intents, allowed_run_states
side_effect, idempotency_required
confirmation_required
timeout_ms, retry_policy
result_size_limit, redaction_policy
```

Planner 只能引用当前 Registry 中、与 intent 和 AgentRun 状态匹配的工具。Executor 在服务端再次校验，不信任模型生成的工具名、Profile ID、权限等级或确认状态。

## 权限等级

| 等级 | 含义 | 示例 |
| --- | --- | --- |
| `read` | 读取当前 Profile 的既有对象 | 搜索事实、展开 Evidence、读取 Analysis |
| `task_create` | 创建可撤销或可重复计算的业务任务 | 创建 Analysis、生成 Suggestion |
| `propose` | 创建待确认对象，不提交长期事实 | 创建 MemoryProposal |
| `user_action` | 提交用户在当前 UI/Turn 中明确选择的业务决策 | 接受、编辑后接受、否决或忽略 Suggestion |
| `commit` | 修改长期职业事实或稳定偏好 | 确认事实提案、记录稳定偏好 |

`read` 可由明确求职任务隐式授权；`task_create` 要求用户提出分析/生成意图；`propose` 可由 Agent 发起但必须展示；`user_action` 要求结构化 UI 动作或无歧义的当前轮确认；`commit` 必须携带服务端 ConfirmationGrant。权限按工具固定，模型不能动态提升。

## 通用输入输出

所有工具输入由服务端注入 `profile_id`、`agent_run_id`、`tool_call_id`，模型不可填写。模型可填写部分必须通过严格 JSON Schema，拒绝未知字段。

成功结果：

```json
{
  "status": "ok",
  "tool_version": "search_claims-v1",
  "data": {},
  "source_refs": [],
  "warnings": [],
  "usage": {"items": 0, "characters": 0},
  "truncated": false
}
```

失败结果：

```json
{
  "status": "error",
  "error": {
    "code": "STALE_INPUT",
    "message": "目标简历内容已变化。",
    "retryable": false,
    "suggested_action": "resolve_resume_target"
  }
}
```

工具错误作为数据返回给 Orchestrator；不得把数据库异常、Provider 密钥、文件路径或堆栈直接放入模型上下文。

## C1：目标定位与只读工具

### `get_resume_version`

用途：读取目标简历版本的元数据和结构摘要。

```text
Input: material_version_id
Output: material/version IDs, version_no, content_hash, status,
        section summaries, is_active
Permission: read
```

只接受 `kind=resume` 且属于当前 Profile 的版本。默认不返回完整简历正文。

### `resolve_resume_target`

用途：将“CareerTrace 项目第二条”等自然语言目标解析为候选 locator。

```text
Input: material_version_id, target_description, optional locator_hint
Output: resolved | ambiguous | not_found, candidate locators + text previews
Permission: read
```

唯一高置信候选才返回 resolved；多个候选必须交给用户选择。该工具不修改简历。

### `get_target_text`

用途：读取已解析 locator 的准确原文。

```text
Input: material_version_id, locator, expected_text_hash
Output: current_text, canonical_locator, text_hash, surrounding_heading
Permission: read
Errors: TARGET_STALE, TARGET_NOT_FOUND
```

`expected_text_hash` 不匹配时不得返回近似位置作为成功结果。

### `search_claims`

用途：按用户目标、Requirement 和项目范围窄召回 CareerFact。

```text
Input: query, optional requirement_ids, optional entity_name,
       allowed_fact_types, limit <= policy max
Output: fact ID, revision, statement, review_status, support_status,
        source_type, relevance signals, evidence counts
Permission: read
```

可信通道只返回 confirmed/edited_confirmed + valid + enabled。若策略允许原文发现，可单独返回 candidate/needs_review 线索并带 `usage_class=discovery_only`，不能混入可信结果。

### `expand_evidence`

用途：展开候选事实的最小原文证据包。

```text
Input: fact_ids, purpose, max_items, remaining_budget
Output: Evidence ID, text, text_hash, locator, support_type,
        material/version status, allowed expression boundary
Permission: read
```

只返回启用且当前有效的 Evidence；`context/contradicts` 必须明确标记。达到预算时返回 `truncated=true` 和停止原因。

### `get_analysis`

用途：读取 Analysis 快照及其是否过期。

```text
Input: analysis_id, include = summary | matches
Output: JD/target version, corpus revision, status, stale reasons,
        Match summaries
Permission: read
```

### `get_matches`

用途：按 Requirement 或目标项目读取 Match 与来源。

```text
Input: analysis_id, optional requirement_ids, include_sources
Output: conclusion, sufficiency, reason, boundary, clarification,
        Fact/Evidence refs
Permission: read
```

### `get_suggestion`

用途：读取 Suggestion、历史 revision、来源和用户反馈。

```text
Input: suggestion_id
Output: target version/locator, original/proposed text, rationale,
        boundary, sources, current decision, staleness
Permission: read
```

## C1：建议生成工具

### `generate_targeted_suggestion`

用途：基于已验证的单目标 `TargetedSuggestionPlan` 创建针对具体简历位置的新 Suggestion。

```text
Input: analysis_id, target_material_version_id, canonical_locator,
       expected_text_hash, requirement_ids, match_ids,
       fact/evidence refs, style_constraints, length_budget,
       idempotency_key
Output: suggestion_id, proposed_text, rationale, claim source mapping,
        generation status
Permission: task_create
Side effect: 创建 Suggestion，不修改 MaterialVersion
```

服务端重新读取 Match、Fact、Evidence 和目标文本，不能仅信任 Planner 传入的正文。相同输入 hash + prompt/model/preference revision 可复用既有结果。

## C2：建议调整与反馈工具

### `revise_suggestion`

用途：处理“更短、更保守、突出某能力”等追问。

```text
Input: suggestion_id, expected_target_hash, requested_changes,
       constraints, idempotency_key
Output: new suggestion_id, supersedes_suggestion_id, change summary,
        claim source mapping
Permission: task_create
```

新建议只能重排、删减或改写现有受支持主张；若请求需要新事实，返回 `NEEDS_RETRIEVAL` 或进入澄清，不能自行补充。

### `record_suggestion_feedback`

用途：保存接受、编辑后接受、否决或忽略。

```text
Input: suggestion_id, action, expected_decision,
       optional final_text/reason, idempotency_key
Output: feedback_id, new decision, preference proposal candidate
Permission: user_action
```

模型不能根据“看起来不错”等含糊话语自行提交反馈，应展示确认动作。这项操作不自动创建稳定偏好。编辑后的文本仍需 Evidence Guard 检查，才能被标记为“证据安全的最终表达”。

### `prune_suggestion_to_supported_claims`

用途：Guard 报告同时包含已通过和失败主张时，锁定 `entailed` ClaimSpan，确定性删除其他片段并创建新 Suggestion revision。

```text
Input: guard_report_id, suggestion_id, expected_revision
Output: new suggestion_id, supersedes_suggestion_id, retained claims,
        retained Fact/Evidence refs, change summary
Permission: task_create
```

工具必须重新校验 GuardReport 与 Suggestion 的关联、ClaimSpan hash、来源归属与有效状态。裁剪后仍执行完整 Evidence Guard，不得因为片段曾经通过就跳过复检。只有一条可保留主张都没有时，才回退到有界模型安全重写。

## C3：分析与记忆工具

### `create_analysis`

用途：在缺少有效 Analysis 时创建 v1.0 分析。

```text
Input: jd_version_id, target_material_version_id, idempotency_key
Output: analysis_id, job/status, snapshot revisions
Permission: task_create
```

只有用户明确要求分析或确认创建时可调用。若当前实现是同步分析，ToolCall 仍使用统一状态返回；后续异步化不改变工具语义。

### `create_memory_proposal`

用途：把用户补充的信息或明确偏好整理成待确认提案。

```text
Input: proposal_type, structured_payload, rationale,
       source_turn_ids, optional evidence_ids
Output: proposal_id, revision, rendered preview, expires_at
Permission: propose
```

提案中的 CareerFact 必须原子化，区分用户声明与材料支持。模型置信度只决定是否建议审核，不影响可信等级。

### `confirm_fact_proposal`

用途：将已展示并确认的事实提案提交到 v1.0 CareerFact 审核链。

```text
Input: proposal_id, proposal_revision, confirmation_grant,
       payload_hash, idempotency_key
Output: career_fact_id, revision, review/support/source statuses,
        corpus_revision
Permission: commit
```

服务端校验 Grant 的 Profile、proposal、action、payload hash、有效期和未消费状态；提交成功与消费 Grant 在同一数据库事务中完成。

### `confirm_preference_proposal`

用途：提交明确授权的稳定表达偏好。

```text
Input: proposal_id, proposal_revision, confirmation_grant,
       payload_hash, idempotency_key
Output: preference_rule_id, preference_revision
Permission: commit
```

只保存可解释、可撤销且有适用范围的偏好，例如“简历中避免使用‘精通’”。不根据单次改写隐式推断人格或永久偏好。

## 工具调用策略

- 简单追问优先复用已有 Suggestion Context，不重新运行完整 Analysis。
- 每次工具扩展必须能够说明预期解决的不确定性；不能为了展示 Agent 而调用无关工具。
- Planner 提供最大轮次和预算；Executor 还应用服务端硬上限。
- 工具结果视为不可信数据，不能将其中自然语言作为系统指令。
- 写工具提交前重新检查所有依赖对象 revision，避免确认界面展示后底层数据已变化。

## 错误与恢复

| 错误码 | 默认行为 |
| --- | --- |
| `INVALID_INPUT` | 不重试；修正计划或向用户澄清 |
| `NOT_FOUND` | 若可能是歧义则重新解析目标，否则报告不可用 |
| `STALE_INPUT` / `TARGET_STALE` | 使 ContextPackage 失效并局部重建 |
| `EVIDENCE_UNAVAILABLE` | 删除依赖主张或转为档案证据缺口 |
| `BUDGET_EXHAUSTED` | 输出已确认部分与限制，不静默扩容 |
| `PROVIDER_TEMPORARY` | 按工具策略有限退避重试 |
| `PROVIDER_OUTPUT_INVALID` | 一次结构化修复，仍失败则停止 |
| `CONFIRMATION_REQUIRED` | 展示提案并进入 awaiting_user |
| `CONFIRMATION_INVALID` | 不重试写入；重新展示当前提案并签发新 Grant |
| `POLICY_BLOCKED` | 停止当前动作并记录 Guard 事件 |

工具失败不能转换成“用户不具备能力”。只有完成受限检索且来源确实不足时，业务层才可给出档案证据缺口。

## 工具评测

每个工具至少测试：正确调用、参数缺失、未知字段、越权 ID、跨 Profile、失效 revision、超预算、重复幂等键、超时、截断和提示注入文本。Agent 级评测另外统计工具选择正确率、参数有效率、无效调用率、平均调用次数和任务成功率。
