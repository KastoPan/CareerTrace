# 数据与 Schema

> 状态：Accepted at conceptual level  
> 版本：0.1  
> 更新时间：2026-12-05

本文定义模块间的逻辑契约。正式编码时以 Pydantic v2 模型和生成的 JSON Schema 为准；字段调整必须同步更新本文、迁移和评测数据。

## 1. 通用规则

- ID 使用 UUID；
- 时间使用带时区 UTC 时间戳，展示层转换为用户时区；
- 枚举在 API、数据库和评测中保持同名；
- 原文引用使用稳定 block ID，不使用数组下标作为持久化定位；
- 所有 Agent 输出都经过 Pydantic 严格校验；
- Schema 顶层包含 `schema_version`；
- 空列表使用 `[]`，不存在的可选字段使用 `null`，不使用语义不明的空字符串；
- 持久化对象记录 `created_at`、输入 hash、Prompt 版本和模型配置摘要。

## 2. 文档对象

### 2.1 DocumentBlock

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| block_id | UUID/string | 文档版本内稳定唯一 ID |
| page_number | int/null | PDF 页码；DOCX 可为空 |
| order | int | 全文稳定顺序，从 0 开始 |
| block_type | enum | heading、paragraph、bullet、table_cell |
| text | string | 规范化但不改写语义的原文 |
| bbox | float[4]/null | PDF 坐标 `[x0,y0,x1,y1]` |
| section_path | string[] | 可选的标题层级定位 |

不变量：`text` 去除纯格式空白后不得为空；同一文档版本中 `order` 和 `block_id` 唯一。

### 2.2 ParsedDocument

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| document_id | UUID | 逻辑文档 ID |
| document_version_id | UUID | 内容版本 ID |
| file_name | string | 原始文件名的安全展示值 |
| mime_type | string | 实际识别类型 |
| content_hash | string | 原始文件 SHA-256 |
| blocks | DocumentBlock[] | 有序内容块 |
| parser_name | string | python-docx 或 PyMuPDF adapter |
| parser_version | string | 解析器版本 |
| warnings | string[] | 非阻断解析警告 |

同一 `content_hash + parser_name + parser_version` 的成功结果应复用。

## 3. ResumeProfile

ResumeProfile 至少包含：

- `summary`：只概括简历明确内容；
- `education_items`；
- `skill_items`；
- `experience_items`；
- `project_items`；
- `capabilities`；
- `ambiguities`；
- `source_document_version_id`。

### 3.1 SourceReference

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| source_block_ids | string[] | 至少一个有效 block ID |
| evidence_text | string | 对应原文摘录 |
| locator_label | string/null | 如“第 2 页 / 项目经历” |

`evidence_text` 必须能在引用 block 的规范化文本中找到或由连续片段拼接得到。

### 3.2 ResumeCapability

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| capability_id | string | Profile 内稳定 ID |
| capability | string | 原子化能力描述 |
| category | string | 技术、业务、协作、教育等 |
| explicitness | enum | explicit、implicit、uncertain |
| section | string | 来源章节 |
| sources | SourceReference[] | 至少一个来源 |

`implicit` 表示原文足以支持谨慎归纳，不表示模型可以补全未写出的工具、职责或成果。

### 3.3 Ambiguity

记录模糊、缺少对象、职责边界或量化口径的信息，包括：`statement`、`reason`、`sources` 和可选的 `verification_question`。

## 4. JDProfile

JDProfile 至少包含：

- `role_title`；
- `role_summary`；
- `responsibilities`；
- `requirements`；
- `source_text_hash`。

### 4.1 Requirement

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| requirement_id | string | JDProfile 内稳定 ID |
| statement | string | 原子化岗位要求 |
| requirement_type | enum | responsibility、must_have、nice_to_have、experience、education |
| priority | enum | high、medium、low |
| capability_dimension | string | 后端、Agent、协作等能力维度 |
| explicitness | enum | explicit、implicit |
| jd_evidence_text | string | JD 原文摘录 |
| jd_char_start/end | int/null | 可用时记录字符 span |

隐含要求必须在 `rationale` 中说明它为何是履行某项显式职责的必要能力。

## 5. 对齐对象

### 5.1 AlignmentStatus

| 值 | 含义 |
| --- | --- |
| explicitly_covered | 简历明确覆盖该要求 |
| partially_expressed | 有相关事实，但范围、职责或表达不足 |
| needs_verification | 简历内容可能相关，但无法确认是否真正具备 |
| not_observed | 当前简历没有体现；不推断候选人不会 |
| conflicting | 简历明确内容与岗位门槛存在可解释的明显差距 |

