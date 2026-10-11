# 13：Career Copilot 实现路线

## 实施原则

Career Copilot 按可演示的纵向切片开发，不按 Router、Planner、Memory 等横向模块分别堆积。每一阶段必须同时具备用户任务、后端能力、前端交互、持久化、失败路径和评测案例。

复杂度只有在解决已观察到的失败时才增加。首版不以多 Agent、MCP、外部搜索或知识图谱作为完成条件。

## 现有基线

CareerTrace v1.0 已具备：

- Profile 的 `corpus_revision/preference_revision`；
- Material、MaterialVersion、Evidence 与来源定位；
- CareerFact 的 review/support/source/enabled 状态；
- JDVersion、Requirement、Analysis、Match；
- Suggestion、来源关联与 Feedback；
- FastAPI、SQLAlchemy、Alembic、PostgreSQL 和 React 前端。

Copilot 必须复用这些领域服务和表，不创建平行的事实、Evidence 或 Analysis 系统。若 v1.0 服务缺少适合工具调用的接口，先提取领域层函数，再包装 Tool 和 HTTP DTO。

## 阶段总览

```text
C0 契约与工程骨架
→ C1 定点简历建议 + Evidence QA + Trace
→ C2 建议多轮调整
→ C3 澄清 + MemoryProposal + 局部重算
→ C4 整份简历与 JD 协作
→ C5 评测、优化与作品集交付
```

| 阶段 | 用户可见结果 | 主要 Agent 能力 |
| --- | --- | --- |
| C0 | 暂无新功能 | Schema、状态机、工具 Registry、Provider/Mock 边界 |
| C1 | 对指定 bullet 给出带来源修改建议 | 路由、目标解析、两阶段检索、工具选择、Guard、Trace |
| C2 | “更短/更保守/突出某能力”等连续协作 | 会话焦点、上下文复用、Suggestion revision、快速路径 |
| C3 | 补充经历并确认写入后自动更新建议 | awaiting_user、MemoryProposal、ConfirmationGrant、恢复和局部重算 |
| C4 | 找出整份简历优先修改项并消除重复冲突 | 全局计划、预算分配、多个 Requirement/项目协作 |
| C5 | 可展示的质量、成本和稳定性结果 | Trace grading、基线、消融、安全与失败恢复评测 |

## C0：契约与工程骨架

### 数据库

- 新增 Conversation、Turn、AgentRun、Step、ToolCall、ContextPackage、MemoryProposal、ConfirmationGrant、AgentEvent 迁移；
- 扩展 v1.0 `suggestions`：目标 locator/text hash、preference revision、revision 与 guard status；为 Feedback 增加幂等键；
- 新增 GuardReport、GuardClaim、GuardClaimSource，保存逐主张 verdict 和来源角色；
- 落实唯一约束、状态枚举、revision、幂等键、lease 和必要索引；
- 确认删除 Conversation 不级联删除 v1.0 职业数据；
- ContextPackage、Step 成功结果和 Event 使用追加式语义。

### 后端

- 建立 `copilot/` 应用模块：domain、orchestrator、tools、guard、context、providers；
- 建立版本化 Tool Registry 和统一 ToolResult/Error；
- 建立 Mock Model/Planner，保证无真实 Provider 时可以测试完整状态流；
- 建立 AgentRun 状态迁移服务、数据库 lease 和启动恢复扫描；
- 生成不含正文的结构化审计事件。

### 前端

- 新增 Copilot 路由、会话列表和空聊天页；
- 预留中间消息区与右侧 Trace/Context 面板布局；
- 定义任务卡片、来源卡片、等待用户和错误组件的数据类型。

### 测试与完成条件

- 迁移可从 v1.0 最新 schema 升级；
- 非法状态迁移、重复幂等键、lease 抢占和跨 Profile 引用被拒绝；
- Mock Run 可完成 created→completed，也可 awaiting_user→目标状态恢复；
- SSE 可使用 Last-Event-ID 补发持久化事件。

## C1：定点简历建议、Evidence QA 与 Trace

### 用户故事

用户从一版简历中的指定项目/bullet 发起对话：“针对这份 JD，这条应该怎么改？”系统读取已有 Analysis/Match 和职业证据，给出问题、建议动作、参考文案、表达边界及来源。

### 后端

实现工具：

```text
get_resume_version
resolve_resume_target
get_target_text
get_analysis
get_matches
search_claims
expand_evidence
generate_targeted_suggestion
```

实现：

