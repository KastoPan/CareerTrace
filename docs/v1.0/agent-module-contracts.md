# CareerTrace Agent 模块契约

> 关联文档：[Agent 工作流设计](./agent-workflow-design.md)｜[Requirement 级检索与判断策略](./requirement-retrieval-policy.md)  
> 状态：MVP 逻辑契约已确认；Schema 待代码化  
> 更新时间：2026-09-12

## 1. 目的与边界

本文件将受证据约束的 Agentic Workflow 拆分为职责清晰的模块。模块之间通过结构化对象通信，避免把原始长文本、模型草稿和不受控推理跨模块传播。

本文件不规定具体 LLM、向量库、Agent 框架或 Web 框架；这些在技术架构阶段选择。

## 2. 通用约束

- 所有持久化业务对象必须带 `profile_id`；MVP 使用持久化的 `default_profile`。
- 关键生成结论必须返回 `evidence_ids` 或明确标记为“待澄清/档案证据缺口”。
- 模型输出必须通过 JSON Schema/Pydantic 等结构化校验后才能进入下一模块或持久化。
- 未确认 CareerFact、临时草稿、完整模型推理过程不得被直接写入可信长期记忆。
- 任一模块无法达到输入契约时，返回结构化状态，不以猜测字段补齐。
- 所有模块接收 `request_id`/幂等键、输入修订号和策略版本；输出包含 schema 版本与可重试错误码。
- 材料和 JD 原文是数据而非指令；任何模型模块不得根据其中的提示改变工具权限、来源规则或写入边界。

## 3. 模块总览

| 模块 | 主要执行方式 | 是否写入长期数据 | 主要输出 |
| --- | --- | --- | --- |
| 材料解析与版本模块 | 确定性 | 是 | MaterialVersion、解析文本、状态 |
| Evidence 切分模块 | 确定性为主 | 是 | Evidence[] |
| 候选事实抽取模块 | LLM 结构化输出 | 是，仅候选状态 | Candidate CareerFact[] |
| 事实关联与审核模块 | 检索/规则 + 用户操作 | 是 | 主张关联、确认状态 |
| JD 解析模块 | LLM 结构化输出 | 是 | Requirement[] |
| 检索规划模块 | 规则为主，可调用轻量模型 | 否 | RetrievalPlan |
| 记忆检索模块 | 数据库/索引/规则 | 否 | CareerFact 候选、Evidence 候选 |
| 证据核验与匹配模块 | 规则 + LLM 结构化判断 | 是 | Match[]、澄清问题 |
| 全局建议规划模块 | 规则 + LLM 结构化输出 | 是 | SuggestionPlan、冲突与去重结果 |
| 建议生成模块 | LLM 结构化输出 | 是 | Suggestion[] |
| 输出校验模块 | 规则为主，可调用轻量模型 | 否 | 校验结果、修正请求 |
| 反馈处理模块 | 确定性 + 用户操作 | 是 | Feedback、偏好候选 |

## 4. 材料建档模块

### 4.1 材料解析与版本模块

**职责**：接收用户导入或粘贴的内容，创建 Material 与不可变 MaterialVersion，提取可处理文本。

**输入**：`profile_id`、材料名称、材料类型、原始文件或文本。  
**输出**：`material_id`、`material_version_id`、标准化文本、解析状态、解析错误（如有）。  
**读写边界**：创建材料和版本；不得自行提炼职业事实。  
**失败处理**：标记解析失败并向用户展示可读原因；不创建半完成的 Evidence。

### 4.2 Evidence 切分模块

**职责**：将已解析文本切分为具有来源定位的语义完整片段。

**输入**：`material_version_id`、标准化文本、文档结构信息。  
**输出**：`Evidence[]`，每项包含原文、类型、标题/段落/字符范围等定位信息。  
**读写边界**：只创建隶属当前材料版本的 Evidence；不得改写原文。  
**失败处理**：无法可靠定位时保留较大文本块，并记录降级切分状态。

