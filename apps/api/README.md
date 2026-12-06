# API skeleton

本目录包含 FastAPI 模块化单体后端、文档解析、四 Agent、LangGraph 编排、数据库迁移和离线评测代码。

计划中的模块责任：

- `app/api/`：HTTP 路由与请求/响应适配；
- `app/core/`：配置、日志、数据库和通用基础设施；
- `app/documents/`：文件校验、DOCX/PDF 解析与 block 规范化；
- `app/providers/`：模型 Provider Adapter 与遥测；
- `app/agents/`：四个 Agent 的 Prompt 和节点逻辑；
- `app/graph/`：LangGraph state、路由和恢复；
- `app/schemas/`：Pydantic 业务与 Agent 契约；
- `app/services/`：任务、简历和报告应用服务；
- `app/models/`：SQLAlchemy 持久化模型；
- `app/evaluation/`：Baseline、消融和指标计算；
- `tests/`：单元、集成和评测测试。

常用命令：

```bash
alembic upgrade head
fastapi dev app/main.py
pytest
ruff check .
```

