# CareerTrace 数据模型设计

> 关联文档：[产品概述](./product-overview.md)｜[MVP 用户流程](./mvp-user-flow.md)  
> 状态：MVP 逻辑模型已确认；物理 schema 在 M0 固化  
> 更新时间：2026-09-12

## 1. 目标

数据模型应支持职业材料的长期保存、证据可追溯、职业事实的用户确认、JD 分析与用户反馈闭环；同时不将模型临时推理和未经确认的内容无差别写入长期职业记忆。

## 2. 已确认的设计原则

### 2.1 单档案 MVP，预留多用户能力

- 首版不实现注册、登录、IP 识别或用户名作为访问凭据；
- 系统首次初始化时创建一个持久化的默认职业档案（`default_profile`）；
- 页面关闭、重新打开、服务重启后，材料、证据、职业事实、JD 分析、建议和反馈均从持久化数据库恢复；
- 所有业务数据仍通过 `profile_id` 归属到职业档案，为未来接入邮箱验证码或 OAuth 等正式认证方式预留；
- 首版没有访问隔离，因此仅面向本地或私有演示实例，不面向多个陌生用户公开使用。

### 2.2 通用职业模型，首版优先技术岗位

- 底层使用通用的职业档案、职业事实、能力、职责、成果和证据概念，不写死为代码、技术栈或软件项目；
- 技术岗仅是首个验证人群，首版的解析策略、能力分类、提示词和演示样例优先围绕该人群；
- 后续可通过职业方向模板扩展到产品、设计、运营等岗位，而不重构核心数据模型。

### 2.3 材料、版本与证据的可追溯关系

```text
材料 Material
→ 材料版本 MaterialVersion（创建后只读）
→ 证据片段 Evidence（定位至该版本中的原文）
```

- 用户更新同一份材料时创建新版本，不覆盖旧版本；
- 每个证据片段保存来源材料版本与原文定位信息；
- 首版按语义完整的小段切分证据，通常是一段或一条项目 bullet；后续可独立优化切分策略。

### 2.4 职业事实的确认状态

| 状态 | 含义 | 可否单独支撑关键建议 |
| --- | --- | --- |
| 候选 | 系统从材料抽取，尚未被用户确认 | 否 |
| 已确认 | 用户确认候选事实 | 是 |
| 已编辑确认 | 用户修改后确认，作为可信输入 | 是 |
| 已否决 | 用户明确不认可 | 否，且不参与后续生成 |

- 原始证据可用于展示和辅助检索；
- 候选事实只用于发现线索和协助用户审核，不能单独支撑强结论；
- 关键匹配结论和建议优先引用已确认/已编辑确认事实及其来源证据。

### 2.5 建议与用户反馈

- 系统输出带证据引用的修改建议和可复制参考表述；
- 系统不在线编辑、排版、导出或自动改写用户简历；
- 用户对建议的确认、编辑与否决将保存为反馈，可更新表达偏好或产生待确认事实候选；
- 用户自行修改后重新导入简历时，才会形成新的材料版本。

## 3. 落库原则

- 身份、外键、生命周期状态、版本、启用状态、审计时间和高频过滤条件使用独立列；类型差异明显的扩展属性可使用 JSONB。
- 需要反向查询、唯一性或来源完整性约束的关系必须使用关联表，不能隐藏在 JSONB 中。
- 长期职业对象、任务 checkpoint、模型调用记录和缓存各自存储；checkpoint 不充当业务事实库，缓存不充当历史记录。
- 具体实体、JSONB 边界和索引要求见第 10、15、17 节；物理 schema 在 M0 通过 Alembic 迁移固化。

## 4. 证据片段（Evidence）

### 定义

Evidence 是用户材料中可回看的原文片段，不是模型对材料的总结，也不代表对应的职业事实已经被用户确认。它回答“这项主张的原始依据在哪里”。

### 字段原则

| 信息 | 说明 |
| --- | --- |
| 原文文本 | 保留语义完整的原话。 |
| 来源材料与版本 | 指向唯一的 Material 与 MaterialVersion。 |
| 原文位置 | 保存标题、段落序号、字符范围等信息，以便回跳来源。 |
| 片段类型 | 如正文、项目 bullet、技能列表、标题。 |
| 检索状态 | 用户可停用敏感、过时或不想参与生成的片段。 |
| 解析信息 | 记录生成时间、解析任务等运行信息，供排错使用。 |