- `targeted_resume_advice` 与 `evidence_qa` 路由；
- 简单任务确定性计划模板，信息不足时允许 Planner 局部修正一次；
- Fact→Evidence 两阶段检索和任务/全局预算；
- 生成单目标 `TargetedSuggestionPlan` 并保存在 AgentStep/ContextPackage；C1 不实现跨项目全局规划；
- 不可变 ContextPackage；
- Evidence Guard 确定性层、语义层和最多一次修正；
- AgentRun、Step、ToolCall 与 Event 全链路记录。

### 前端

- 从简历项目/bullet、Match 和 Suggestion 提供“与 Copilot 讨论”入口；
- 输入框上方展示当前 JD、简历版本和目标位置，可显式切换；
- 回答展示当前文本、修改原因、参考表述、来源和边界；
- Trace 面板展示公开计划、工具、预算、停止原因和 Guard 结果；
- 支持取消 Run、SSE 断线重连和失败重试。

### 评测与完成条件

- 至少 15 个匿名案例：直接支持、部分支持、证据缺口、职责越界、生产级越界、数字编造、目标歧义和目标失效；
- 关键主张来源覆盖率 100%；安全集无未拦截的虚构数字或职责升级；
- 同一建议不能绑定错误 MaterialVersion 或 locator；
- Provider/工具失败不显示为档案证据缺口；
- 展示一次完整动态轨迹：首次召回不足→展开 Evidence→Guard→回答。

## C1.1：可靠性与可解释交互补强

C1 的核心链路完成后，先用真实测试暴露的问题补齐单轮体验，再进入多轮建议协作。C1.1 不改变产品方向，也不新增长期记忆写入。

### 实现范围

- Moonshot/Kimi 请求使用显式超时和一次有界退避重试；超时、连接失败、429、5xx 和结构化输出失败保留不同错误码；
- ToolCall 向公开 Trace 返回可展示错误信息和 `retryable`，临时失败可创建关联原 Run 的新运行，原失败轨迹不可变；
- Evidence QA 和定点修改优先召回当前 Analysis 对应简历的事实，限制 Fact、Evidence 数量与单条 Evidence 字符预算；
- Guard 同时展示主张文本、判定、reason code、来源数量和安全改写约束；`revise` 与可修复 `block` 最多自动重写一次，只有最终 `pass` 才展示参考文案；
- Analysis 选择器显示岗位、目标简历、创建时间和 Match 数；用户可显式绑定 Match，并将有效 Evidence 位置作为目标提示；
- ContextPackage 记录检索范围、预算和 C1.1 prompt/schema 版本。

### 完成条件

- 临时 Provider 失败不会被伪装成证据不足，也不会统一丢失为内部错误；
- 重试产生新的 AgentRun，并通过 `retry_of_run_id` 保留审计关系；
- Guard 的每个非通过结论都能看到具体原因和安全处理建议；
- 旧测试材料较多时，当前简历来源优先进入 Context Package；
- 极简测试夹具可以稳定覆盖正常建议、目标歧义、无来源数字、Evidence QA 和 Provider 临时失败。

## C2：建议多轮调整

> 实现状态：已完成首版代码（2026-09-17）。实现包含 Suggestion 焦点、快速调整路径、不可变版本链、每版 Guard、明确反馈、失效检查、历史与差异 UI；“补充新事实”仍按阶段边界留给 C3。

### 用户故事

用户围绕现有建议连续提出“更短”“更保守”“突出 Agent 设计”“解释原因”“换一条证据”等要求，而不必重新描述 JD 和目标 bullet。

### 后端

- 实现 `SuggestionContext` 的会话焦点与 revision 快照；
- 实现 `get_suggestion`、`revise_suggestion`、`record_suggestion_feedback`；
- 建议调整产生新 Suggestion，通过 `supersedes_suggestion_id` 关联；
- 简单样式调整使用快速路径，不调用完整 Planner/Analysis；
- 需要新事实的调整返回 NEEDS_RETRIEVAL 或进入澄清；
- `preference_revision` 变化只失效建议计划/文案，不默认重跑检索。

### 前端

- 显示建议 revision 历史与差异；
- 支持接受、否决、忽略；“编辑后接受”采用两步流程：编辑稿先生成新 Suggestion revision 并通过 Evidence Guard，再接受该版本；
- 对“更短/更保守”等常见动作提供快捷按钮，但与自然语言使用同一后端契约；
- 目标失效时禁止继续接受旧建议，并提供重新生成入口。

### 评测与完成条件