### 5.2 SuggestionType

| 值 | 含义 |
| --- | --- |
| keep | 保留并提高展示优先级 |
| clarify | 基于已有事实补充真实细节 |
| verify_then_add | 先核实；真实存在后再补充 |
| learn_then_add | 作为未来学习实践方向，完成后再补充 |
| do_not_claim | 当前没有依据，不应声称 |

### 5.3 CapabilityAlignment

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| requirement_id | string | 对应一个 Requirement |
| status | AlignmentStatus | 对齐结论 |
| matched_capability_ids | string[] | 允许为空 |
| sources | SourceReference[] | 依赖简历事实时必须非空 |
| reason | string | 区分事实、判断和未知 |
| suggestion_type | SuggestionType | 建议动作 |
| suggestion | string | 条件式、可执行建议 |
| verification_question | string/null | needs_verification 时必填 |
| learning_direction | string/null | learn_then_add 时必填 |

关键不变量：

- `explicitly_covered` 必须引用 explicit 能力；
- `partially_expressed` 必须至少引用一个相关能力；
- `needs_verification` 必须有核实问题，不能使用确定语气；
- `not_observed` 不得附会简历来源，不得表达为“不会”；
- `conflicting` 必须同时说明 JD 门槛和简历中支持差距判断的明确内容；
- `do_not_claim` 不能附带可直接复制成既有经历的文案。

### 5.4 AlignmentReport

包含：

- `executive_summary`；
- `requirement_alignments`；
- `covered_capabilities`；
- `underexpressed_capabilities`；
- `verification_items`；
- `not_observed_requirements`；
- `do_not_claim_items`；
- `learning_recommendations`；
- `review_summary`；
- `report_status`：passed 或 degraded；
- 输入、Prompt、Schema 和模型版本元数据。

同一 Requirement 在 `requirement_alignments` 中恰好出现一次。其他章节是可读视图，不能产生新的事实。

## 6. ReviewResult

### 6.1 ReviewIssueType

初始固定集合：

- unsupported_resume_claim；
- missing_high_priority_requirement；
- overstated_not_observed；
- unverified_as_fact；
- fabricated_detail；
- invalid_source_reference；
- unsafe_suggestion；
- learning_as_existing_skill；
- duplicate_or_conflicting_advice；
- non_actionable_advice；
- schema_or_invariant_violation。

### 6.2 ReviewIssue

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| issue_id | string | Review 内唯一 ID |
| issue_type | ReviewIssueType | 固定分类 |
| severity | enum | blocker、major、minor |
| target | string | Requirement、alignment 或报告字段 ID |
| reason | string | 可复核的问题说明 |
| source_block_ids | string[] | 涉及简历事实时填写 |
| revision_instruction | string | 对 Advisor 的最小修改指令 |

### 6.3 ReviewResult

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| verdict | enum | pass、revise |
| issues | ReviewIssue[] | pass 时不得有 blocker/major |
| revision_instructions | string[] | revise 时至少一项 |
| rubric_version | string | 使用的 Rubric 版本 |

## 7. AnalysisState

| 字段组 | 主要字段 |
| --- | --- |
| Identity | task_id、state_version |
| Input | resume_document_version_id、jd_text_hash、jd_text reference |
| Outputs | resume_profile、jd_profile、alignment_report、review_result |
| Control | current_node、status、review_retry_count、node_attempt_counts |
| Errors | errors |
| Versioning | prompt_versions、schema_versions、model_config |
| Time | created_at、started_at、updated_at、completed_at、heartbeat_at |

状态更新使用乐观并发版本号，避免两个执行器同时覆盖同一任务。

## 8. AgentError

最小字段：

- `error_id`、`task_id`、`node_name`、`attempt`；
- `error_type`：provider、timeout、rate_limit、schema_validation、business_invariant、internal；
- `retryable`；
- `safe_message`；
- `technical_summary`；
- `occurred_at`。

不得把 API Key、完整请求头或不必要的完整简历写入错误字段。

## 9. 持久化边界

关系数据库至少保存逻辑文档、文档版本、blocks、分析任务、节点运行、结构化 Agent 输出、Review 轮次和最终报告。原始上传文件保存在本地持久化目录，数据库保存安全路径、hash 和元数据。

Agent Schema 与数据库表不要求一一对应。数据库模型服务于查询、版本和恢复；Agent Schema 服务于受控通信。二者通过明确 Mapper 转换，避免 ORM 对象直接成为模型上下文。

