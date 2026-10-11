# CareerTrace MVP API 设计

> 状态：逻辑契约；M2 事实账本基础接口已实现  
> 更新时间：2026-09-14

## 1. 通用约定

- 基础路径：`/api/v1`；JSON 字段使用 `snake_case`，时间为 RFC 3339 UTC。
- MVP 后端从服务端配置解析 `default_profile`，客户端不得通过修改 `profile_id` 访问其他档案。
- 所有写请求接受 `Idempotency-Key`；重复 key + 相同请求体返回原结果，重复 key + 不同请求体返回 `409 IDEMPOTENCY_CONFLICT`。
- 可编辑资源响应返回 `revision`/`ETag`；更新请求使用 `If-Match`，版本冲突返回 `409 STALE_INPUT`。
- 创建返回 `201`，异步创建返回 `202` 和 Job，删除清理返回 `202`，幂等删除已完成资源返回 `204`。
- 列表采用 cursor 分页：`items`, `next_cursor`；默认 20，最大 100。排序必须稳定并包含 ID 作为最后排序键。

成功响应：

```json
{
  "data": {},
  "meta": {"request_id": "uuid", "schema_version": "v1"},
  "warnings": []
}
```

错误响应：

```json
{
  "error": {
    "code": "STALE_INPUT",
    "message": "档案已更新，请刷新后重试。",
    "retryable": false,
    "diagnostic_id": "uuid",
    "details": {}
  }
}
```

## 2. 核心端点

### Profile 与材料

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/profile` | 获取默认档案、`corpus_revision`、`preference_revision` 和统计 |
| DELETE | `/profile` | 发起档案清空任务 |
| GET/POST | `/materials` | 列表/创建材料并上传首个版本 |
| GET/PATCH/DELETE | `/materials/{material_id}` | 详情、重命名/状态更新、删除 |
| POST | `/materials/{material_id}/versions` | 创建不可变新版本并触发解析 |
| GET | `/materials/{material_id}/versions` | 查看版本历史 |
| GET | `/material-versions/{version_id}` | 获取解析状态、结构和原文元数据 |
| GET | `/material-versions/{version_id}/source` | 经作用域检查后下载上传的原文件；粘贴文本版本返回 `404` |
| POST | `/material-versions/{version_id}/retry` | 对失败版本创建新的解析 Job |

上传使用 `multipart/form-data`；粘贴文本与文件二选一。服务端嗅探实际类型，不只相信扩展名/MIME。

当前已实现的 `POST /materials` 接受 `display_name`、`kind`，以及二选一的 `content` 或 `file`。文件支持 `.docx`、`.pdf`、`.txt`、`.md`、`.markdown`；旧版 `.doc`、加密文件、含宏 DOCX、扫描型 PDF 和超过限制的文件返回 `422`，且不创建部分材料。成功导入会递增 `profile.corpus_revision`。

### Evidence 与 CareerFact

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/evidence` | 按材料、版本、状态、引用对象筛选 Evidence |
| GET/PATCH | `/evidence/{evidence_id}` | 详情；只允许修改 `enabled` |
| GET | `/evidence/{evidence_id}/usages` | 反查事实、Match 和 Suggestion |
| GET | `/career-facts` | 按项目、类型、`review_status`、`support_status` 和启用状态筛选 |
| POST | `/career-facts` | 新建用户手动声明 |
| GET/PATCH | `/career-facts/{fact_id}` | 查看或带 revision 编辑/停用事实 |
| POST | `/career-facts/{fact_id}/reviews` | 确认、编辑确认或否决并追加审核记录 |
| GET | `/career-facts/{fact_id}/history` | 查看版本、审核和关系历史 |

完整批量审核的长期契约将在后续支持逐项幂等结果。当前 MVP 仅提供安全的原子化“批量确认候选事实”：若有任一事实不存在、修订已变化或已不再是候选状态，整批不执行，要求用户刷新后重试。

### 当前 M2 已实现的最小接口

