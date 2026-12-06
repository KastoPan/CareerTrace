# CareerTrace Multi-Agent

基于多智能体协作的简历–JD 能力对齐与职业建议系统。

CareerTrace Multi-Agent 将简历事实抽取、岗位要求拆解、能力对齐和结果评审分配给四个专业
Agent，并通过原文证据引用与有界修订机制生成可追溯的分析报告。系统只判断“当前简历是否
体现某项能力”，不会把未出现的信息推断为候选人不会，也不会自动编造项目经历。

## 功能演示

系统提供从简历管理、JD 输入、Multi-Agent 执行到报告持久化的完整使用流程。点击图片可
查看原始尺寸。

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>1. 上传并管理简历</strong><br><br>
      <a href="docs/images/resume-library.png">
        <img src="docs/images/resume-library.png" alt="简历库：上传、解析和管理简历">
      </a><br>
      上传 DOCX 或具有文字层的 PDF，查看解析状态并管理已上传简历。
    </td>
    <td width="50%" valign="top">
      <strong>2. 创建分析任务</strong><br><br>
      <a href="docs/images/create-analysis.png">
        <img src="docs/images/create-analysis.png" alt="新建分析：选择简历并输入目标 JD">
      </a><br>
      选择已解析的简历、粘贴目标 JD，提交 Multi-Agent 分析任务。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>3. 查看实时执行进度</strong><br><br>
      <a href="docs/images/analysis-progress-1.png">
        <img src="docs/images/analysis-progress-1.png" alt="分析运行中：Agent 节点进度与遥测记录">
      </a><br>
      查看当前 Agent 节点、任务状态以及每个节点的 Token 和耗时。
    </td>
    <td width="50%" valign="top">
      <strong>4. 完成 Reviewer 评审</strong><br><br>
      <a href="docs/images/analysis-progress-2.png">
        <img src="docs/images/analysis-progress-2.png" alt="分析完成：四个 Agent 节点均已完成">
      </a><br>
      Resume、JD、Alignment 和 Reviewer 全部完成后进入最终报告。
    </td>
  </tr>
</table>

### 5. 查看证据可追溯的对齐报告

报告给出总体结论和需要关注的岗位要求，区分表达不足、需要核实、当前未体现和明确冲突。
每项建议可以展开查看对应的简历原文依据。

<p align="center">
  <a href="docs/images/analysis-report.png">
    <img src="docs/images/analysis-report.png" alt="简历与 JD 对齐报告" width="100%">
  </a>
</p>

### 6. 重新打开历史报告

已完成的分析任务和报告持久化到 PostgreSQL。页面刷新或服务重启后，仍可从历史报告列表
重新打开结果。

<p align="center">
  <a href="docs/images/report-history.png">
    <img src="docs/images/report-history.png" alt="历史报告列表" width="100%">
  </a>
</p>

## 核心功能

- 上传并解析 DOCX 或具有文字层的 PDF 简历；
- 将简历内容转换为带稳定 block ID 的结构化文档；
- 独立抽取简历事实与 JD 原子化要求，减少上下文相互污染；
- 对每条岗位要求给出覆盖状态、判断理由和针对性建议；
- 将候选人能力判断关联到简历原文，支持证据回溯；
- 通过 Reviewer 检查事实边界、要求遗漏、引用错误和建议合规性；
- 在固定次数内执行修订，超过上限时安全降级；
- 持久化简历、分析任务、Agent 运行记录和历史报告；
- 提供 Single-Agent Baseline 与完整 Multi-Agent 的自动化对比评测。

## Multi-Agent 工作流

```mermaid
flowchart LR
    A[简历文档] --> B[Resume Analyst]
    C[目标 JD] --> D[JD Analyst]
    B --> E[Alignment Advisor]
    D --> E
    E --> F[Reviewer]
    F -->|通过| G[最终报告]
    F -->|需要修订| E
    F -->|超过修订上限| H[安全降级报告]
```

四个 Agent 的职责如下：

| Agent | 输入范围 | 主要职责 |
|---|---|---|
| Resume Analyst | 仅简历 | 提取教育、经历、项目、技能、能力和不确定信息，并绑定原文证据 |
| JD Analyst | 仅 JD | 拆分岗位职责与任职要求，标记优先级和能力维度 |
| Alignment Advisor | 两份结构化结果 | 逐条完成能力对齐，输出状态、理由和条件式建议 |
| Reviewer | 原始输入与分析报告 | 检查无依据断言、要求遗漏、引用错误和建议边界 |

Orchestrator 负责确定性调度、状态持久化和有界循环，不计入四个 Agent。

## 判断边界

每条岗位要求会被归入以下状态之一：

| 状态 | 含义 |
|---|---|
| `explicitly_covered` | 简历原文明确覆盖要求 |
| `partially_expressed` | 存在相关事实，但范围或表达不充分 |
| `needs_verification` | 内容可能相关，但当前简历不足以确认 |
| `not_observed` | 当前简历未体现，不代表候选人不会 |
| `conflicting` | 简历中的明确事实与岗位门槛存在差距 |

系统不会将学习方向写成已有能力，也不会生成未经候选人确认的替代经历。

## 技术栈

