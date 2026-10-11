# CareerTrace 设计文档索引

> 状态：开发前基线  
> 更新时间：2026-09-12

## 阅读顺序

1. [产品概述](./product-overview.md)：目标用户、价值、范围和成功标准。
2. [MVP 用户流程](./mvp-user-flow.md)：端到端体验与页面行为。
3. [数据模型](./data-model.md)：实体、关系、版本、可信度和不变量。
4. [Agent 记忆设计](./agent-memory-design.md)：长期记忆与检索入口。
5. [Agent 工作流](./agent-workflow-design.md)：任务状态图与全局整合。
6. [Requirement 检索策略](./requirement-retrieval-policy.md)：召回、核验和停止条件。
7. [Agent 模块契约](./agent-module-contracts.md)：模块输入输出及失败语义。
8. [技术架构](./technical-architecture.md)：技术栈、任务恢复、安全和部署。
9. [API 设计](./api-design.md)：HTTP 资源、幂等、并发与错误语义。
10. [评测计划](./evaluation-plan.md)：黄金集、指标、门槛和回归策略。
11. [实现路线](./implementation-roadmap.md)：纵向切片和里程碑验收。
12. [决策记录](./decision-log.md)：已接受和仍开放的设计决策。
13. [M5 证据约束建议与反馈](./m5-evidence-bound-suggestions-design.md)：Suggestion 生成、来源、边界与反馈闭环。
14. [材料文件导入](./material-file-ingestion.md)：DOCX/PDF/TXT/Markdown 的解析、溯源、安全限制与失败语义。

## 文档权威关系

- 产品范围冲突时，以 `product-overview.md` 为准。
- 字段、状态、版本及删除语义冲突时，以 `data-model.md` 为准。
- 模块运行与失败语义冲突时，以 `agent-module-contracts.md` 为准。
- 技术实现和部署冲突时，以 `technical-architecture.md` 为准。
- 已接受决策发生变化时，必须先在 `decision-log.md` 增加替代记录，再更新相关文档。

文档中的 `MUST` 表示 MVP 必须满足，`SHOULD` 表示建议满足，`MAY` 表示可延后。所有模型阈值均应由评测确定，不以未经验证的数字长期固化。
