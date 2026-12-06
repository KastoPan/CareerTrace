# 技术选型与决策记录

> 状态：持续维护  
> 更新时间：2026-12-05

本项目沿用旧 CareerTrace 已验证的工程栈，只在新架构确有需要时调整。已接受决策不得静默改写；变化时新增决策并标注替代关系。

## 1. 已接受决策

| ID | 决策 | 理由 | 状态 |
| --- | --- | --- | --- |
| ADR-001 | 独立新项目，不修改旧 CareerTrace | 避免旧业务模型和交互流程约束新架构 | Accepted |
| ADR-002 | Python 3.11/3.12 + FastAPI 模块化单体 | 与旧项目一致，开发和测试成本低 | Accepted |
| ADR-003 | React + TypeScript + Vite | 与旧项目一致，适合三个主要页面的 MVP | Accepted |
| ADR-004 | Ant Design + TanStack Query + React Router | 复用旧项目前端经验，覆盖表单、状态和数据请求 | Accepted |
| ADR-005 | PostgreSQL 16 + SQLAlchemy + Alembic | 任务、版本、来源和报告需要关系与事务语义 | Accepted |
| ADR-006 | 不启用 pgvector，不引入向量数据库 | 当前流程不依赖向量检索，保持技术主线清晰 | Accepted |
| ADR-007 | Docker Compose 仅运行 PostgreSQL | 延续旧项目本地开发方式，FastAPI/React 本机调试更直接 | Accepted |
| ADR-008 | DOCX 使用 python-docx，PDF 使用 PyMuPDF | PyMuPDF 更适合页、block 和 bbox 来源定位 | Accepted |
| ADR-009 | LangGraph 只编排四 Agent 分析图 | 并行、fan-in、条件路由和有界循环是其适用场景；普通 CRUD 不使用 | Accepted |
| ADR-010 | ChatAnywhere 通过 OpenAI-compatible Provider Adapter 接入 | 平台可替换，Agent 不依赖特定 SDK 细节 | Accepted |
| ADR-011 | 首选 Chat Completions + JSON Schema | 初始方案；模型确定为 GPT-6.1 后改用 Responses API | Superseded by ADR-018 |
| ADR-012 | JSON Schema 不可用时允许降级 JSON object + Pydantic 重试 | 兼容不同模型线路，但仍由应用层保证契约 | Accepted |
| ADR-013 | MVP 不引入 Redis、Celery 或外部消息队列 | 先用数据库持久化任务、领取、心跳、重试和恢复 | Accepted |
| ADR-014 | 上传文件保存在本地持久化目录 | 适合单用户本地 MVP；公开部署前改对象存储和隔离 | Accepted |
| ADR-015 | 不实现登录和多租户 | 当前目标是本地或私有演示，避免认证偏离核心验证 | Accepted |
| ADR-016 | 不保存模型隐式思维链 | 运行轨迹只保留状态、结构化输出、错误和遥测 | Accepted |
| ADR-017 | 先使用同一模型完成主对比 | 隔离多 Agent 架构变量，避免模型强弱混淆实验结论 | Accepted |
| ADR-018 | 四个 Agent 初始统一使用 `gpt-6.1-terra` + Responses API | 用户已确认模型；ChatAnywhere 对 GPT-6 以后模型使用 Responses 协议 | Accepted |

## 2. 关键选型说明

### 2.1 Python 环境

项目声明：

```text
requires-python = ">=3.11,<3.13"
```

当前开发机可用 Python 3.11.16，因此 `.python-version` 使用该版本。使用标准 `venv + pip install -e ".[dev]"`，与旧项目一致。依赖范围记录在 `pyproject.toml`，正式提交前可根据本地验证结果生成锁文件。

### 2.2 后端

FastAPI 提供 HTTP API 和开发期 OpenAPI；Pydantic v2 同时用于请求、Agent 输出和配置校验；SQLAlchemy 2 与 Alembic 管理 PostgreSQL 数据和迁移。

模块化单体边界：

```text
api → services → domain/schemas
               → documents
               → providers
               → graph/agents
               → models/persistence
```

不建立四个 Agent 微服务。Agent 是同一应用中的逻辑组件，共享版本化 Schema 和任务状态。

### 2.3 前端

前端使用 React、TypeScript、Vite。Ant Design 提供上传、表单、步骤和报告 UI；TanStack Query 管理服务器状态；React Router 管理简历库、新建分析和报告路由。

