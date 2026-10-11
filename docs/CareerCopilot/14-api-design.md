# 14：Career Copilot HTTP 与 SSE API

## 通用约定

- 基础路径：`/api/v1/copilot`；JSON 使用 `snake_case`，时间使用 RFC 3339 UTC。
- 所有写请求接受 `Idempotency-Key`；相同 key 与相同 payload 返回原结果，不同 payload 返回 `409 IDEMPOTENCY_CONFLICT`。
- 可编辑资源返回 `revision/ETag`，更新时使用 `If-Match`。
- 前端不能提交 `profile_id`；服务端从当前运行环境/身份解析并校验所有引用对象。
- 异步执行返回 `202`、`agent_run_id` 和当前状态；创建 Turn 成功不表示 Agent 已完成回答。
- 错误使用稳定 code、用户可读 message、retryable 和 diagnostic ID，不暴露模型、数据库或文件系统内部信息。

## Conversation

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/conversations` | 创建会话，可携带受信任入口上下文 |
| `GET` | `/conversations` | cursor 分页列出会话 |
| `GET` | `/conversations/{id}` | 获取标题、状态、焦点和 revision |
| `PATCH` | `/conversations/{id}` | 修改标题、归档或显式切换焦点 |
| `DELETE` | `/conversations/{id}` | 发起会话数据清理，不删除 v1.0 职业数据 |
| `GET` | `/conversations/{id}/turns` | 按 sequence cursor 获取 Transcript |

创建上下文会话示例：

```json
{
  "entrypoint": "resume_target",
  "context": {
    "analysis_id": "uuid",
    "target_material_version_id": "uuid",
    "target_locator": {
      "section": "projects",
      "entity_name": "CareerTrace",
      "item_index": 1,
      "text_hash": "sha256"
    }
  }
}
```

服务端将其视为待校验引用。校验失败可以创建会话，但焦点标为 unresolved，并要求用户重新选择。

## Turn 与 AgentRun

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/conversations/{id}/turns` | 创建用户 Turn 并启动或排队 AgentRun |
| `GET` | `/runs/{run_id}` | 获取状态、进度、预算、等待原因和错误 |
| `POST` | `/runs/{run_id}/cancel` | 请求取消非终态 Run |
| `POST` | `/runs/{run_id}/retry` | 基于当前有效输入创建关联重试 Run |
| `POST` | `/runs/{run_id}/responses` | 提交澄清/确认回答，要求 waiting token/schema |
| `GET` | `/runs/{run_id}/steps` | 获取用户可见的步骤和工具摘要 |
| `GET` | `/runs/{run_id}/context-packages` | 获取可公开的 Context Package 摘要 |
| `GET` | `/runs/{run_id}/guard-reports` | 获取 ClaimSpan、来源和处理结果摘要 |

创建 Turn：

```json
{
  "content": [{"type": "text", "text": "这条写得更保守一点"}],
  "reply_to_turn_id": "uuid-or-null",
  "client_context": {
    "suggestion_id": "uuid-or-null"
  }
}
```

响应：

```json
{
  "turn_id": "uuid",
  "sequence_no": 12,
  "agent_run": {
    "id": "uuid",
    "state": "created",
    "queue_position": 0
  }
}
```

同一 Conversation 有活动 Run 时，非澄清新消息默认排队。MVP 不在同一会话并行执行多个 Run，以避免焦点和 Suggestion revision 竞争。

## C2 建议版本与反馈

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/suggestions/{id}` | 读取建议正文、来源、当前决策和 revision |
| `GET` | `/suggestions/{id}/history` | 按旧到新返回该建议的不可变祖先版本链 |
| `POST` | `/suggestions/{id}/feedback` | 接受、编辑后接受、忽略或否决；支持 `Idempotency-Key` |

自然语言调整仍通过 `POST /copilot/conversations/{id}/turns` 进入统一 AgentRun。Conversation 焦点为 Suggestion 时，“更短”“更保守”“突出某能力”“解释原因”“换一条证据”和明确反馈进入 C2 快速路径。快捷按钮发送同样的用户消息，不绕过 Router、ToolCall、Guard 或 Trace。

每个调整版本均保存 `supersedes_suggestion_id`、`revision`、`requested_changes_json` 与 `change_summary`。只有最终 Guard 为 `pass` 的版本会替换会话焦点；目标 hash、来源状态、`corpus_revision` 或 `preference_revision` 变化时返回 stale，不接受旧建议。

## SSE 事件

```text
GET /conversations/{id}/events
Accept: text/event-stream
Last-Event-ID: <sequence_no>
```

事件包括：

```text
run.created / started / resumed / completed / failed / cancelled
step.started / completed / failed
tool.started / completed / failed
guard.completed
clarification.required
memory_proposal.created
turn.delta / turn.completed
```

每个事件包含 `id`、`conversation_id`、`agent_run_id`、`type`、`created_at` 和脱敏 payload。`turn.delta` 可短暂生成但最终 Assistant Turn 必须持久化；断线后允许从最后持久事件恢复，不能假设所有 token delta 都会补发。

SSE 断开不取消 Run。前端重连后先读取 Run/Turn 当前状态，再用 Last-Event-ID 订阅后续事件。

## MemoryProposal 与确认

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/copilot/conversations/{conversation_id}/memory-proposals` | 获取当前会话的提案、来源、revision 和状态 |
| `PATCH` | `/copilot/memory-proposals/{id}` | 用户编辑待确认 payload，旧 Grant 失效 |
| `POST` | `/copilot/memory-proposals/{id}/confirmation-grants` | 为当前 payload 签发一次性确认 Grant |
| `POST` | `/copilot/memory-proposals/{id}/confirm` | 消费 Grant 并调用 v1.0 领域服务提交 |
| `POST` | `/copilot/memory-proposals/{id}/ignore` | 追加忽略决策 |
| `POST` | `/copilot/memory-proposals/{id}/cancel` | 取消提案并撤销未消费 Grant |