| 领域 | 技术 |
|---|---|
| 后端 | Python 3.11/3.12、FastAPI、Pydantic、SQLAlchemy、Alembic |
| Agent 编排 | LangGraph |
| 模型接入 | ChatAnywhere OpenAI-compatible Responses API |
| 文档解析 | python-docx、PyMuPDF |
| 数据库 | PostgreSQL 16 |
| 前端 | React 19、TypeScript、Vite、Ant Design、TanStack Query |
| 质量保障 | Pytest、pytest-asyncio、Ruff、ESLint、TypeScript |

## 系统架构

```text
React Web
   │
   ▼
FastAPI ─────────────── PostgreSQL
   │                       │
   ├── Document Parser     ├── Resumes
   ├── Analysis Service    ├── Analysis Tasks
   ├── LangGraph Workflow  └── Agent Runs / Reports
   │
   ▼
ChatAnywhere Responses API
```

## 项目结构

```text
CareerTrace-MultiAgent/
├── apps/
│   ├── api/                         # FastAPI、Agent、工作流与离线评测
│   └── web/                         # React Web 应用
├── data/
│   ├── evaluation/benchmark.jsonl   # Single vs Multi 测试集
│   ├── evaluation-runs/             # 本地评测结果，不提交版本控制
│   └── uploads/                     # 本地上传文件，不提交版本控制
├── docs/
│   ├── images/                      # README 产品截图
│   ├── agent-architecture.md        # Agent 职责与数据流
│   ├── evaluation.md                # 对比评测设计
│   ├── product-scope.md             # 产品范围
│   ├── reflection.md                # Reviewer 与修订机制
│   ├── schemas.md                   # 结构化数据契约
│   └── technical-decisions.md       # 技术决策
├── infra/compose.dev.yml            # 本地 PostgreSQL 16
├── .env.example
└── README.md
```

## 快速开始

### 1. 环境要求

- Python 3.11 或 3.12；
- Node.js 与 npm；
- Docker Desktop，仅用于启动 PostgreSQL；
- 可用的 ChatAnywhere API Key。

### 2. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，至少填写：

```dotenv
CAREERTRACE_LLM_API_KEY=your_api_key
```

默认配置使用：

```dotenv
CAREERTRACE_LLM_BASE_URL=https://api.chatanywhere.tech/v1
CAREERTRACE_LLM_MODEL=gpt-6.1-terra
CAREERTRACE_LLM_API_STYLE=responses
```

请勿将真实 API Key 或 `.env` 提交到版本控制。

### 3. 启动 PostgreSQL

请先打开 Docker Desktop，然后在项目根目录运行：

```bash
docker compose --env-file .env -f infra/compose.dev.yml up -d
```

默认数据库端口为 `54330`。

### 4. 启动后端

以下命令假设已经进入并激活自己的 Python 环境：

```bash
cd apps/api
pip install -e ".[dev]"
alembic upgrade head
fastapi dev app/main.py
```

后端默认运行在 <http://127.0.0.1:8000>，健康检查地址为
<http://127.0.0.1:8000/api/v1/health>。

### 5. 启动前端

新建一个终端，在项目根目录运行：

```bash
cd apps/web
npm install
npm run dev
```

前端默认运行在 <http://127.0.0.1:5173>。

## 测试

后端：

```bash
cd apps/api
pytest
ruff check .
```

前端：

```bash
cd apps/web
npm run lint
npm run build
```

## Single-Agent vs Multi-Agent 评测

项目提供相同模型、输入和输出 Schema 下的 Single-Agent Baseline 与完整 Multi-Agent
对比工具。当前合成测试集包含 10 组简历–JD 样本。

```bash
cd apps/api

# 先运行一个样本检查 API 连通性和输出目录
python -m app.evaluation.compare \
  --dataset ../../data/evaluation/benchmark.jsonl \
  --output-dir ../../data/evaluation-runs/smoke \
  --limit 1

# 运行完整测试集
python -m app.evaluation.compare \
  --dataset ../../data/evaluation/benchmark.jsonl \
  --output-dir ../../data/evaluation-runs/benchmark
```

一次实测结果如下：

| 指标 | Single-Agent | Multi-Agent |
|---|---:|---:|
| 有效报告完成率 | 100.0% | 100.0% |
| 对齐状态准确率 | 63.3% | 66.7% |
| 对齐状态 Macro F1 | 59.9% | 73.8% |
| 引用有效率 | 100.0% | 100.0% |
| 原文匹配率 | 100.0% | 100.0% |
| 建议类型合规率 | 64.5% | 75.8% |
| 平均输入 Token | 858 | 5,256 |
| 平均输出 Token | 1,145 | 2,524 |
| 平均耗时 | 9.33s | 17.78s |

评测结果表明，完整 Multi-Agent 在状态类别均衡性和建议规则合规性方面表现更好，同时
带来了更高的 Token 消耗和端到端延迟。详细评测口径见
[评测设计](docs/evaluation.md)。

## 设计文档

- [产品范围](docs/product-scope.md)
- [Agent 架构](docs/agent-architecture.md)
- [数据与 Schema](docs/schemas.md)
- [Reviewer 与安全边界](docs/reflection.md)
- [评测方案](docs/evaluation.md)
- [技术决策](docs/technical-decisions.md)

## 当前限制

- 仅支持 DOCX 和具有文字层的 PDF，暂不支持扫描件 OCR；
- 当前使用本地 PostgreSQL 和文件存储，尚未提供生产环境部署配置；
- 模型输出存在随机性，评测结果会随模型版本和 Provider 状态变化；
- 评测集为小规模合成样本，结果用于项目内方案对比，不代表真实招聘场景总体表现。