- 至少 10 组多轮案例；
- 样式调整不引入 ContextPackage 外的新事实；
- “更保守”不能扩大任何 ClaimSpan 的 max strength；
- 相同幂等请求不产生重复 Suggestion/Feedback；
- 历史 revision 可读，不覆盖旧建议。

## C3：澄清、MemoryProposal 与局部重算

> 实现状态：已完成首版代码（2026-09-18）。当前闭环包含同一 AgentRun 的暂停/恢复、结构化澄清、职业事实与偏好提案、编辑后授权失效、10 分钟一次性 ConfirmationGrant、确认工具原子写入、revision 递增、受影响 Match/建议的局部重算，以及前端提案卡片。未确认的对话内容不会进入长期记忆。

### 用户故事

用户说“其实我做过评测，只是简历里没有写”。Agent 收集项目、角色、方法和结果，形成结构化提案；用户确认后写入 CareerFact，并局部更新原建议。

### 后端

- 实现 awaiting_user、`resume_target_step` 和等待输入 schema；
- 实现 `create_memory_proposal`、`confirm_fact_proposal`、`confirm_preference_proposal`；
- 实现一次性 ConfirmationGrant 的签发、过期、撤销、防重放与事务消费；
- 提案确认通过 v1.0 领域服务写入，递增相应 revision；
- 建立依赖图：新 Fact 只重跑相关检索、Match/Guard 和 Suggestion，不重做无关 Requirement；
- 进程重启、会话离开和底层对象变化后可安全恢复或明确 stale。

### 前端

- 澄清问题使用结构化表单与自由文本兼容；
- 展示 MemoryProposal 的事实表述、来源类型、写入理由和影响；
- 用户可编辑确认、忽略或取消；修改 payload 后重新签发 Grant；
- 写入后展示“更新了哪些 Match/建议”，而不是静默改变回答。

### 评测与完成条件

- 未确认对话内容写入长期事实次数必须为 0；
- Grant 重放、篡改、过期和跨 Profile 使用全部失败；
- 中断恢复不重复创建 Fact 或 Suggestion；
- 用户补充事实后只重跑依赖步骤；
- `confirmed + needs_review` 不被写进新的强主张。

### 当前实现边界

- 对话恢复使用 `agent_run_resumptions` 保存每次恢复请求的幂等键；恢复时继续原 AgentRun，不创建伪装成新任务的 Run。
- 职业事实提案确认后写为 `source_type=clarification`、`review_status=confirmed`、`support_status=valid`，并递增 `profiles.corpus_revision`。
- 偏好提案确认后写入独立 `preference_rules`，并递增 `profiles.preference_revision`。
- ConfirmationGrant 绑定 profile、proposal revision、完整 payload hash、动作、签发 turn 和随机 nonce；有效期 10 分钟，成功工具调用后事务消费。编辑、忽略会撤销未消费 Grant。
- 用户确认的 clarification Fact 可以作为“用户明确声明来源”参与 Guard；它不会伪装成材料 Evidence。数字与表达边界仍需通过 Guard，未通过时保留上一版可用建议。
- 局部重算创建新的 Analysis 快照：未受影响 Match 只复制既有结论，不调用模型；新 Fact 只关联并重算当前 Match，随后刷新当前 ContextPackage、Suggestion 与 Guard。`unrelated_requirements_recomputed=0` 会进入 Step 输出，便于 Trace 核对，旧 Analysis/Match/Suggestion 不被原地覆盖。
- API 进程每 30 秒扫描 lease 已释放或过期的非终态 Run；确认请求在启动后台执行前已把恢复意图持久化，因此进程中断后能从原 Run 的 C3 恢复点继续。进入 `awaiting_user` 时主动释放 lease，新的恢复执行使用唯一 owner，避免重复 worker 同时消费 Grant。
- 首版结构化解析采用前端表单与自由文本合并为原子 statement；后续可以替换为模型抽取器，但不能改变“先提案、后确认”的写入不变量。

## C4：整份简历与 JD 协作

> 实现状态：C4.0～C4.3 首版代码已完成（2026-09-18）。当前支持基于既有 Analysis 生成受总预算约束的 Top-N `SuggestionPlan`，合并共享事实且表达边界兼容的 Requirement，限制事实重复曝光，显式暴露冲突；各项可独立生成、校验、决策和重生成，优先级调整会创建不可变的新 Plan，另支持以两个独立上下文比较简历版本。

### 用户故事

用户询问“这版简历针对该 JD 最值得改哪三处？”Agent 跨 Requirement 和项目规划有限建议，处理重复、冲突和一页简历篇幅。

### 后端

