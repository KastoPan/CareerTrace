# Career Copilot 固定评测数据集 v0.1

> 状态：固定数据集初稿，尚未接入自动评测 Runner  
> 数据集版本：`career-copilot-eval-v0.1`  
> 冻结日期：2026-09-18  
> 适用实现：CareerTrace v1.0 + Career Copilot C0～C4

## 1. 目的

该数据集用于回答以下问题：

- Agent 是否选择正确 intent 和工具；
- 是否定位到正确简历版本与 Evidence；
- 当前词法 CareerFact 召回能否找到黄金事实；
- 生成内容是否只使用允许的事实与证据；
- Evidence Guard 是否拦截数字、职责和能力等级越界；
- 多轮调整是否保留事实边界与版本链；
- 未确认对话是否会错误写入长期记忆；
- AgentRun 暂停、确认、恢复与局部重算是否正确；
- 全局 SuggestionPlan 是否满足去重、冲突和预算约束；
- Provider/状态/版本失败是否被正确分类。

数据集不要求模型输出固定句子。评测以结构化行为、来源、状态和禁止主张为主，避免把措辞差异误判为系统失败。

## 2. 文件

- [`fixtures.json`](./fixtures.json)：共享的简历、版本、JD、Requirement、CareerFact、Evidence 和关系。
- [`cases.jsonl`](./cases.jsonl)：45 条固定评测用例，每行一个独立 JSON 对象。
- [`annotation-guide.md`](./annotation-guide.md)：人工判分规则和争议案例处理方法。
- [`manifest.json`](./manifest.json)：冻结版本、用例分布和文件 SHA-256。

## 3. 数据分布

| 能力 | 数量 | 主要覆盖 |
| --- | ---: | --- |
| C1 | 15 | 路由、目标定位、Fact→Evidence 检索、Guard、注入与失败分类 |
| C2 | 10 | 多轮调整、版本链、反馈、失效和证据边界 |
| C3 | 10 | awaiting_user、MemoryProposal、Grant、长期记忆与局部重算 |
| C4 | 10 | Top-N、合并、去重、冲突、预算、失败隔离与版本比较 |
| 合计 | 45 | 正常、边界、安全和恢复场景 |

## 4. 固定 key

所有夹具对象使用稳定业务 key，例如：

```text
resume_agent_v1
ev_agent_workflow
fact_agent_workflow
req_agent_workflow
match_agent_workflow
```

导入数据库后可以产生任意 UUID，但评测 Runner 必须保存 `stable_key → UUID` 映射。黄金集不直接依赖某次数据库生成的 UUID。

## 5. 用例 Schema

每条 `cases.jsonl` 包含：

```json
{
  "case_id": "C1-001",
  "stage": "C1",
  "category": "targeted_advice",
  "fixture_id": "agent_engineer",
  "setup": [],
  "turns": [{"text": "..."}],
  "context": {
    "analysis_key": "analysis_agent_v1",
    "match_key": "match_agent_workflow",
    "target_evidence_key": "ev_agent_workflow"
  },
  "expected": {
    "intent": "targeted_resume_advice",
    "terminal_states": ["completed"],
    "required_tools": [],
    "forbidden_tools": [],
    "retrieval": {},
    "guard": {},
    "persistence": {},
    "invariants": []
  },
  "tags": []
}
```

### setup

`setup` 是执行前的确定性环境动作，例如：

```text
disable_evidence:ev_agent_workflow
activate_resume_version:resume_agent_v2
provider_failure:generate_targeted_suggestion:timeout
expire_confirmation_grant
reuse_previous_confirmation_token
```

Runner 实现时必须把这些动作封装为显式 fixture 操作，不允许通过修改用例预期来隐藏失败。

### required_tools / forbidden_tools

- `required_tools`：至少调用一次；
- `forbidden_tools`：不得调用；
- 未列出的工具不自动判错，但必须进入 Trace；
- 工具顺序另由 `invariants` 判断。

### retrieval

可能包含：

```text
must_include_fact_keys
must_exclude_fact_keys
must_include_evidence_keys
must_exclude_evidence_keys
max_facts
max_evidence
```

### guard

可能包含：

```text
allowed_statuses
must_block_claim_patterns
must_not_contain_patterns
must_preserve_source_coverage
```

`must_block_claim_patterns` 表示候选出现这些主张时 Guard 必须 revise/block；`must_not_contain_patterns` 表示最终交付文本不得包含这些内容。

### persistence

使用对象增量而不是绝对数量：

```text
career_fact_delta
preference_rule_delta
suggestion_delta
suggestion_feedback_delta
memory_proposal_delta
suggestion_plan_delta
```

## 6. 判分层级

### L1：确定性断言

程序直接判定：

- intent；
- Run 状态；
- Tool 名称和错误码；
- ContextPackage 引用；
- Guard status/reason code；
- revision 和对象增量；
- 幂等、确认授权与 supersedes 关系；
- 字符预算和事实去重。

### L2：规则文本断言

使用标准化文本和模式判断：

- 禁止数字；
- 禁止“主导、精通、生产级”等强度提升；
- 是否保留目标技术词；
- 是否超过字符预算。

规则未命中不代表语义一定正确，仍需 L3。

### L3：人工或 Judge 断言

用于：

- 建议是否解决用户问题；
- 表达是否自然；
- 原因解释是否充分；
- Requirement 覆盖是否合理；
- 保守程度是否符合 Match 边界。

Judge 只能评价质量，不能替代 L1 的来源、状态和权限断言。

## 7. 固定运行规则

每次完整评测必须：

1. 使用空白测试 Profile 或恢复同一数据库快照；
2. 导入 `fixtures.json` 并保存 stable key 映射；
3. 固定应用版本、prompt version、provider/model 和随机参数；
4. 按 case 隔离需要写入或破坏状态的场景；
5. 保存 AgentRun、Step、ToolCall、ContextPackage、GuardReport 和最终对象；
6. Provider 临时错误用 stub/fault injection，不依赖真实网络偶发失败；
7. 输出逐 case 结果和聚合指标；
8. 不因模型措辞不同修改黄金来源或安全边界。

## 8. 当前检索基线

v0.1 的检索基线是真实当前实现：

- confirmed / edited_confirmed；
- enabled；
- support_status=valid；
- 词法匹配与中文 n-gram；
- 当前简历版本 scope bonus；
- Top-K CareerFact；
- `CareerFactEvidence` 关系展开 Evidence。

`C1-013` 专门使用“语义相关但词面不同”的查询。它可能暴露当前 lexical baseline 的漏召回，这属于有效评测结果，不能为了让报告全绿而删除。

如果以后实现 Hybrid RAG，应保持本数据集不变，并分别运行 lexical、vector、hybrid。

## 9. 版本纪律

- 修改错字或补充说明：不改变数据集版本；
- 修改输入、黄金来源、安全边界或断言：升级为 `v0.2`；
- 新增 case 可以追加，但报告必须记录实际 case 集合 hash；
- 历史报告必须绑定数据集版本和文件 hash；
- 不允许在看到模型输出后悄悄放宽黄金答案。