以下接口用于先验证事实、证据与人工审核的可信链路；它们尚未实现分页、`ETag` 或通用幂等键，后续会与上方完整契约收敛。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/career-facts/manual` | 创建一条用户手动确认的事实；可选关联 Evidence |
| POST | `/career-facts/candidates` | 创建一条材料抽取候选事实；仅作 M2 测试入口，后续由 LLM 抽取服务在内部调用 |
| GET | `/career-facts` | 获取事实摘要；可按 `review_status` 筛选 |
| GET | `/career-facts/{fact_id}` | 获取事实与其 Evidence 支持关系 |
| POST | `/career-facts/{fact_id}/reviews` | 通过 `confirm`、`edit_confirm`、`reject` 追加审核记录 |
| POST | `/career-facts/batch-confirmations` | 原子化确认一批候选事实；每项必须携带 `fact_id` 和 `revision` |
| PATCH | `/career-facts/{fact_id}` | 启用或停用事实 |
| POST | `/material-versions/{material_version_id}/fact-extractions` | 对该版本已启用 Evidence 调用 Provider，创建并返回候选事实与抽取运行记录 |

审核和启停请求均须携带当前 `revision`。若版本已变化，接口返回 `409`，防止旧页面的操作覆盖较新的审核结果。`reject` 会同时停用事实；已否决事实不能通过启停接口恢复，必须由后续明确的重新确认流程处理。

### JD、分析与建议

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET/POST | `/job-descriptions` | 列表/创建 JD 与首个快照 |
| POST | `/job-descriptions/{id}/versions` | 创建 JD 新快照 |
| GET | `/job-description-versions/{id}/requirements` | 获取 Requirement |
| PATCH | `/requirements/{id}` | 带 revision 修改、忽略或恢复 Requirement |
| POST | `/analyses` | 固定输入快照并创建分析 Job |
| GET | `/analyses/{id}` | 获取状态、概览、修订与失效信息 |
| GET | `/analyses/{id}/matches` | 获取逐项 Match、来源和待澄清项 |
| POST | `/analyses/{id}/clarifications` | 提交答案；默认仅当前分析，可选保存为用户声明 |
| POST | `/analyses/{id}/cancel` | 请求取消非终态分析 |
| POST | `/analyses/{id}/rerun` | 基于当前档案和策略创建新 Analysis，不覆盖旧结果 |
| GET | `/analyses/{id}/suggestions` | 获取全局整合后的建议 |
| POST | `/suggestions/{id}/feedback` | 确认、编辑确认、否决或忽略 |

创建 Analysis 必须提供 `jd_version_id` 和 `target_material_version_id`。后端保存当时的 `corpus_revision`、Requirement revisions、策略和模型配置，返回 `analysis_id` 与 `job_id`。

### Job 与事件

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/jobs/{job_id}` | 获取状态、进度、错误和可否重试 |
| POST | `/jobs/{job_id}/retry` | 为可重试失败创建新 attempt |
| GET | `/jobs/{job_id}/events` | SSE 增量事件；支持 `Last-Event-ID` |

SSE 事件类型：`job.started`、`step.started`、`step.completed`、`clarification.required`、`job.completed`、`job.failed`、`job.cancelled`。事件包含持久化递增 ID；断线重连可以补发，SSE 连接生命周期不控制 Job 生命周期。

## 3. 资源展开与来源表示

列表默认只返回摘要，使用受限 `include` 展开，例如 `include=sources,locator`；禁止任意 GraphQL 式深层展开导致无界查询。

关键主张的来源统一表示为：

```json
{
  "source_kind": "material_evidence",
  "evidence_id": "uuid",
  "fact_id": "uuid-or-null",
  "review_status": "confirmed",
  "support_status": "valid",
  "support_type": "direct",
  "claim_span": {"start": 0, "end": 18}
}
```

`source_kind` 还可为 `user_declaration`、`current_clarification`。客户端必须显示不同标签，不能把它们统一渲染成“已验证”。

## 4. 失效、删除与权限语义

- 历史 Analysis 可读，但输入变化后返回 `stale=true` 和具体原因；历史 Suggestion 不再允许新增接受反馈。
- 删除材料后立即从新查询和检索中隐藏，异步清理该材料的文件、版本、Evidence、Embedding、缓存和来源关联；Job 可查询清理状态。
- 材料删除不级联删除 CareerFact。清理任务必须重算受影响事实的 `support_status`，并在同一业务提交中递增 `corpus_revision`；仍由其他有效 Evidence 或用户声明支撑的事实保持可用。
- 任一不存在或不属于当前 Profile 的资源统一返回 `404`，避免泄露其他档案 ID 是否存在。
- 下载和原文接口设置 `Cache-Control: private, no-store`；响应不包含服务器真实文件路径。

## 5. 契约测试

- OpenAPI 是 HTTP 契约的生成物，Pydantic schema 是单一代码来源；前端类型由 OpenAPI 自动生成，不手工维护重复 DTO。
- 为每个端点测试成功、schema 错误、幂等重放、revision 冲突、跨 Profile、已删除、失效和 Provider 失败路径。
- 模块内部 schema 与公开 API schema 分离；不得把模型原始输出直接作为 API 响应。
