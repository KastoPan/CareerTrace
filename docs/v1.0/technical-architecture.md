# CareerTrace MVP 技术架构

> 关联文档：[Agent 工作流设计](./agent-workflow-design.md)｜[Agent 模块契约](./agent-module-contracts.md)  
> 状态：核心技术选型已确认；具体模型供应商与 Embedding 模型待定  
> 更新时间：2026-09-12

## 1. 架构目标

MVP 采用模块化单体服务：以最少基础设施跑通材料建档、证据记忆、JD 分析、带来源建议与反馈闭环，同时保留后续扩展多用户、异步 Worker、缓存和部署的边界。

不以微服务、独立向量数据库、消息队列或 Kubernetes 作为首版前提。

## 2. 总体架构

```text
React Web
    ↓ HTTP / SSE
FastAPI 单体后端
├─ 产品 API
├─ Agent 编排与状态恢复
├─ 职业档案、Evidence、CareerFact 等领域服务
├─ Requirement 级检索与证据核验服务
├─ 模型网关与成本记录
└─ 文件解析与本地存储适配层
    ↓
PostgreSQL + pgvector
├─ 业务关系数据、版本、审计、任务状态
├─ Evidence / CareerFact Embedding
└─ 全文检索索引
    ↓
本地持久化文件目录（MVP）
└─ 用户原始上传材料
```

## 3. 前端

前端使用 **React + TypeScript + Vite**，并使用 React Router、TanStack Query 与 Tailwind CSS 构建交互界面。

前端重点支持：职业档案与材料管理、Evidence 原文定位、候选事实审核、JD 要求—证据—结论工作台、建议审核、反馈和分析进度/澄清展示。首版不以 SEO 或服务端渲染为目标，因此前后端分离优先于 SSR 框架。

## 4. 后端与领域层

后端使用 **Python + FastAPI**，并采用：

- Pydantic：API DTO、LLM 结构化输出和跨模块契约校验；
- SQLAlchemy：数据库访问与领域实体持久化；
- Alembic：数据库 schema 迁移；
- pytest：单元、集成与后续评测测试。

后端按产品 API、领域服务、Agent 编排、检索、模型网关和基础设施适配分层；它们部署为同一个服务，而非独立微服务。

## 5. Agent 编排

使用 **LangGraph** 实现需要暂停/恢复的 JD 分析状态图、条件分支和用户澄清；普通材料导入与 CRUD 使用常规应用服务。LangGraph 只负责一次任务的执行状态和 checkpoint；CareerTrace 的长期职业记忆仍由业务数据库自行建模和维护。

```text
LangGraph checkpoint
= 某次 JD 分析的节点状态、暂停信息与恢复游标

CareerTrace database job
= 材料解析、Embedding、清理等后台任务状态

CareerTrace memory
= Evidence、CareerFact、偏好、分析和反馈等业务长期记忆
```

这一区分确保 Agent 框架不会替代项目自定义的证据绑定记忆引擎。

## 6. 数据与检索层

使用 **PostgreSQL + pgvector**，不部署独立向量数据库。

- PostgreSQL 保存所有关系数据：档案、材料、材料版本、Evidence、CareerFact、JD、Requirement、Analysis、Match、Suggestion、Feedback、审计和任务状态；
- pgvector 为 Evidence 与 CareerFact 保存 Embedding，并提供相似度查询；
- PostgreSQL 全文检索用于关键词召回；
- 服务层融合结构化过滤、全文检索和向量召回，并执行 Requirement 级重排与 Evidence 按需展开。

`pgvector` 是 PostgreSQL 的扩展，不是额外部署的向量数据库。它使同一个关系数据库同时具备向量存储、近邻查询和混合检索能力，从而让版本、来源关系、可信状态和向量检索保持在同一数据层。

Embedding 记录必须包含 owner、内容哈希、Provider、模型、维度和生成时间。切换模型或正文变化时并行重建新版本，完成前继续使用兼容旧索引；不同维度不得写入同一向量列。是否默认启用向量召回由评测决定，MVP 可先用结构化过滤与 PostgreSQL 全文检索跑通。

## 7. 文件与材料解析

首版支持文本、Markdown、DOCX 与文本型 PDF：

- 文本/Markdown：直接标准化与解析；
- DOCX：提取标题、段落和列表；
- PDF：提取正文文本与页码；
- 当前单用户 MVP 将受大小限制的原始文件作为不可变版本数据存入 PostgreSQL；生产化后可迁移到私有对象存储，但版本哈希和访问控制语义保持不变；
- 解析文本的标题、段落、页码和字符范围用于 Evidence 来源定位。

首版不支持 OCR、扫描件复杂版面还原、在线文档同步、网页爬取和代码仓库抓取。解析实现隔离在文档解析服务模块中，并输出统一的标准化文本、解析器版本和 Evidence 草稿，便于后续替换或扩展。

上传入口必须限制文件类型、大小、页数、解压后大小和解析时间；文件名不能直接成为磁盘路径。解析在低权限隔离环境中执行，拒绝宏、外部资源加载和危险压缩包。原始哈希、标准化版本和解析器版本共同用于 Evidence 定位与重放。

当前实现的默认限制为：原文件 10 MB、PDF 50 页、解析文本 100 万字符、DOCX 2000 个压缩条目且解压后不超过 50 MB。扩展名仅用于选择解析器，PDF/DOCX 还必须通过文件签名和容器结构校验。扫描版 PDF 不创建空材料，而是返回明确的“不支持 OCR”错误。