确认请求：

```json
{
  "expected_revision": 2,
  "confirmation_token": "opaque-one-time-token"
}
```

Token 不出现在 URL、日志、ToolCall 摘要或模型上下文。提交成功、创建长期对象、消费 Grant 和递增 revision 在同一数据库事务中完成。

## C4 整份简历计划

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/copilot/conversations/{conversation_id}/suggestion-plans` | 获取会话内的全局计划、计划项、逐项状态和 Guard 结果 |
| `GET` | `/copilot/suggestion-plans/{plan_id}` | 获取单个计划及其生成结果 |
| `POST` | `/copilot/suggestion-plan-items/{item_id}/decisions` | 追加接受、忽略、不采用、解除冲突或局部重生成决策；要求 item revision 与幂等键 |
| `POST` | `/copilot/suggestion-plans/{plan_id}/priority-revisions` | 按完整 Item 顺序创建新 Plan，旧 Plan 不修改 |
| `GET` | `/copilot/resume-versions` | 获取可比较的简历版本 |
| `POST` | `/copilot/resume-version-comparisons` | 使用左右独立证据快照创建可审计版本比较 |

计划创建和执行仍通过 `POST /copilot/conversations/{id}/turns` 进入统一 AgentRun：

- “针对这份 JD，整份简历最值得改哪三处”创建不可变 SuggestionPlan；
- “执行整份简历计划 {plan_id}”创建新的批量执行 Run；
- 执行 Run 只处理 pending/failed Item，succeeded Item 不重复生成；
- 每个 Item 独立保存 ContextPackage、Suggestion、GuardReport、状态与错误码。

C4.2 起 HTTP 响应返回实际 `dedupe_group`、`conflict_status`、单项预算和总预算。`needs_user_choice` 项不能直接生成；客户端必须让用户显式选择。C4.3 的优先级调整返回新 Plan，并通过 `supersedes_plan_id` 保留审计链。

## Trace 可见性

普通用户可读取：

- 公开计划步骤；
- 工具名、用途、状态、耗时和返回对象数量；
- 失败工具的稳定错误码、用户可读信息和 `retryable`；
- 使用的 Fact/Evidence/Analysis 引用；
- Context 预算与停止原因；
- Guard 的 ClaimSpan、verdict、reason code 和来源。

API 不返回：

- system/developer prompt；
- 模型私有 chain-of-thought；
- Provider 密钥和原始异常；
- 未脱敏的工具内部输入输出；
- 其他 Profile 数据。

## 材料与目标岗位删除

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `DELETE` | `/materials/{material_id}` | 隐藏材料并事务性清理版本、Evidence、抽取记录及受影响的分析、Match、Suggestion、Plan |
| `DELETE` | `/job-descriptions/{job_id}` | 事务性清理 JD 版本、Requirement 及其分析、Match、Suggestion、Plan |

删除期间如果仍有 AgentRun 正在执行，接口返回 `409`，避免执行过程读取到一半被清理的上下文。
响应返回各类派生对象的删除数量、失去唯一证据而进入 `needs_review` 的 Fact ID，以及被解除失效焦点的 Conversation ID。
历史 Turn、AgentRun、Step、ToolCall 和 Event 作为审计轨迹保留，不再允许通过已删除对象继续生成。

## 状态与错误

| HTTP/code | 场景 |
| --- | --- |
| `400 INVALID_INPUT` | 消息为空、非法 content block |
| `404 NOT_FOUND` | 对象不存在或不属于当前 Profile |
| `409 STALE_INPUT` | revision、locator 或 text hash 已变化 |
| `409 RUN_ALREADY_ACTIVE` | 不允许的并行运行请求 |
| `409 IDEMPOTENCY_CONFLICT` | 相同 key 对应不同 payload |
| `410 CONFIRMATION_EXPIRED` | Grant 已过期/消费/撤销 |
| `422 UNSUPPORTED_TASK` | 超出 Career Copilot 产品边界 |
| `429 BUDGET_EXCEEDED` | 会话或任务预算/限流触发 |
| `502 PROVIDER_FAILED` | Provider 不可用且已停止重试 |

Provider 失败、工具失败和预算未执行都不是“档案证据缺口”。

## 契约测试

- OpenAPI 从 Pydantic DTO 生成，前端类型自动生成；模型 Tool Schema 与 HTTP DTO 分离。
- 测试创建/分页/归档、幂等重放、revision 冲突、Run 排队、取消、恢复、SSE 续传和错误映射。
- 对所有上下文引用测试伪造 ID、跨 Profile、对象已删除和版本已失效。
- 对确认接口测试 token 泄漏、篡改、重放、过期、并发消费和事务回滚。
