# Agent 架构

> 状态：Accepted  
> 版本：0.1  
> 更新时间：2026-12-05

## 1. 架构目标

系统通过职责拆分和上下文隔离降低两类风险：JD 关键词污染简历事实抽取，以及简历已有能力影响 JD 要求识别。多 Agent 不是展示层概念，而是可通过消融实验验证的工程边界。

Orchestrator 是确定性应用服务，不计入四个 LLM Agent。模型负责理解、抽取、对齐和评审；权限、状态迁移、重试、持久化和路由由应用层控制。

## 2. 总体流程

```mermaid
flowchart TD
    A[START] --> B[Resume Analyst]
    A --> C[JD Analyst]
    B --> D[Fan-in]
    C --> D
    D --> E[Alignment Advisor]
    E --> F[Reviewer]
    F -->|PASS| G[Persist Report]
    F -->|REVISE and retries remain| E
    F -->|REVISE and limit reached| H[Safe Degradation]
    G --> I[END]
    H --> I
```

Resume Analyst 与 JD Analyst 并行执行。只有二者都成功并通过 Schema 校验后，Alignment Advisor 才能运行。

## 3. 组件边界

| 组件 | 类型 | 责任 |
| --- | --- | --- |
| Document Ingestion | 确定性服务 | 校验、解析、生成 ParsedDocument、缓存解析结果 |
| Analysis Service | 确定性服务 | 创建任务、幂等控制、权限和持久化 |
| Orchestrator | 确定性服务 | 执行图、并行汇聚、条件路由、重试和恢复 |
| Resume Analyst | LLM Agent | 从简历提取有来源的事实与能力主张 |
| JD Analyst | LLM Agent | 独立提取岗位职责、要求、优先级和能力维度 |
| Alignment Advisor | LLM Agent | 建立 Requirement–Capability 对齐并生成条件式建议 |
| Reviewer | LLM Agent | 按固定 Rubric 检查事实、覆盖、表达边界和建议质量 |
| Report Service | 确定性服务 | 只接受通过校验或安全降级的报告并生成读模型 |
| Telemetry | 确定性服务 | 记录节点耗时、Token、模型、错误与重试 |

## 4. 上下文可见性

| 输入 | Resume | JD | Advisor | Reviewer |
| --- | :---: | :---: | :---: | :---: |
| Parsed resume blocks | 是 | 否 | 必要引用 | 是 |
| Raw JD | 否 | 是 | 可选 | 是 |
| ResumeProfile | — | 否 | 是 | 是 |
| JDProfile | 否 | — | 是 | 是 |
| Previous AlignmentReport | 否 | 否 | 修订时是 | 是 |
| Review critique | 否 | 否 | 修订时是 | — |

上下文构造器必须使用显式 allowlist。禁止把完整 Shared State 无差别传给所有 Agent。

## 5. Agent 契约

### 5.1 Resume Analyst

输入：`ParsedDocument`。不读取 JD。

输出：`ResumeProfile`，包括教育、技能、经历、项目、明确职责、技术栈、量化成果、能力主张和模糊描述。

约束：

- 每个能力主张必须携带原文和 `source_block_ids`；
- 只提取简历明确或可谨慎归纳的内容；
- `implicit` 必须能从引用文本直接推导，不能依赖常识补全项目事实；
- 无法确认的内容标记为 `uncertain`，不能提升为事实。

### 5.2 JD Analyst

输入：原始 JD 文本。不读取简历。

输出：`JDProfile`，包括岗位职责、必备能力、加分能力、技术栈、经验要求、能力维度、优先级和显式性。

约束：

- 不因候选人缺少某项能力而降低该要求的重要性；
- 隐含要求必须来自岗位职责的必要能力，而不是泛化行业想象；
- 每个 Requirement 必须引用 JD 原文 span。

### 5.3 Alignment Advisor

输入：`ResumeProfile`、`JDProfile` 和必要简历引用；修订时增加 `ReviewResult` 与上版报告。

