# Career Copilot 技术设计索引

> 状态：开发基线已确认，按 C0-C5 实施  
> 更新时间：2026-09-18

Career Copilot 是运行在 CareerTrace v1.0 可信职业数据底座之上的证据约束型职业协作 Agent。v1.0 继续承担 Material、Evidence、CareerFact、Analysis、Suggestion 与用户审核的系统记录职责；Copilot 只通过受限工具读取和协作，不绕过这些可信边界。

## 阅读顺序

1. [产品边界](./01-product-boundary.md)：任务范围、授权边界与首版体验。
2. [Agent 范式与工作流](./02-agent-paradigm-and-workflow.md)：混合 Plan-and-Execute / 有界 ReAct 执行模型。
3. [证据治理型记忆引擎](./03-evidence-governed-memory-engine.md)：五层记忆与读写门控。
4. [对话状态与任务恢复](./04-conversation-state-and-task-recovery.md)：多轮会话、AgentRun 和暂停恢复。
5. [工具协议与上下文工程](./05-tool-protocol-and-context-engineering.md)：工具权限、Context Package、预算与可解释性。
6. [错误处理与可观测性](./06-error-handling-and-observability.md)：失败分类、降级、重试和审计。
7. [多 Agent 演进](./07-multi-agent-evolution.md)：单 Agent 优先与后续协作边界。
8. [评测计划](./08-evaluation-plan.md)：质量、成本、延迟、记忆写入和对比基线。
9. [定点简历协作](./09-targeted-resume-collaboration.md)：围绕指定 JD、简历版本和项目/bullet 的修改建议闭环。
10. [Copilot 数据模型](./10-data-model.md)：Conversation、AgentRun、ContextPackage、MemoryProposal 等新增实体与不变量。
11. [工具契约](./11-tool-contracts.md)：工具权限、Schema、副作用、幂等、确认令牌和错误语义。
12. [Evidence Guard](./12-evidence-guard.md)：逐主张来源绑定、表达边界校验与修正/阻断流程。
13. [实现路线](./13-implementation-roadmap.md)：C0-C5 纵向切片、交付内容与验收门槛。
14. [Copilot API](./14-api-design.md)：Conversation、Turn、AgentRun、SSE、确认与 Trace HTTP 契约。
15. [C1.1 极简冒烟测试夹具](./c1.1-smoke-fixture.md)：用于定位目标解析、检索、生成、Guard 与 Provider 失败的最小数据集。
16. [C2 多轮建议测试夹具](./c2-smoke-fixture.md)：用于验证快速调整、版本链、Guard、反馈和失效语义。
17. [C3 澄清与记忆确认测试夹具](./c3-smoke-fixture.md)：用于验证暂停恢复、提案门控、一次性授权、偏好写入和局部重算。
18. [C4.0/C4.1 整份简历计划测试夹具](./c4.1-smoke-fixture.md)：用于验证 Top-N 规划、批量生成、逐项 Guard 和失败隔离。
19. [C4.2/C4.3 全局优化与交互测试夹具](./c4.3-smoke-fixture.md)：用于验证跨 Requirement 合并、事实去重、冲突、总预算、计划修订、局部重生成和版本比较。
20. [Hybrid RAG 2.0 设计](../HybridRAG/README.md)：词法、pgvector 语义召回、RRF 融合、可信状态过滤、降级与 C5 对比评测方案。
21. [固定评测数据集 v0.1](../EvaluationDataset/README.md)：45 条覆盖 C1～C4 的机器可读黄金用例、共享夹具与人工标注规则。

## 设计原则

- 对话不是长期记忆；长期写入必须由用户确认。
- 事实主张必须从已确认事实和原始 Evidence 获得支撑。
- 模型规划可以不确定，工具权限、状态迁移和持久化必须确定。
- 不把 Redis、聊天历史或向量库当作可信职业事实的唯一来源。
- 先证明单 Agent 的受控任务协作价值，再按评测证据拆分为多 Agent。
- Copilot 的首要产品任务不是泛化问答，而是针对指定 JD、指定简历版本、指定项目或 bullet 形成可追溯的修改建议。

关联底座文档见 [CareerTrace v1.0 文档索引](../v1.0/README.md)。