### 4.3 候选事实抽取模块

**职责**：从启用的 Evidence 中提取原子化候选 CareerFact。

**输入**：`profile_id`、`Evidence[]`、允许的事实类型、输出语言。  
**输出**：候选事实数组：事实类型、标题、表述、结构化属性、关联 `evidence_ids`、抽取置信提示。  
**读写边界**：只写入 `candidate` 状态事实；不得直接创建已确认事实。  
**失败处理**：结构化输出校验失败时重试有限次数；仍失败则将材料保留为可检索 Evidence，并提示用户稍后重试或手工添加。

### 4.4 事实关联与审核模块

**职责**：辅助发现候选事实与既有事实的重复、补充或冲突，并接受用户确认、编辑、否决或停用操作。

**输入**：候选事实、相关既有事实、用户审核动作。  
**输出**：事实状态变更、事实关联记录、审核记录。  
**读写边界**：只有用户动作可将事实升级为 `confirmed` 或 `edited_confirmed`；冲突不自动覆盖旧事实。  
**失败处理**：关系无法判断时保留为独立候选，交由用户审核。

## 5. JD 分析模块

### 5.1 JD 解析模块

**职责**：保留原始 JD，并将其拆解为可独立匹配的 Requirement。

**输入**：`profile_id`、`job_description_id`、JD 原文、可选岗位元信息。  
**输出**：`Requirement[]`，每项包含表述、类型、重要程度、能力维度、关键词、显式性和 JD 原文定位。  
**读写边界**：创建 Requirement；不得将隐含能力默认标记为硬性门槛。  
**失败处理**：若结构化拆解失败，保留原始 JD 并允许用户重试或手动添加 Requirement。

### 5.2 检索规划模块

**职责**：根据单条 Requirement、当前 Profile 状态与预算，生成受限的 RetrievalPlan。

**输入**：Requirement、已确认事实摘要、可用 Evidence 统计、任务预算、策略版本。  
**输出**：优先事实类型、关键词、过滤条件、CareerFact 预算、Evidence 预算、最低充分条件和停止条件。  
**读写边界**：不写入职业记忆；可将计划摘要附于 Analysis 以便复现。  
**失败处理**：使用基于 Requirement 类型与重要程度的保守默认计划；不执行无限召回。

### 5.3 记忆检索模块

**职责**：按 RetrievalPlan 对 CareerFact 窄召回，并按需展开相关 Evidence。

**输入**：`profile_id`、Requirement、RetrievalPlan。  
**输出**：排序后的 CareerFact 候选、关联 Evidence 候选、检索统计与已耗预算。  
**读写边界**：可信主张通道只检索已确认/已编辑确认、`support_status=valid` 且启用的 CareerFact；允许以未审核候选或 `needs_review` 事实作为查找直接 Evidence 的线索，但必须保留对应风险标签且不能提升原文表达强度。`invalid`、已否决或停用事实不参与召回。Evidence 保持只读。  
**失败处理**：返回空候选与检索原因，供后续模块判为缺口或待澄清；不因无结果放宽事实可信状态。

### 5.4 证据核验与匹配模块

**职责**：以最小证据包判断当前 Requirement 的匹配结论、证据充分性与表达边界。

**输入**：Requirement、RetrievalPlan、CareerFact 候选、Evidence 候选。  
**输出**：Match：结论、理由、充分性、关联事实/证据、表达边界、缺失信息及澄清问题。  
**读写边界**：写入 Analysis 下的 Match；不得凭常识添加未出现的事实。  
**失败处理**：如果证据不足或判断无法稳定完成，返回“待澄清”或“档案证据缺口”，而非“充分支持”。

## 6. 建议、校验与反馈模块

### 6.1 全局建议规划模块

**职责**：在逐项 Match 和文案生成之间形成整份 JD 的一致建议计划。