第一版不引入 Redux；跨页面业务事实以服务端为准，局部 UI 状态由组件处理。

### 2.4 数据库与 Docker

使用官方 `postgres:16` 镜像，Compose 只提供本地数据库。选择与旧项目不同的默认端口 `54330`，避免两个项目同时运行时冲突。

不使用 pgvector，因为当前没有向量检索需求。JSONB 可以保存版本化 Agent 输出快照，但关键查询字段、状态和外键仍使用显式列。

### 2.5 文档解析

二进制文件永远不直接交给 Agent：

```text
upload → validate → hash → parse → normalize blocks → persist → Resume Analyst
```

DOCX 使用 python-docx 保留段落、列表和表格单元格；PDF 使用 PyMuPDF 保留页码、文本块和 bbox。扫描件通过“文本密度不足”等规则识别并拒绝，不在 MVP 中 OCR。

### 2.6 模型 Provider

内部协议：

```python
class ModelProvider(Protocol):
    async def generate_structured(
        self,
        *,
        messages: list[dict],
        output_model: type[BaseModel],
        temperature: float | None = None,
        request_metadata: dict | None = None,
    ) -> BaseModel: ...
```

ChatAnywhere 配置：

```text
base_url = https://api.chatanywhere.tech/v1
api_style = responses
initial model = gpt-6.1-terra
```

模型 ID 是部署配置，不写死在 Agent。所有 Agent 初期使用同一模型；后续异构模型只能作为单独实验。

### 2.7 编排与任务执行

LangGraph 表达 Resume/JD 并行、Advisor、Reviewer 条件路由和最大修订次数。数据库保存任务和节点运行事实，LangGraph state 不替代业务持久化。

MVP 由应用内执行器领取数据库任务；任务带心跳和 stale 时间，服务重启后可以重新领取。所有节点必须幂等。后续若需要多实例或更高吞吐，可把同一执行器拆成 worker，再评估队列。

## 3. 依赖策略

骨架声明兼容范围，避免无界升级：

- FastAPI `>=0.165,<1`；
- LangGraph `>=1.2,<2`；
- OpenAI Python SDK `>=3.63,<4`；
- SQLAlchemy `>=2,<3`；
- PyMuPDF `>=1.26,<2`。

前端初始版本沿用旧 CareerTrace 的已验证依赖范围。首次完成安装和空项目验证后提交 Python 与 npm 锁文件。升级依赖必须通过后端测试、前端 lint/build 和固定 Agent contract tests。

## 4. 暂不采用的技术

| 技术 | 当前不采用原因 | 重新评估条件 |
| --- | --- | --- |
| Redis/Celery | MVP 任务量小，数据库恢复足够 | 多实例执行或数据库轮询成为瓶颈 |
| pgvector/向量库 | 无检索需求 | 评测证明长简历或材料库需要语义检索 |
| OCR | 扩大文件和质量边界 | 扫描简历成为真实高频需求 |
| 微服务 | 四 Agent 共享强契约，拆分增加运维成本 | 独立伸缩或组织边界出现 |
| Kubernetes | 本地/私有演示不需要 | 明确生产部署和 SLA |
| 长期 Memory | 当前是单次分析任务 | 产品增加多轮职业档案需求 |
| 自主 Tool Calling | Agent 无需自主副作用 | 新用例有明确工具权限模型 |

## 5. 开放决策

| ID | 问题 | 最晚决策点 | 所需证据 |
| --- | --- | --- | --- |
| OPEN-002 | 应用内执行器使用启动扫描还是独立本地进程 | 实现 Orchestrator 前 | 恢复测试和开发体验 |
| OPEN-003 | 原始 JD 是否单独建版本表 | 数据库模型设计前 | 报告复现和重复分析需求 |
| OPEN-004 | 公开部署目标 | MVP 完成后 | 用户范围、隐私和运维要求 |

## 6. 当前实现状态

当前已经实现：API 路由、ORM 模型、初始迁移、Pydantic Agent Schema、DOCX/PDF 解析、ChatAnywhere Responses Provider、四个 Agent、LangGraph 编排、React 三条用户流程、离线评测入口和基础单元测试。

仍由本地运行验证覆盖的内容：真实 PostgreSQL 迁移与 CRUD、真实 ChatAnywhere 结构化输出、前端依赖安装后的 lint/build，以及使用实际简历和 JD 的端到端报告质量。