### 约束

- Evidence 仅属于一个材料版本，原文及其来源不因后续材料编辑而被覆盖；
- 首版按自然段或一条项目 bullet 等语义完整小段切分，后续可独立迭代切分策略；
- 一条 Evidence 可同时支撑多个职业事实、匹配结果或建议。

## 5. 职业事实（CareerFact）

### 定义

CareerFact 是从材料提炼或由用户提供、可供长期复用的职业结论。它回答“用户真实具备、做过或偏好什么”。

事实保持短小、原子化：一条事实应尽量表达一个可被单独匹配的结论，而不是复制整段项目介绍。例如，“在 CareerTrace 项目中使用 LangGraph 编排多轮 Agent 工作流”是一条事实；完整项目介绍可拆成多条职责、技术和成果事实。

### 字段原则

| 信息 | 说明 |
| --- | --- |
| 事实类型 | 教育、项目、实习/工作、技能、职责、成果、证书/竞赛/论文等通用类别。 |
| 简短标题与事实表述 | 用于档案展示和语义检索。 |
| 结构化属性 | 按类型保存项目名、组织、角色、时间、技术、成果等键值信息。 |
| 确认状态 | 候选、已确认、已编辑确认或已否决。 |
| 证据关联 | 可关联零或多条 Evidence。 |
| 来源与支持类型 | 材料抽取、用户手动声明、澄清回答；区分原文支持与用户背书。 |
| 生成可用状态 | 用户可保留某项事实，但禁止其参与后续检索与生成。 |
| 来源方式 | 材料自动提取、用户手动添加，或用户在澄清中确认。 |
| 确认记录与时间信息 | 记录确认/否决动作及创建、更新时间。 |

### 约束

- 一项 CareerFact 可由多条 Evidence 共同支撑；
- 用户手动添加的事实可暂时没有材料 Evidence，但必须标记为“用户手动确认”，与材料支持的事实区分；
- 候选事实可辅助检索和审核，但不能单独支撑关键建议；已确认或已编辑确认事实可作为高可信长期记忆；
- 已否决或被用户停用的事实不得参与后续生成。

## 6. Agent 对事实与证据的使用边界

```text
JD
→ 拆解岗位要求
→ CareerFact 提供相关职业经历的检索线索
→ Evidence 提供原始材料依据与主张核验
→ 形成充分支持 / 部分匹配 / 档案证据缺口 / 待澄清的结论
→ 输出带 Evidence 引用的建议
```

- CareerFact 是职业档案的结构化索引和初步线索，用于定向召回、过滤与压缩上下文；
- Evidence 是最终可展示的原始凭证，用于核验关键主张和向用户解释来源；
- 模型不得只因关键词相似或存在候选事实，就将未经证据核验的结论写成确定事实。

## 7. JD 与岗位要求

### JD（JobDescription）

JD 保存用户输入的原始岗位描述与可选元信息：显示名称、公司、岗位、地点、来源链接、创建时间和版本。原始 JD 文本始终保留；用户更新 JD 时应创建新快照而非覆盖旧内容。

首版允许公司、地点和来源缺省。一个 JD 描述岗位本身，不包含某位用户的匹配结论。

### 岗位要求（Requirement）

Requirement 是从 JD 中抽取的、可被独立匹配的原子化要求。它保存：

| 信息 | 说明 |
| --- | --- |
| 要求表述 | 系统提取、用户可读的一句完整要求。 |
| 类型 | 岗位职责、必备条件、加分项、任职资格或隐含能力。 |
| 重要程度 | 关键、高、一般；由系统建议，用户可调整。 |
| 能力维度 | 技术技能、项目经验、领域知识、沟通协作、教育/资质等。 |
| 关键词 | 用于检索辅助的技能、工具或领域关键词。 |
| JD 原文依据 | 原始 JD 中的段落或文本范围。 |
| 显式性 | 明确写出，或由系统推断的隐含能力。 |
| 用户状态 | 正常、用户编辑、用户删除/忽略。 |