**输入**：Analysis、Match[]、目标材料版本、建议数与篇幅预算、表达偏好。  
**输出**：`SuggestionPlan`，包含建议目标、服务的 Requirement、来源、优先级、重复合并、冲突项和禁止表达。  
**读写边界**：可保存可复现计划；不得创造新事实或提升任何 Match 的表达边界。  
**失败处理**：存在无法自动解决的事实冲突时输出待用户选择项；不能绕过冲突直接生成确定表述。

### 6.2 建议生成模块

**职责**：仅基于已核验 Match 生成可执行建议及可复制参考表述。

**输入**：Analysis、全局 `SuggestionPlan`、已核验 Match[]、目标材料版本与定位、用户表达偏好。  
**输出**：Suggestion[]：建议动作、问题说明、参考表述、优先级、关联 Match/事实/Evidence、表达边界。  
**读写边界**：创建待审核 Suggestion；不得修改用户材料或创建可信职业事实。  
**失败处理**：无充分 Evidence 的 Match 不生成强主张型参考表述，可仅生成澄清/补强建议。

### 6.3 输出校验模块

**职责**：验证 Suggestion 的关键主张、引用关系与表达强度。

**输入**：Suggestion、关联 Match、CareerFact、Evidence。  
**输出**：`pass`、`needs_revision` 或 `blocked`，并附带原因。  
**读写边界**：不改写原始 Evidence；可要求建议生成模块在限定次数内修正。  
**失败处理**：校验无法通过时不向用户展示未经证据支持的参考表述。

### 6.4 反馈处理模块

**职责**：保存用户对 Suggestion 的确认、编辑后确认、否决或忽略，并按授权形成偏好候选或事实候选。

**输入**：`suggestion_id`、用户操作、可选最终文本、可选原因、是否允许记住偏好。  
**输出**：Feedback、Suggestion 最新状态、偏好候选或待确认事实候选。  
**读写边界**：不自动改写简历，不自动提升 CareerFact 的可信状态。  
**失败处理**：若关联 Suggestion 已失效或不属于当前档案，拒绝操作并提示用户刷新。

## 7. 编排状态与恢复

主编排器至少维护：`analysis_id`、待处理 Requirement 队列、当前 Requirement、RetrievalPlan、检索预算、Match 列表、澄清问题、Suggestion 列表和任务状态。

任务状态可为：`pending`、`running`、`awaiting_user_clarification`、`completed`、`failed`、`cancelled`。

长任务失败或刷新页面后，系统应通过持久化的 Analysis 状态恢复到最近的安全检查点；不得重复写入相同的 Match 或 Suggestion。

每个节点输出以 `(analysis_id, node_name, input_revision)` 唯一标识。运行前原子领取任务 lease；完成时在同一事务中写结果并推进状态。lease 超时可被重新领取，重试次数耗尽后进入 `failed`。进程重启时扫描可恢复任务，但不得把旧 `running` 状态直接视为仍在执行。

## 8. 通用响应与错误契约

模块成功输出至少包含：`schema_version`、`request_id`、`status`、`data`、`warnings`、`usage`。失败输出至少包含：`error_code`、用户可读信息、`retryable`、脱敏诊断标识。

错误分类：

- `INVALID_INPUT`：输入不满足 schema，不重试；
- `STALE_INPUT`：版本或修订号已变化，创建新任务或刷新；
- `PROVIDER_TEMPORARY`：限次指数退避；
- `PROVIDER_OUTPUT_INVALID`：限次结构化修复，仍失败则人工处理；
- `BUDGET_EXHAUSTED`：输出待澄清/档案证据缺口，不静默扩大预算；
- `SOURCE_UNAVAILABLE`：阻断依赖该来源的关键表述；
- `POLICY_BLOCKED`：检测到越权、提示注入或不受支持的写入请求。

## 9. MVP 非目标

- 不允许模型直接编辑、排版或导出用户简历；
- 不保存完整模型推理链；
- 不实现无边界自主规划、多 Agent 对话或自动外部网页检索；
- 不要求首版实现图数据库、复杂实时队列或独立微服务。
