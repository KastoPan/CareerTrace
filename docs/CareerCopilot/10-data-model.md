# 10：Career Copilot 数据模型

## 设计原则

Copilot 只新增对话、任务和审计层，不复制 CareerTrace v1.0 的 Material、Evidence、CareerFact、JD、Analysis、Match、Suggestion 与 Feedback。新增表继续携带 `profile_id`，并通过领域服务和数据库约束防止跨 Profile 关联。

所有主键使用 UUID，时间使用带时区 UTC。用户可编辑对象使用 `revision`；追加式事件不原地覆盖。包含模型输入快照的 JSONB 必须有 schema 版本。

## 复用的 v1.0 对象

| 对象 | Copilot 用途 | 使用约束 |
| --- | --- | --- |
| MaterialVersion | 指定目标简历版本 | 只读；建议必须固定版本和文本哈希 |
| Evidence | 原始来源 | 必须启用、版本有效且来源可回跳 |
| CareerFact | 结构化职业主张 | 可信通道要求 confirmed/edited_confirmed + valid + enabled |
| JDVersion / Requirement | 目标岗位和要求 | Requirement revision 变化使依赖步骤失效 |
| Analysis / Match | 已有匹配结论 | corpus revision 或输入变化时标记 stale |
| Suggestion / Feedback | 修改建议和用户决策 | 新建议追加，不覆盖历史；接受不等于修改简历 |

## 新增实体总览

| 实体 | 核心职责 | 可变性 |
| --- | --- | --- |
| `conversations` | 用户可见会话容器和当前焦点 | 标题、状态和焦点可带 revision 更新 |
| `conversation_turns` | 用户/Agent 可见消息记录 | 创建后正文不可变；可追加状态和引用 |
| `agent_runs` | 一次有目标、可暂停恢复的 Agent 执行 | 按状态机更新 |
| `agent_steps` | 路由、规划、检索、执行、校验、响应节点 | 追加 attempt；成功结果不可覆盖 |
| `tool_calls` | 工具调用及结果摘要 | 追加式 |
| `context_packages` | 某次模型调用的输入清单与预算 | 不可变、内容寻址 |
| `memory_proposals` | 待确认的事实或偏好写入提案 | 按确认状态机更新 |
| `confirmation_grants` | 一次性写入授权 | 只能消费一次 |
| `agent_run_resumptions` | awaiting_user 恢复请求的幂等记录 | 同一 profile 下幂等键唯一 |
| `preference_rules` | 用户明确确认的稳定改写偏好 | 来源提案唯一，递增 preference_revision |
| `guard_reports` / `guard_claims` | Evidence Guard 的整体判定、逐主张 verdict 与来源映射 | 追加式；修正后创建新报告 |
| `suggestion_plans` / `suggestion_plan_items` | C4 整份简历的全局建议选择、去重、冲突和篇幅分配 | 追加式；固定输入 revision 与预算 |
| `agent_events` | SSE 与审计事件 | 追加式、会话内递增序号 |

## v1.0 表的必要扩展

为了支持“指定版本、指定 bullet”的协作，需要通过新 Alembic migration 扩展现有 `suggestions`，而不是另建平行建议表：

```text
target_locator_json nullable      # 旧数据允许为空，新定点建议必填
target_text_hash nullable         # 创建时目标原文 hash
preference_revision nullable      # 生成时使用的偏好版本
revision default 1                # 并发反馈与调整
guard_status nullable             # pass/blocked/stale；旧数据可为空
requested_changes_json default [] # 本次版本响应的用户调整要求
change_summary nullable           # 展示给用户的版本变化摘要
supersedes_suggestion_id nullable # 指向上一不可变版本
```

`suggestion_feedback` 增加 `idempotency_key` 并建立 Profile 范围唯一约束。历史 v1.0 Suggestion 没有 locator 时仍可查看，但不能直接进入定点调整，必须先重新解析目标。

C2 的建议调整始终创建新行，`revision` 在同一版本链中递增。未通过 Guard 的尝试可以保留用于 Trace，但不会替换 Conversation 的当前建议焦点，也不会使上一条通过 Guard 的建议失效。