隐含能力必须与显式要求区分，不能被默认视为硬性门槛。用户可以编辑、删除、忽略 Requirement，或调整其重要程度。

## 8. 分析与匹配结果

### 分析（Analysis）

Analysis 是一次可解释的任务快照：它记录在某个职业档案、某个 JD 版本与某套策略下完成的一次分析。

它保存关联职业档案与 JD 版本、参与检索的事实/证据及其当时状态、分析时间、策略版本、运行状态，以及整体匹配概览、优势、缺口和待澄清事项。它不保存模型完整推理过程。

### 匹配结果（Match）

每条 Match 对应一次 Analysis 中的一条 Requirement。它连接岗位要求、职业主张与原始证据，并包含：

| 信息 | 说明 |
| --- | --- |
| 匹配结论 | 充分支持、部分匹配、档案证据缺口或待澄清。 |
| 简短理由 | 对结论的可读解释。 |
| 充分性 | 高、中、低，表达证据强度而非虚假的精确概率。 |
| 关联 CareerFact | 参与本次判断的职业主张。 |
| 关联 Evidence | 用于核验和展示来源的原始依据。 |
| 可表达边界 | 支持“参与、负责、主导、有成果”等何种强度的表述。 |
| 缺失信息/澄清问题 | 证据不足时需要用户补充的信息。 |
| 用户修正 | 用户可对结论更正、否定或标记为不相关。 |

关键结论必须回溯到 Evidence，或明确标记为当次/长期用户声明；两者必须在界面上使用不同来源标签。当支持不足时，系统输出部分匹配、档案证据缺口或待澄清，而不补全事实。

## 9. 建议与用户反馈

### 建议（Suggestion）

Suggestion 是由分析结果触发、可由用户审核的具体行动建议。它不自动编辑用户简历，也不等同于新的职业事实。

每条 Suggestion 应对应一个明确动作，如补充强调、改写表达、弱化/删除、调整顺序或补充澄清。它包含：

| 信息 | 说明 |
| --- | --- |
| 建议类型 | 补充强调、改写表达、弱化/删除、调整顺序、补充澄清等。 |
| 建议位置 | 目标简历栏目、项目或字段；首版可使用文字提示。 |
| 问题说明 | 当前表达不足或风险的原因。 |
| 建议动作 | 用户可执行的修改动作。 |
| 参考表述 | 可复制的参考文本，不自动写入材料。 |
| 优先级 | 高、中、低，受 Requirement 重要程度影响。 |
| 关联 Match | 该建议服务的岗位要求与匹配结论。 |
| 关联事实与证据 | CareerFact、Evidence 及可表达边界。 |
| 生命周期状态 | 待审核、已确认、已编辑确认、已否决、已忽略。 |

“修改建议”和“可复制参考表述”是同一 Suggestion 的不同内容字段：前者解释应如何修改，后者提供可选写法。

### 反馈（Feedback）

Feedback 是用户对一条 Suggestion 的不可变操作记录。它保存对应 Suggestion、操作类型、用户最终文本（仅编辑后确认时）、可选原因、操作时间，以及用户是否允许系统记住该偏好。

操作类型为：确认、编辑后确认、否决、忽略。

### 反馈写入边界

```text
确认建议
→ 保存建议被接受；不自动将建议文本写为职业事实

编辑后确认
→ 保存用户最终文本；可产生待确认表达偏好或待确认事实候选

否决建议
→ 保存否决原因；仅在用户明确授权“记住”时更新表达偏好
```

- 职业事实仍由原始 Evidence 和用户对事实本身的确认控制；
- 建议文本、用户编辑文本和模型草稿均不能自动升级为可信 CareerFact；
- 用户明确授权后，反馈可更新表达偏好，例如避免“精通”等强度措辞；
- 用户自行修改简历并重新导入后，才会产生新的材料版本和新的证据。

## 10. MVP 实体与关系

以下是物理表设计的最低集合。所有 ID 使用 UUID，时间使用带时区的 UTC 时间；API 层负责按用户时区展示。