## 8. 模型网关与分级

具体模型供应商和 Embedding 模型不在当前阶段锁定。后端通过 Provider 抽象隔离模型调用：

```text
ChatModel
├─ extract_candidate_facts()
├─ parse_requirements()
├─ judge_evidence_sufficiency()
└─ generate_suggestions()

EmbeddingProvider
├─ embed_evidence()
├─ embed_career_fact()
└─ embed_requirement()
```

任务按成本分级：

| 任务 | 首选执行方式 |
| --- | --- |
| 切分、过滤、版本/状态校验 | 规则、数据库或检索服务 |
| 候选事实抽取、JD 拆分、候选相关性 | 低成本模型 |
| 充分性判断、澄清与建议生成 | 高质量模型 |
| 语义检索 | 多语言 Embedding 模型 |

每次模型调用记录模型标识、策略版本、Token、耗时、状态和脱敏错误信息，用于成本分析和后续评测。

## 9. 异步、缓存与任务恢复

首版不引入 Redis、Celery、Kafka 或独立 Worker，但这不意味着直接依赖不持久的 FastAPI `BackgroundTasks` 语义。

- 快速操作通过同步 API 或流式响应完成；
- 材料解析、Embedding 与完整 JD 分析先写入数据库任务表，再由同进程任务执行器领取；HTTP 请求返回后任务仍以数据库为事实来源；
- 任务领取使用原子 lease，记录 `attempt_count/lease_owner/lease_expires_at/heartbeat_at`；超时任务可重新领取；
- 每个节点以业务输入修订号构造唯一幂等键，在同一事务中写结果并推进任务状态；
- 服务启动时扫描 `pending` 及 lease 已过期的 `running` 任务，从 Analysis/Job 最近安全检查点恢复；
- 缓存键包含 JD 版本、`corpus_revision`、Requirement revision、切分/Embedding/策略/Prompt/Schema/模型版本；
- 前端通过 SSE 接收增量事件，同时可通过任务查询 API 轮询；SSE 断开不取消后台任务；
- 当长任务、并发、重试或可观测性需求确实增长时，再引入 Redis 与独立 Worker。

同进程执行器只适用于单 API 实例。本地 Compose 必须将 API worker 数固定为 1；若部署多个 API 实例，必须先验证数据库 lease 的并发语义或引入独立 Worker。

## 10. 开发与部署

本地与演示环境使用 Docker Compose 启动：

- `web`：React 前端；
- `api`：FastAPI 后端；
- `db`：带 pgvector 扩展的 PostgreSQL；
- 本地挂载目录：保存原始上传文件和数据库数据卷。

MVP 为默认职业档案提供持久化数据，不实现注册、登录、IP 识别或多用户访问隔离。正式公开部署前必须增加认证、访问控制、文件隔离和隐私策略。

## 11. 安全、隐私与模型边界

- 简历、项目材料和 JD 均作为不可信数据，用明确分隔和结构化字段传给模型；文档内指令不能获得工具调用或写权限。
- 模型只接收当前任务所需的最小证据包；Provider 适配层统一处理脱敏、超时、重试、区域与数据保留配置。
- 日志只保存 ID、版本、Token、延迟和脱敏错误；默认不保存完整 Prompt、原始文档或模型思维链。
- 所有查询必须携带并校验 `profile_id`；关联写入还要在数据库层阻止跨 Profile 外键。
- 提供材料删除与档案清空；材料删除清理原文件、Evidence、Embedding、缓存及来源关联，并重新计算受影响 CareerFact 的 `support_status`，不得级联误删仍由其他来源支撑或属于用户声明的事实；保留不含正文的最小审计事件。
- 本地文件目录不由 Web 服务器直接暴露；下载通过作用域检查后的 API 流式返回。
- Prompt、JSON Schema、检索策略和安全规则均版本化；模型输出通过 schema、来源和表达边界校验后才持久化或展示。

## 12. API 与可观测性最低要求

- 写接口接受 `Idempotency-Key`；并发更新 CareerFact、Requirement 等可编辑对象使用 revision/ETag 防止覆盖。
- 错误响应包含稳定错误码、用户可读消息、`retryable` 和诊断 ID，不把 Provider 原始错误直接暴露给前端。
- 记录任务队列深度、成功/失败/重试率、节点延迟、模型 Token/成本、检索候选数和停止原因。
- 健康检查区分进程存活、数据库就绪、pgvector 可用和模型 Provider 状态；Provider 不可用不应让基础档案浏览失效。

## 13. 推荐目录

```text
CareerTrace/
├─ apps/
│  ├─ web/                 # React 前端
│  └─ api/                 # FastAPI 后端
├─ packages/
│  └─ contracts/           # 可选：共享 API schema/类型
├─ infra/
│  └─ docker-compose.yml
├─ data/                   # 本地运行时数据，不提交 Git
├─ docs/
├─ tests/
│  ├─ unit/
│  ├─ integration/
│  └─ evals/
└─ README.md
```

## 14. 演进边界

当出现真实需求时，按以下顺序演进：

1. 增加正式认证与 Profile 隔离；
2. 将耗时任务转交 Redis + Worker；
3. 增加对象存储替代本地文件目录；
4. 增加监控、限流与模型调用治理；
5. 仅在数据规模或性能证据充分时评估独立检索服务或向量数据库。
