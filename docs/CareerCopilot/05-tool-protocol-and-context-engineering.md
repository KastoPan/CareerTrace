# 05：工具协议与上下文工程

## 工具集

| 工具类别 | 示例 | 权限 |
| --- | --- | --- |
| 检索 | `search_claims`、`expand_evidence`、`get_analysis` | 只读 |
| 目标定位 | `get_resume_version`、`resolve_resume_target`、`get_target_text` | 只读 |
| 任务 | `create_analysis`、`get_match`、`generate_suggestion` | 显式任务授权 |
| 协作 | `create_memory_proposal`、`record_feedback` | 产生候选动作，不直接写长期事实 |
| 确认写入 | `confirm_fact_proposal`、`confirm_preference_proposal` | 用户确认令牌必需 |

工具输入输出使用 Pydantic/JSON Schema。模型只能选择注册工具和 schema 字段；数据库查询、跨 Profile 过滤、revision 检查和权限控制必须在工具服务端完成。

## Context Package

每次模型调用都保存一个输入可重建、执行可审计的 Context Package：

```text
task / intent / plan step
recent conversation summary
selected CareerFact IDs + revisions
selected Evidence IDs + text hashes
Analysis / Match / Suggestion IDs
preference IDs
token budget, actual token estimate, stop reason
```

更准确地说，Context Package 保证“模型输入可重建、执行决策可审计”，不承诺随机模型输出逐字可复现。它还必须记录 prompt/schema/model 配置版本、会话摘要版本及自身哈希。

其目标不是“给模型最多信息”，而是给模型完成当前步骤所需的最小充分信息。

## 预算与停止

首版预算采用任务策略配置，不固定全局 top-k：

- 先载入 L2 事实，再按事实关系展开 L3 Evidence；
- 每次扩展必须说明原因，例如“当前证据仅为 partial”；
- 达到充分性、Evidence 上限、字符预算或最大工具轮次后停止；
- 预算耗尽时回答当前可确认部分，并说明局限或提出澄清。

右侧上下文面板展示来源数量、预算、停止原因和是否存在长期记忆写入，便于用户审核并作为面试演示材料。

各工具的权限、输入输出、副作用、幂等和错误语义见[工具契约](./11-tool-contracts.md)。