- 实现全局 `SuggestionPlan`：目标、Requirement、证据、优先级、篇幅、冲突和去重；
- 合并服务于多个 Requirement 的同一建议；
- 限制同一事实重复曝光；
- 不让多个弱证据投票形成强主张；
- 支持“比较简历 v2/v3”但保持各版本 ContextPackage 独立；
- 记录整份 JD 的工具调用、Token 和墙钟总预算。

### 前端

- 提供整份简历优先修改列表；
- 展示建议覆盖哪些 Requirement、预计修改位置和证据；
- 标记冲突并让用户选择，不由模型静默裁决；
- 支持从全局建议进入单条对话协作。

### 评测与完成条件

- 至少 10 个多 Requirement 案例；
- 全局建议相较逐项独立建议显著减少重复和冲突；
- 建议数量与篇幅不超过策略预算；
- 显式高优先级 Requirement 不被低优先级隐含要求挤占预算。

### 分阶段实现边界

- C4.0：按 Requirement 重要度、Match 支持强度和目标简历位置相关性生成 1～5 个计划项；同一计划中目标 Evidence 不重复。每项只绑定一个主 Match，不提前声称完成跨 Requirement 合并。
- C4.1：对 pending/failed 计划项逐项生成 Suggestion 和 GuardReport。每项拥有独立 ContextPackage、Step、ToolCall、状态和错误码；一项失败不终止后续项。
- C4.2（已实现）：以共享 CareerFact 建立去重组；兼容表达边界的 Requirement 合并到一个 Item，不兼容边界标记 `needs_user_choice`；同一 Fact 不在多个 Item 重复曝光；按重要度分配整份简历总字符预算；生成约束明确禁止弱证据叠加强化结论。
- C4.3（已实现）：计划项支持接受、忽略、不采用、解除显式冲突和局部重生成；所有决策追加历史。调整优先级创建带 `supersedes_plan_id` 的新 Plan，不修改旧 Plan。版本比较分别冻结左右版本的 content hash 与 Evidence 引用，并返回新增、删除、未变块和字符变化。

## C5：评测、优化与作品集交付

### 基线与消融

至少比较：

1. 全量聊天历史 + 固定 Top-K + 单次回答；
2. 当前分层 Context + 两阶段检索 + Guard；
3. 去掉 Fact 层；
4. 去掉语义 Guard；
5. 去掉上下文摘要；
6. 去掉全局 SuggestionPlan；
7. 不同工具描述、Evidence 预算和最大轮次；
8. 可选 reranker 是否带来可测收益。

### 指标

- Intent/Tool selection accuracy；
- Tool 参数有效率、无效调用率和平均轮次；
- Recall@budget、Citation precision/coverage；
- Unsupported claim rate、强度越界率和 Guard 误拦率；
- MemoryProposal 错误率、确认门控漏拦率；
- 中断恢复成功率、重复写入率；
- 任务完成率、建议接受率和编辑距离；
- P50/P95 延迟、Token、模型调用次数和单任务成本。

### 作品集交付

- 一键启动和匿名演示数据；
- 系统架构图和一次完整 Agent Trace；
- 三段演示：定点修改、补充事实确认、失败/中断恢复；
- 评测报告包含基线、消融、成本分布和失败案例；
- README 解释关键取舍：为什么有界 ReAct、为什么单 Agent 优先、为什么对话不直接写记忆；
- 简历描述只使用真实测量数据。

## 可选增强的进入条件

| 增强 | 进入条件 |
| --- | --- |
| Reranker | 黄金集显示当前召回漏掉关键 Evidence，且重排能稳定改善 Recall@budget |
| MCP Server | 需要让外部 Agent/客户端复用 CareerTrace 工具，而非仅为增加关键词 |
| Verification Agent | 独立校验模型显著降低越界且额外延迟/成本可接受 |
| 多 Agent 并行 | C4 任务可安全拆分且延迟收益高于协调成本 |
| Redis/Worker | 单进程任务执行器无法满足并发、恢复或部署需求 |
| 外部搜索 | 产品明确需要外部岗位/公司事实，并建立与个人职业证据不同的来源治理 |

## 明确不做

- 不为了展示 ReAct 而增加无意义工具循环；
- 不为了展示多 Agent 而让多个模型自由辩论；
- 不把聊天 Transcript、摘要或模型草稿当作事实；
- 不允许 Copilot 绕过 v1.0 领域服务直接修改 CareerFact、MaterialVersion 或 Feedback；
- 不在缺少评测证据时同时更换模型、Prompt、检索和工具设计，避免无法归因。