## Conversation

建议字段：

```text
id, profile_id, title, status
focus_type, focus_ref_id, focus_snapshot_json
revision, created_at, updated_at, archived_at
```

`status = active/archived/deleting`。`focus_type` 可为 `none/resume_target/analysis/match/suggestion`；焦点只是交互便利信息，每次使用前仍需重新校验引用。

一个 Conversation 可以有多个历史 AgentRun，但 MVP 同一 Conversation 最多存在一个 `running/awaiting_user` Run。用户在运行期间发送的新消息按以下顺序处理：

1. 若是当前澄清/确认的有效回答，归入当前 Run；
2. 若是取消命令，请求取消当前 Run；
3. 其他消息排队为新 Turn，当前 Run 完成或取消后再创建新 Run。

## ConversationTurn

建议字段：

```text
id, profile_id, conversation_id, sequence_no
role, content_json, delivery_status
reply_to_turn_id, agent_run_id
source_summary_json, created_at
```

`role = user/assistant/system_notice`；Tool Observation 不作为用户可见消息混入 Turn，而保存在 ToolCall 和 AgentEvent。`content_json` 支持文本、任务卡片、来源卡片、确认组件和错误提示。

同一 Conversation 的 `sequence_no` 唯一。用户消息创建后不原地编辑；“编辑并重试”创建新分支 Turn 和新 AgentRun，保留原历史。

## Transcript、模型窗口与摘要

三个概念必须分开：

- **Transcript**：ConversationTurn 形成的用户可见持久记录；
- **Model Window**：某次模型调用实际选入 ContextPackage 的最近消息；
- **Conversation Summary**：对较早 Turn 的压缩结果，包含覆盖的 sequence 范围、summary schema/prompt/model 版本和内容哈希。

保存 Transcript 不等于每次把全部聊天历史放入模型。摘要不能支撑新的职业事实，也不能替代 CareerFact/Evidence；源 Turn 变化或分支变化时摘要失效。

## AgentRun

建议字段：

```text
id, profile_id, conversation_id, trigger_turn_id
intent, goal_json, state, plan_json
current_step_key, resume_target_step
waiting_reason, waiting_payload_schema_json
budget_json, usage_json
input_revision_snapshot_json
idempotency_key, lease_owner, lease_expires_at
attempt_count, error_code, created_at, updated_at, completed_at
```

状态：

```text
created → routing → planning → retrieving → executing → validating → responding → completed
                              ↘ awaiting_user ↗
任意非终态 → failed | cancelled
```

`resumed` 只记录为 AgentEvent，不是持久状态。恢复时根据 `resume_target_step` 回到 planning/retrieving/executing/validating。

同一 `profile_id + idempotency_key` 唯一。终态不可重入；重试创建新的 attempt 或新 AgentRun，并通过 `retry_of_run_id` 关联。

`agent_run_resumptions` 记录同一 Run 的每次用户恢复输入：`agent_run_id, turn_id, idempotency_key, request_hash`。它让 `awaiting_user` 可以继续原 Trace，同时保证网络重试不会追加重复 Turn 或重复执行提案。

## AgentStep

建议字段：

```text
id, profile_id, agent_run_id
step_key, step_type, attempt_no, status
input_hash, input_revision_snapshot_json
plan_summary_json, output_summary_json
started_at, completed_at, error_code
```

`step_type = route/plan/retrieve/tool/guard/respond/wait`。`(agent_run_id, step_key, attempt_no)` 唯一；相同 input hash 已成功的幂等步骤优先复用。保存公开计划摘要，不保存模型私有 chain-of-thought。

## ToolCall

建议字段：

```text
id, profile_id, agent_run_id, agent_step_id
tool_name, tool_version, permission_level
input_json_redacted, input_hash
output_json_redacted, output_hash
status, side_effect_committed
idempotency_key, confirmation_grant_id
latency_ms, error_code, created_at, completed_at
```

写工具的 `idempotency_key` 唯一。摘要必须保留可解释性但不复制整份简历/JD；完整业务数据仍以 v1.0 对象为事实来源。

