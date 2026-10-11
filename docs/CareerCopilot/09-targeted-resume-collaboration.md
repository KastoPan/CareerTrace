# 09：定点简历修改协作

## 目标

定点简历协作是 Career Copilot 的首要产品任务：用户围绕一份明确 JD、某一版简历及其中一个项目、栏目或 bullet，与 Agent 讨论“为什么要改、应该怎么改、最多能写到什么程度”。

它不是脱离原文的简历生成器，也不是自动编辑器。输出必须同时绑定目标位置、岗位要求、职业事实和原始 Evidence。

## 任务坐标

一个可执行的修改任务至少需要四个坐标：

```text
JDVersion
+ Target MaterialVersion
+ Target Locator
+ Career Evidence Scope
```

| 坐标 | 作用 | 缺失处理 |
| --- | --- | --- |
| `jd_version_id` | 明确针对哪份岗位要求 | 若会话只有一个最近 Analysis，可建议使用；否则询问用户选择 |
| `target_material_version_id` | 固定哪一版简历 | 不默认使用过期版本；多个候选时询问 |
| `target_locator` | 标识栏目、项目、bullet 或字符区间 | 尝试结构化解析；歧义时展示候选位置 |
| 证据范围 | 确定可使用的 CareerFact/Evidence | 默认使用当前 Profile 中有效且启用的来源 |

`target_locator` 至少包含：

```json
{
  "section": "projects",
  "entity_name": "CareerTrace",
  "item_index": 1,
  "start_char": 320,
  "end_char": 378,
  "text_hash": "sha256",
  "parser_version": "resume-structure-v1"
}
```

字符范围不是唯一定位依据。执行前必须使用材料版本、结构路径和文本哈希共同校验；不能精确定位时转入用户选择，不能修改或评论近似位置。

## 两种入口

### 上下文入口

用户从简历项目、bullet、Match 或 Suggestion 点击“与 Copilot 讨论”。前端随新 Conversation 或 Turn 传递不可见的受信任上下文引用，而不是把 ID 拼进自然语言：

```text
entrypoint = resume_target | match | suggestion
target_material_version_id
target_locator / match_id / suggestion_id
optional analysis_id
```

服务端重新校验所有对象属于当前 Profile、版本仍有效、引用关系成立。前端传入的 ID 只是候选引用，不构成权限证明。

### 自由问答入口

用户直接输入“CareerTrace 项目第二条怎么改”。Agent 可从当前会话焦点和最近有效 Analysis 推断目标；如果存在多个可能目标，必须提出一次最小澄清，而不是自行选择。

## 首次建议工作流

```text
接收用户问题与受信任上下文引用
→ resolve_resume_target：解析并校验 JD、简历版本和目标位置
→ get_target_text：读取当前原文及 text_hash
→ get_analysis / get_matches：读取可复用分析
   ├─ 当前 Analysis 有效 → 复用
   └─ 缺失或过期 → 用户已授权“分析”时创建，否则请求确认
→ search_claims：按 Requirement 与目标项目召回有效事实
→ expand_evidence：仅展开可能改变建议的 Evidence
→ build_targeted_suggestion_plan：决定单个目标的问题、动作、优先级和篇幅
→ generate_targeted_suggestion：生成候选文案
→ Evidence Guard：逐主张校验来源、边界、目标和版本
   ├─ pass → 响应
   ├─ revise → 限定违规点重写一次
   └─ block → 输出保守说明或澄清问题
→ 保存 Suggestion、ContextPackage 和可审计 Trace
```

Agent 应尽量复用 v1.0 已有 Analysis、Match 和 Suggestion，不重复实现一套平行的岗位匹配系统。

C1 的 `TargetedSuggestionPlan` 是单个目标的结构化步骤输出，保存在 AgentStep/ContextPackage 中；C4 才引入跨多个项目和 Requirement 的持久化全局 `SuggestionPlan`。

## 输出契约

每条建议包含：

| 字段 | 说明 |
| --- | --- |
| `target` | 简历版本、目标位置和原文哈希 |
| `current_text` | 当前 bullet/段落；只读快照 |
| `problem` | 当前表达相对目标 Requirement 的不足或风险 |
| `action` | 强调、改写、压缩、弱化、删除、调整顺序或补充澄清 |
| `proposed_text` | 可复制的参考表述 |
| `requirement_ids` | 本建议服务的岗位要求 |
| `claim_sources` | 参考表述中各关键主张对应的 Fact/Evidence |
| `expression_boundary` | 允许与禁止的表达强度 |
| `missing_information` | 若补充后可能改变建议的具体信息 |
| `staleness` | 目标版本、档案或偏好是否已变化 |

UI 必须明确区分“修改建议”“参考表述”和“已应用到简历”。MVP 不自动修改 MaterialVersion。

## 多轮建议协作

以下追问复用当前 `SuggestionContext`：

- “更短一点”：只改变字符/字数预算；
- “更保守”：降低表达强度，不能减少来源约束；
- “更突出 Agent 设计”：重新排序已有受支持主张，不能创造新事实；
- “为什么这么改”：解释 Requirement、Match 和 Evidence；
- “换一条证据”：重新检索并生成新 Suggestion revision；
- “其实我做过评测”：进入澄清与 MemoryProposal，不直接写入文案事实。

每次生成形成新的 Suggestion revision，通过 `supersedes_suggestion_id` 关联历史；旧建议不覆盖。只调整语气或长度时不应重新运行完整 JD Analysis。

## 失效与并发

出现以下任一情况，当前 Suggestion Context 失效：

- `target_material_version_id` 不再是用户选择的目标版本；
- 目标位置的 `text_hash` 变化；
- 依赖的 Requirement revision 变化；
- 引用 Fact 的 revision、`support_status` 或 `enabled` 变化；
- Evidence 被停用、删除或其材料版本退出活动范围；
- 对表达有影响的 `preference_revision` 变化。

失效后保留历史记录并说明原因。系统可局部重建建议，但不得把旧文案标为仍可直接应用。

## 首版体验验收

1. 用户能从指定 bullet 发起对话，无需再次粘贴原文。
2. Agent 能说明该 bullet 与哪些 Requirement 有关。
3. 建议中的关键主张都能展开到有效 Evidence 或明确用户声明。
4. “更短/更保守”等追问不会引入新事实。
5. 简历版本或来源状态变化后，旧建议被正确标记失效。
6. 用户拒绝建议不会改动原简历；反馈作为追加记录保存。
