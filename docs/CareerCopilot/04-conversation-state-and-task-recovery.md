# 04：多轮状态与任务恢复

## 持久化对象

```text
Conversation       会话容器与用户可见标题
ConversationTurn   一轮用户/Agent 消息及引用摘要
AgentRun           一次可恢复任务执行
AgentStep          路由、计划、检索、工具、校验等步骤
ToolCall           工具名、输入摘要、输出摘要、耗时、错误
ContextPackage     本次模型实际使用的上下文清单与预算
MemoryProposal     待用户确认的事实或偏好写入提案
```

`Conversation` 不是事实记忆；`AgentRun` 不是普通日志。两者共同支持用户离开后重新进入、查看任务进度、回答澄清并从安全恢复点继续。

## AgentRun 状态

| 状态 | 含义 | 可迁移到 |
| --- | --- | --- |
| `created` | 已创建、未路由 | routing, cancelled |
| `routing` | 判断任务类型 | planning, responding, failed |
| `planning` | 生成结构化计划 | retrieving, executing, awaiting_user, failed |
| `retrieving` | 正在组装上下文 | executing, validating, awaiting_user, failed |
| `executing` | 调用业务工具 | retrieving, validating, awaiting_user, failed |
| `validating` | 校验来源与边界 | responding, awaiting_user, failed |
| `awaiting_user` | 等待澄清或确认 | planning, retrieving, executing, validating, cancelled |
| `responding` | 生成用户可见回答 | completed, failed |
| `completed/failed/cancelled` | 终态 | 不可直接重入 |

恢复不是把旧 prompt 原样再发一次。恢复时必须读取最新实体 revision；若用户已在工作台修改事实、Evidence 或 Requirement，则使旧 Context Package 失效，并重建受影响步骤。

`resumed` 是状态迁移事件，不是持久化状态。AgentRun 保存 `resume_target_step`、`waiting_reason` 和 `waiting_payload_schema`；用户回复后校验输入，再进入相应执行状态。

## 澄清与确认例子

```text
发现证据缺口
→ awaiting_user：询问项目、职责、指标或原始材料
→ 用户补充
→ 记录 `run.resumed` 事件并回到 planning：提取 Candidate MemoryProposal
→ awaiting_user：展示提案并等待确认
→ 用户确认
→ 调用 v1.0 事实审核写入
→ 重跑依赖该事实的局部检索或 Match
```

每个写操作使用 revision / 幂等键；旧会话不得覆盖用户在其他页面已完成的审核。

新增表字段、唯一约束、Transcript/模型窗口/摘要边界、ConfirmationGrant 和删除语义见[Copilot 数据模型](./10-data-model.md)。