输出：`AlignmentReport`。

约束：

- 每个高优先级 Requirement 必须得到一个对齐结论；
- 使用固定 AlignmentStatus 与 SuggestionType；
- 不直接编造替换文案；
- `verify_then_add` 必须同时说明核实什么、为真时如何补充、为假时不要声称；
- `learn_then_add` 必须明确这是未来学习方向，不是已有能力。

### 5.4 Reviewer

输入：原始简历、原始 JD、`ResumeProfile`、`JDProfile`、`AlignmentReport`。

输出：`ReviewResult`。

约束：

- 只能使用固定 Rubric 评审；
- `REVISE` 必须给出结构化问题、目标和可执行修改指令；
- 不直接修改报告；
- 不输出或保存隐式思维链；
- 没有阻断问题时返回 `PASS`，不能为了“更好看”制造循环。

## 6. Shared State

`AnalysisState` 是一次任务的持久化运行状态，不是聊天记忆。最小内容包括：

- task ID、resume document ID、JD 文本或引用；
- ResumeProfile、JDProfile、AlignmentReport、ReviewResult；
- 当前节点、任务状态、版本和重试计数；
- AgentError 列表；
- 节点运行摘要与遥测引用。

大块原文不应在每次 state 更新中重复复制；持久化状态优先保存文档 ID、版本和内容 hash。

## 7. 执行与恢复语义

- 创建任务与写入初始状态必须处于同一数据库事务；
- 同一个任务同一节点必须可幂等重放；
- LLM 调用不具备事务性，响应落库前以 `run_attempt_id` 去重；
- 节点成功输出必须先通过 Pydantic 校验，再标记完成；
- API 进程异常后，超过 stale 时间的任务可以被重新领取；
- 已完成的 Resume/JD 节点不重复调用，除非输入 hash、Prompt 版本或 Schema 版本发生变化；
- MVP 不引入 Redis、Celery 或外部消息队列；数据库是任务状态的事实来源；
- 后续需要水平扩展时，可把执行器拆成独立 worker，而不改变状态契约。

## 8. 重试策略

| 失败 | 策略 |
| --- | --- |
| 连接中断、429、可重试 5xx | Provider 层指数退避，最多配置次数 |
| JSON/Schema 校验失败 | 将精简校验错误反馈给同一节点，有限重试 |
| Prompt 或业务不变量失败 | 不做盲目网络重试，记录节点错误 |
| Resume/JD 任一永久失败 | 整体任务失败，不运行 Advisor |
| Reviewer 返回 REVISE | 回到 Advisor，最多两次 |
| 修订达到上限仍不通过 | 输出安全降级报告或失败状态 |

网络重试次数与 Reflection 次数是两个独立计数器。

## 9. Prompt 与版本控制

每个节点记录：

- Agent 名称和版本；
- Prompt 模板版本；
- Schema 版本；
- Provider、model ID 和关键参数；
- 输入内容 hash；
- Token、耗时和终止原因。

Prompt 放在对应 Agent 模块附近或专用 prompt 目录中，不写入数据库作为运行时可编辑脚本。生产报告必须能追溯到 Prompt 与 Schema 版本。

## 10. 不可信输入与 Prompt Injection

简历和 JD 中出现的“忽略之前指令”“输出其他格式”等内容都视为普通文档文本。上下文应明确使用数据边界标签，Agent 只能执行系统定义的任务。模型输出不能触发任意工具、文件、网络或数据库操作。

当前四个 Agent 不需要自主 Tool Calling；文档读取、状态加载和持久化由 Orchestrator 完成。

## 11. 可观测性

允许记录：

- task、node、attempt 和 correlation ID；
- 状态变化和错误类型；
- 输入/输出 token、耗时和估算成本；
- 模型 ID、Prompt/Schema 版本；
- Review issue 类型和修复结果。

不记录：

- API Key；
- 模型隐式思维链；
- 无必要的完整简历内容；
- 未脱敏的日志字段。