| 实体/关联表 | 必要字段 | 关键约束 |
| --- | --- | --- |
| `profiles` | `id`, `slug`, `display_name`, `corpus_revision`, `preference_revision`, timestamps | `slug` 唯一；MVP 初始化 `default_profile`；两个 revision 默认从 0 开始 |
| `materials` | `id`, `profile_id`, `kind`, `display_name`, `active_version_id`, `status`, timestamps | 名称不作为身份；删除使用生命周期状态 |
| `material_versions` | `id`, `profile_id`, `material_id`, `version_no`, `content_hash`, `normalized_text`, `parser_version`, `source_format`, `source_filename`, `source_media_type`, `source_file_hash`, `source_size_bytes`, `source_blob`, `status`, timestamps | `(material_id, version_no)` 和 `(material_id, content_hash)` 唯一；源文件与解析结果属于同一不可变快照；创建后内容只读 |
| `evidence` | `id`, `profile_id`, `material_version_id`, `text`, `text_hash`, `kind`, `locator_json`, `enabled`, `superseded_at`, timestamps | 原文和 locator 创建后只读；同版本稳定切分应可去重 |
| `career_facts` | `id`, `profile_id`, `fact_type`, `statement`, `attributes_json`, `review_status`, `support_status`, `source_type`, `enabled`, `revision`, timestamps | 用户审核状态与当前支持状态相互独立；正文更新使用乐观锁；不得硬覆盖历史审核记录 |
| `career_fact_evidence` | `career_fact_id`, `evidence_id`, `support_type`, `created_at` | 复合唯一；`support_type` 为 `direct/partial/context/contradicts` |
| `fact_relations` | `from_fact_id`, `to_fact_id`, `relation_type`, `created_at` | `duplicate_of/supersedes/conflicts_with/supplements`；禁止自关联 |
| `fact_reviews` | `id`, `profile_id`, `career_fact_id`, `action`, `before_json`, `after_json`, `created_at` | 追加式，不更新、不删除 |
| `job_descriptions` | `id`, `profile_id`, `display_name`, optional metadata, timestamps | 岗位逻辑容器 |
| `job_description_versions` | `id`, `profile_id`, `job_description_id`, `version_no`, `raw_text`, `content_hash`, timestamps | 原文快照只读；Requirement 属于版本而非容器 |
| `requirements` | `id`, `profile_id`, `jd_version_id`, `statement`, classification fields, `locator_json`, `user_status`, `revision` | 用户编辑产生 revision；编辑后旧分析失效 |
| `analyses` | `id`, `profile_id`, `jd_version_id`, `target_material_version_id`, `corpus_revision`, `policy_version`, `model_config_json`, `status`, timestamps | 固定本次输入快照；终态不可重新进入运行态 |
| `analysis_jobs` | `id`, `profile_id`, `analysis_id`, `job_type`, `status`, `idempotency_key`, lease/retry fields, `last_error_code`, timestamps | `idempotency_key` 唯一；任务领取必须原子化 |
| `matches` | `id`, `profile_id`, `analysis_id`, `requirement_id`, conclusion fields, `input_snapshot_json`, timestamps | `(analysis_id, requirement_id)` 唯一 |
| `match_facts` / `match_evidence` | Match 与 Fact/Evidence ID、角色 | 复合唯一；保存实际参与判断的数据，不只保存最终引用 |
| `suggestion_plans` | `id`, `profile_id`, `analysis_id`, `target_material_version_id`, `preference_revision`, budget fields, `input_snapshot_json`, timestamps | 固定全局整合使用的偏好版本、来源和篇幅预算；同一 Analysis 可追加新版计划但不能覆盖历史 |
| `suggestions` | `id`, `profile_id`, `analysis_id`, `target_material_version_id`, target locator, content fields, `status`, `dedupe_key`, timestamps | `(analysis_id, dedupe_key)` 唯一；必须绑定目标材料版本 |
| `suggestion_sources` | Suggestion 与 Match/Fact/Evidence ID、claim span | 支持一条建议中的逐主张来源，而不只是整段引用 |
| `feedback` | `id`, `profile_id`, `suggestion_id`, `action`, `final_text`, `reason`, `remember_preference`, `idempotency_key`, `created_at` | 追加式；`idempotency_key` 唯一 |
| `preference_rules` | `id`, `profile_id`, `scope`, `rule_type`, `value_json`, `status`, `source_feedback_id`, timestamps | 只保存明确授权的可解释规则；不得保存隐式人格推断 |
| `model_calls` | `id`, `profile_id`, `analysis_id`, `purpose`, provider/model/prompt/schema versions, usage/latency/status/error fields | 不保存思维链；默认不保存完整敏感提示词 |
| `embeddings` | owner type/id, `provider`, `model`, `dimension`, `content_hash`, `embedding`, timestamps | 模型或内容变化后重建；同一配置和内容唯一 |

