# CareerTrace

> 证据约束的岗位匹配与简历优化 Agent

- **开发周期：** 2026.07 – 2026.09
- **当前状态：** 核心功能与离线评测已完成

CareerTrace 面向岗位匹配和简历优化场景，将用户上传的简历、项目材料等内容整理为可审核的职业事实与原文证据，再结合目标 JD 生成可追溯的匹配结论和修改建议。

项目重点不是构建一个泛化聊天机器人，而是探索如何通过 **Agent 编排、分层记忆、上下文工程、生成约束和离线评测**，让简历建议既贴合岗位，又不编造用户经历。

![image-20261011133650743](/Users/kastopan/Library/Application Support/typora-user-images/image-20261011133650743.png)

## 核心能力

- 支持 DOCX、PDF、TXT、Markdown 简历与材料导入，并保留原文 Evidence。
- 从材料中提取 CareerFact，经过用户确认后进入可信职业档案。
- 解析目标 JD 的 Requirement，生成 Requirement–Fact–Evidence 匹配结果。
- 支持证据问答、定点简历修改、受控续改和整份简历 Top-K 修改规划。
- 保存 AgentRun、执行步骤、Context Package、工具调用和建议版本链。
- 对生成内容执行逐主张 Evidence Guard，处理无来源、冲突和虚构量化内容。

## Agent 设计

### 1. Workflow Agent 与工具调用

通过意图路由识别证据问答、定点修改和全局规划等任务，再使用结构化工具调用完成事实检索、Evidence 展开、Match 查询、建议生成与状态更新。模型负责理解和生成，权限、副作用及状态迁移由应用层控制。

### 2. 分层记忆与上下文工程

使用 `CareerFact – Evidence – Requirement – Match` 分离事实、原文来源、岗位要求和相关性判断；通过会话焦点、Context Package 与建议版本链复用任务上下文，避免将完整聊天记录直接作为长期记忆。

### 3. Grounded Generation 与 Guardrails

Evidence Guard 对生成文案中的事实主张执行 `Fact → Evidence` 来源核验，并根据校验结果执行放行、安全重写或阻断。无法从已确认事实和有效证据中得到支持的经历、技术与量化结果不得直接交付。

### 4. 约束驱动的全局规划

根据 JD Requirement 与 Match 选择高优先级修改位置，并通过 Requirement 合并、事实曝光去重、冲突检测和字符预算约束生成整份简历修改计划。

## 系统流程

```mermaid
flowchart LR
    A[简历与项目材料] --> B[材料解析]
    B --> C[Evidence]
    C --> D[CareerFact 提取与审核]
    E[目标 JD] --> F[Requirement 解析]
    D --> G[Fact / Evidence 检索]
    F --> H[岗位匹配 Match]
    G --> H
    H --> I[Career Copilot]
    I --> J[证据问答]
    I --> K[定点修改]
    I --> L[全局规划]
    J --> M[Evidence Guard]
    K --> M
    L --> M
    M --> N[可追溯建议与版本链]
```

## 离线评测

项目构建了包含 **12 个任务、24 条 A/B 对照输出**的固定离线评测集，累计标注 **188 条事实主张与 21 个规划项**。评测采用匿名 A/B 标注，对比 Direct LLM Baseline 与 Career Copilot Full。

| 指标 | Direct LLM | Career Copilot | 变化 |
| --- | ---: | ---: | ---: |
| 有效任务完成率 | 33.3%（4/12） | 58.3%（7/12） | +25.0 个百分点 |
| 可追溯主张率 | 81.5%（44/54） | 100%（49/49） | +18.5 个百分点 |
| 无依据主张交付率 | 32.5%（25/77） | 0%（0/8） | -32.5 个百分点 |
| 规划约束满足率 | 16.7%（2/12） | 100%（9/9） | +83.3 个百分点 |

这些结果来自固定小样本工程评测，应结合原始计数理解，不代表线上业务指标或统计显著性结论。完整方法和结果见 [Benchmark v2](./docs/LeanEvaluation/v2/README.md) 与 [评测报告](./docs/LeanEvaluation/v2/results/20260925-135928/analysis.md)。

## 技术栈

- **后端：** Python、FastAPI、SQLAlchemy、Pydantic、Alembic
- **数据：** PostgreSQL、pgvector
- **模型：** Moonshot / Kimi（OpenAI-compatible API）
- **前端：** React、TypeScript、Vite、Ant Design、TanStack Query
- **测试与评测：** Pytest、Ruff、自定义匿名 A/B Benchmark
- **本地环境：** Docker Compose

## 项目结构

```text
CareerTrace/
├── apps/
│   ├── api/                  # FastAPI、Agent 服务、数据库迁移与评测脚本
│   └── web/                  # React Web 界面
├── docs/
│   ├── v1.0/                # 可信职业数据底座设计
│   ├── CareerCopilot/       # Agent 编排、记忆、工具与 Guard 设计
│   └── LeanEvaluation/v2/   # 固定评测集、标注规范与结果
├── infra/compose.dev.yml    # PostgreSQL / pgvector 本地环境
├── .env.example             # 环境变量模板
└── README.md
```

## 本地运行

### 1. 环境要求

- Python 3.11 或 3.12
- Node.js 20+
- Docker 与 Docker Compose
- Moonshot API Key（运行真实模型能力时需要）

### 2. 准备环境变量与数据库

```bash
cp .env.example .env
docker compose --env-file .env -f infra/compose.dev.yml up -d
```

如需调用 Kimi，请在 `.env` 中设置：

```dotenv
MOONSHOT_API_KEY=your_api_key
```

请勿提交包含真实密钥的 `.env` 文件。

### 3. 启动后端

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
fastapi dev app/main.py
```

后端默认地址为 `http://127.0.0.1:8000`，接口文档位于 `http://127.0.0.1:8000/docs`。

### 4. 启动前端

另开一个终端：

```bash
cd apps/web
npm install
npm run dev
```

前端默认地址为 `http://127.0.0.1:5173`。

## 测试

后端：

```bash
cd apps/api
pytest
```

前端：

```bash
cd apps/web
npm run lint
npm run build
```

Benchmark v2 的输入锁定、运行、匿名标注和报告生成流程见 [评测说明](./docs/LeanEvaluation/v2/README.md)。真实评测会调用模型 API 并产生费用。

## 设计文档

- [CareerTrace v1.0 数据与业务底座](./docs/v1.0/README.md)
- [Career Copilot Agent 设计](./docs/CareerCopilot/README.md)
- [精简评测与 Benchmark v2](./docs/LeanEvaluation/v2/README.md)

## 已知边界

- 当前版本聚焦单用户、本地开发和简历协作场景，不是通用聊天 Agent。
- 检索以结构化事实、证据关系和业务过滤为主，未将向量相似度作为核心卖点。
- 状态化受控续改仍是后续主要优化方向；现有评测优势集中在证据追溯、无依据内容控制与全局规划。