## ContextPackage

建议字段：

```text
id, profile_id, agent_run_id, agent_step_id
schema_version, package_hash
intent, task_json, public_plan_summary
conversation_window_json, conversation_summary_ref
fact_refs_json, evidence_refs_json
analysis_refs_json, preference_refs_json
target_context_json
prompt_version, model_config_json
budget_json, token_estimate, stop_reason
created_at
```

ContextPackage 创建后不可变；`package_hash` 对规范化内容计算。Fact 引用保存 ID + revision + review/support/enabled 快照，Evidence 保存 ID + text hash，目标上下文保存 MaterialVersion + locator + current text hash。

它保证输入可重建和决策可审计，不保证非确定性模型逐字复现。

## MemoryProposal

建议字段：

```text
id, profile_id, conversation_id, agent_run_id
proposal_type, payload_json, rationale
source_turn_ids_json, evidence_ids_json
status, revision, expires_at
confirmation_grant_id
result_object_type, result_object_id
created_at, decided_at
```

`proposal_type = career_fact/preference_rule`。

状态：

```text
draft → pending_confirmation → confirmed | edited_confirmed | ignored | expired | cancelled
```

模型只能创建 draft/pending proposal。进入 confirmed/edited_confirmed 必须有用户动作和有效 ConfirmationGrant；确认后通过 v1.0 领域服务创建或审核事实/偏好，记录结果对象 ID。对话文本、Suggestion 草稿和模型判断不能绕过 Proposal 直接写入长期记忆。

## ConfirmationGrant

建议字段：

```text
id, profile_id, proposal_id
allowed_action, payload_hash
issued_for_turn_id, expires_at
consumed_at, revoked_at, nonce
```

Grant 由服务端在向用户展示完整提案后签发，只能用于指定 proposal、action 和 payload hash；修改提案正文后必须重新签发。过期、撤销、已消费或 Profile 不一致时拒绝写入。

## PreferenceRule

```text
id, profile_id, rule_text, scope_json
enabled, revision, source_proposal_id
created_at, updated_at
```

每条规则必须来自唯一的已确认 MemoryProposal。写入时递增 `profiles.preference_revision`；生成 Suggestion 时只读取 enabled 规则，将具体规则 ID/revision 写入 `ContextPackage.preference_refs_json`，而不是只保存一个全局 revision。

## GuardReport、GuardClaim 与来源

`guard_reports` 建议字段：

```text
id, profile_id, agent_run_id, agent_step_id
target_type, target_ref_id, context_package_id
guard_version, overall_status, rewrite_attempt
input_hash, created_at
```

`guard_claims` 建议字段：

```text
id, profile_id, guard_report_id
start_offset, end_offset, claim_text_hash
claim_type, requested_strength, verdict, max_strength
reason_code, safe_rewrite_constraint
```

`guard_claim_sources` 使用 `(guard_claim_id, source_type, source_ref_id)` 唯一键，记录 `supporting/conflicting` 角色。为避免删除请求后继续保留隐私正文，默认只保存 claim hash 和必要的短摘要；完整文本属于生成的 Turn/Suggestion。

一次修正生成新的 GuardReport，并通过 `supersedes_report_id` 关联原报告。不能原地把失败 verdict 改为通过。

## SuggestionPlan

`suggestion_plans` 建议字段：

```text
id, profile_id, agent_run_id, analysis_id
target_material_version_id, target_content_hash
corpus_revision, preference_revision
policy_version, budget_json, status
input_snapshot_json, created_at
```

`suggestion_plan_items` 保存目标 locator、当前文本 hash、关联 Requirement/Match、Fact/Evidence 来源、优先级、字符预算、去重组、冲突状态和计划动作。一个 Item 可以服务多个 Requirement，关系使用关联表，不在 JSONB 中隐藏需要反向查询的来源。

C4.1 为计划项补充 `primary_match_id`、`target_evidence_id`、`suggestion_id`、`status`、`guard_status` 和 `error_code`。`suggestion_plan_item_requirements` 显式保存 Item、Requirement 与 Match 的对应关系。C4.2 允许共享 Fact 且表达边界兼容的 Requirement 合并；`dedupe_group` 表示事实曝光组，`conflict_status=needs_user_choice` 会阻止生成，直到用户明确保留该项。