跨 Profile 外键必须在数据库层防止串联。推荐让关联表同时携带 `profile_id`，并使用复合外键或领域层加数据库约束验证归属，而不是只依赖 API 检查。

当前单用户 MVP 将不超过 10 MB 的上传原文件保存在 `material_versions.source_blob`，便于让版本、哈希与原文件在同一事务内提交。后续迁移到对象存储时，必须保留 `source_file_hash`，并以不可变对象键替代 `source_blob`；不得只保存可被覆盖的文件路径。

## 11. 可信度与来源模型

不要使用单一 `confidence` 假装表达所有可信维度。MVP 使用以下独立字段：

- `review_status`：`candidate/confirmed/edited_confirmed/rejected`；表示用户是否审核模型提炼。
- `support_status`：`valid/needs_review/invalid`；表示当前有效来源是否仍足以支持该事实，不代表用户是否确认。
- `source_type`：`material_extraction/user_manual/clarification`；表示主张从哪里产生。
- `support_type`：每条 Fact—Evidence 关系的直接、部分、上下文或矛盾支持。
- `enabled`：用户是否允许其参与新的检索与生成。

允许的生成边界：

| 来源情况 | 可否检索 | 可否支撑关键表述 | UI 标签 |
| --- | --- | --- | --- |
| 已确认 + 直接 Evidence | 是 | 是，仍受 Evidence 表达边界限制 | 材料支持 · 已确认 |
| 未审核候选 + 直接 Evidence | 是，仅作线索 | 只可复述原文明示内容；不得升级职责/结果强度 | 材料原文 · 待审核 |
| 用户手动确认，无 Evidence | 是 | 是，但必须显式标为用户声明 | 用户声明 |
| 当次澄清，尚未写入长期事实 | 仅当前 Analysis | 是，仅限当次，并显示来源 | 本次回答 |
| 已否决、停用或来源版本失效 | 否 | 否 | 不展示于新结果 |

“抽取置信度”只用于安排审核优先级，不能提升事实可信等级。

`review_status` 和 `support_status` 必须分别判断。例如，一条事实可以同时是 `confirmed + needs_review`：用户过去确认过该事实，但当前支撑它的材料已被替代或删除。在重新关联有效 Evidence 或被用户明确转为用户声明前，它不能支撑新的关键表述。

`support_status` 的判定规则：

- `valid`：存在至少一条当前有效且足以支持该事实的 Evidence，或存在仍有效的明确用户声明；
- `needs_review`：原支持因材料替代、删除或冲突而发生变化，需要重新关联 Evidence 或由用户重新确认；可用于档案维护和保守的原文发现，不能支撑新的强主张；
- `invalid`：经用户或核验流程确认已无有效支持，不参与新的检索与生成。

这里的“有效 Evidence”是指：所属材料及版本仍允许参与新分析、Evidence 已启用且未删除/替代，并且 Fact—Evidence 的 `support_type` 足以支持当前事实。仅有 `context` 或 `contradicts` 关系不构成有效支持。

## 12. 版本、替代与失效规则

1. `MaterialVersion`、`JobDescriptionVersion`、Evidence 原文、审核记录和 Feedback 都是追加式不可变对象。
2. Material 的 `active_version_id` 指向默认参与新分析的版本。创建新版本后，旧版本 Evidence 默认标记为 `superseded`，除非用户明确保留多个版本同时有效。
3. 新版本导入后应运行差异关联：复用、修改、删除、新增。旧 CareerFact 不自动删除；若不再存在有效 Evidence 且不是仍有效的用户声明，则将 `support_status` 设为 `needs_review`，并禁止其支撑新的强主张。
4. 编辑已确认 CareerFact 时增加 `revision` 并写入 `fact_reviews`；若编辑内容超过关联 Evidence 的支持边界，其来源标签必须包含用户声明。
5. Analysis 固定 `jd_version_id`、`target_material_version_id`、`corpus_revision`、策略和模型配置。档案随后变化不改写历史结果，只把它标为 `stale` 并允许重新分析。
6. Requirement 文本、重要度或用户状态改变后，关联未完成 Job 取消；既有 Match/Suggestion 保留为历史但标为失效。
7. Suggestion 必须绑定目标简历版本。目标材料变化后不得宣称旧位置仍可直接应用。

## 13. Evidence 定位规范

字符范围不能作为唯一定位方式，因为标准化或解析库升级可能改变偏移。`locator_json` 至少包含：

- 原始文件哈希与材料版本 ID；
- 页码（适用时）、结构路径、段落/列表项序号；
- 标准化文本的 `start_char/end_char`；
- Evidence 原文哈希和短引用锚点；
- parser 与 normalization 版本。

回跳时先校验版本和文本哈希，再使用结构位置；定位失败时展示完整版本并标记“精确定位不可用”，不得悄悄跳到近似文本。

## 14. 状态机与数据库不变量

- Match 内部枚举固定为 `supported/partial/evidence_gap/needs_clarification`；中文展示分别为“充分支持/部分匹配/档案证据缺口/待澄清”。Provider 失败、预算未执行和任务取消都不是 Match 结论。
- MaterialVersion：`pending → parsing → ready | failed`；`ready` 内容不可修改。
- Analysis/Job：`pending → running → awaiting_user_clarification → running → completed`，任意非终态可进入 `failed/cancelled`；终态不可倒退，只能创建新任务。
- Suggestion：`pending_review → accepted | edited_accepted | rejected | ignored | invalidated`。
- Review 状态只有明确用户动作能进入 `confirmed/edited_confirmed/rejected`。
- Support 状态转换独立于 Review：有效来源消失或发生冲突时可由确定性领域服务转为 `needs_review`；重新关联充分来源或用户重新确认声明后转为 `valid`；确认无支持后转为 `invalid`。
- 所有写接口接受 idempotency key；重复请求返回原结果，不重复创建记录。
- Profile、版本、事实、分析和引用之间不得跨租户关联。
- 已删除/停用/替代对象不得出现在新检索结果，但历史 Analysis 仍可通过快照解释当时结论。

## 15. 缓存与修订号

不要使用含义模糊的单一 Profile 更新时间作为缓存键：

- `corpus_revision`：任何会影响检索集合或支持边界的事实、Evidence、活跃版本变化时递增；
- `preference_revision`：表达偏好变化时递增，只影响建议生成；
- `requirement_revision`：要求文本、分类或重要度变化时递增；
- 缓存键还包含切分、Embedding、检索策略、Prompt、Schema 和模型版本。

计数器递增与业务写入必须在同一事务中完成。

## 16. 删除、保留与隐私

- MVP 提供材料级删除和档案级清空。材料删除必须覆盖该材料的原始文件、MaterialVersion、Evidence、Embedding、缓存和 Fact—Evidence 关联，但不得笼统删除 CareerFact。
- 删除或替代 Evidence 后，系统必须重新计算所有受影响 CareerFact：仍有其他有效 Evidence 的保持 `valid`；仍有效的用户手动声明保持 `valid`；否则转为 `needs_review` 并退出新的强主张生成。只有档案级清空或用户明确删除事实时才删除 CareerFact 本身。
- 默认采用先标记、后台清理的删除流程，并向用户展示是否已完成；文件不存在也应保证操作幂等。
- 日志、异常和模型调用记录不得包含完整简历/JD、联系方式、访问令牌或原始文件路径。
- 在公开部署之前必须明确保留周期、备份删除、模型供应商数据政策、用户导出和账户删除流程。

## 17. MVP 实现取舍

- 类型差异较大的 `attributes_json`、`locator_json`、模型配置和输入快照可以使用 JSONB；身份、状态、外键、时间、启用状态和高频过滤字段必须列化。
- 不在 JSONB 中隐藏 Fact—Evidence、Match—Evidence、Suggestion—Source 等需要完整性约束和反向查询的关系。
- 第一版可以使用 PostgreSQL 精确检索 + 全文检索跑通链路；pgvector 接口保留，但向量排序只有在基线评测证明有收益后才作为默认路径。