C4.3 增加 `suggestion_plan_item_decisions` 追加式决策历史。Item 上的 `current_decision`、`decision_revision` 和 `decision_note` 只是当前投影；局部重生成把 Item 恢复为 pending，新的 Suggestion 通过 `supersedes_suggestion_id` 连接旧版本。优先级调整复制 Plan 与 Item 并设置 `supersedes_plan_id`，旧计划不可变。

`resume_version_comparisons` 分别保存左右版本的 `content_hash` 和 Evidence 引用快照，禁止跨版本混用上下文；结果只保存结构化新增、删除、未变块和字符变化，不把比较操作解释成“新版本一定更好”。

Plan 创建后不可变；重新规划创建新 Plan，并记录 `supersedes_plan_id`。局部 Suggestion 必须能够回溯到其 PlanItem；全局整合不能提升 Match 的表达边界。

## AgentEvent 与 SSE

建议字段：

```text
id, profile_id, conversation_id, agent_run_id
sequence_no, event_type, payload_json_redacted, created_at
```

`(conversation_id, sequence_no)` 唯一。事件类型包括 run/step/tool/guard/wait/response 的 started、completed、failed，以及 `run.resumed`。SSE 使用事件 ID 支持断线续传；连接断开不取消 AgentRun。

## 版本失效规则

以下变化只重跑依赖步骤，不默认重跑整个 AgentRun：

| 变化 | 失效范围 |
| --- | --- |
| `corpus_revision` 改变 | Fact/Evidence 检索、Guard、建议生成 |
| `preference_revision` 改变 | 建议计划与文案生成；通常不影响事实检索 |
| Requirement revision 改变 | 相关 Match、建议计划与文案 |
| 目标文本 hash 改变 | 目标解析、建议计划与文案 |
| Prompt/Schema/Tool version 改变 | 新 Run 使用新版本；历史 Run 保留旧版本解释 |

恢复前比较 `input_revision_snapshot_json`。如果无法安全局部重建，旧 Run 转为 failed/stale，并从同一 Conversation 创建新 Run。

## 删除与隐私

- 删除 Conversation 删除用户可见 Turn、Run、Step、ToolCall、ContextPackage、Proposal 和 Event；不会自动删除其引用的 v1.0 职业数据。
- 删除 Material 会清理其版本、Evidence、抽取运行和相关分析派生物；仍有其他有效 Evidence 的 CareerFact 保留。
- 失去唯一 Evidence 的未审核抽取事实随材料删除；已确认或用户声明的事实转为 `needs_review`、停止参与新生成，等待用户复核。
- 删除 JobDescription 会清理 JD 版本、Requirement 和对应的 Analysis、Match、Suggestion、SuggestionPlan，不影响简历与职业事实。
- 被删除资源关联的 Conversation 解除 focus 并保留历史 Run/Step/ToolCall/Event；历史 ContextPackage 只作为不可继续执行的审计快照。
- 普通日志不保存 Turn 全文、Evidence 全文、模型原始 Prompt、确认令牌或服务器文件路径。
- Transcript 属于用户数据；公开部署前必须支持导出、删除、保留期限和备份清理。

## 推荐索引

- `conversation_turns(conversation_id, sequence_no)`；
- `agent_runs(conversation_id, state, created_at)`；
- `agent_runs(profile_id, idempotency_key)` 唯一；
- `agent_steps(agent_run_id, step_key, attempt_no)` 唯一；
- `tool_calls(agent_run_id, created_at)`；
- `context_packages(agent_run_id, agent_step_id)`；
- `memory_proposals(conversation_id, status, created_at)`；
- `guard_reports(agent_run_id, created_at)`；
- `guard_claims(guard_report_id, verdict, reason_code)`；
- `suggestion_plans(analysis_id, created_at)`；
- `suggestion_plan_items(suggestion_plan_id, priority)`；
- `agent_events(conversation_id, sequence_no)` 唯一。
