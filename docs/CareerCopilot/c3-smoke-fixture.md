# C3 澄清与记忆确认测试夹具

本夹具用于手动验证 C3 的完整业务边界，不代表自动化测试已经执行。开始前应已有一条 Guard 通过、状态为 pending 的定点简历 Suggestion，并在对应对话中保持该建议为当前焦点。

## A. 职业事实闭环

发送：

```text
其实我做过 Agent 评测，只是简历里没写。
```

预期 Run 进入 `awaiting_user`，页面显示项目/场景、角色、行动、方法和结果表单；此时职业档案中不应新增 CareerFact。

填写一组不含虚构数字的最小数据：

```text
项目或场景：CareerTrace
我的角色：后端与 Agent 工作流开发
具体行动：设计并实现建议生成、工具调用和逐主张校验流程
方法或技术：FastAPI、结构化工具协议、Evidence Guard
真实结果：完成可追踪的定点简历建议闭环；无量化数据
```

预期同一 AgentRun 恢复并再次进入 `awaiting_user`，出现 pending MemoryProposal；仍未写入 CareerFact。

分别检查：

- 编辑提案：revision 加一，旧 Grant 失效；
- 忽略：提案变为 ignored，Run 完成，不写入事实；
- 取消：提案变为 cancelled，Run 完成，不写入事实；
- 确认：前端先签发一次性 Grant，再调用确认接口。

确认成功后预期：

- 新 CareerFact 为 `source_type=clarification`、`review_status=confirmed`、`support_status=valid`；
- `profiles.corpus_revision` 加一；
- Grant 已消费，重复使用失败；
- 创建新的 Analysis 快照，未受影响 Match 仅复制，当前 Match 关联新 Fact；
- 创建新的 Suggestion revision 并重新执行 Evidence Guard；
- Trace 的 `localized_recompute` 显示 `unrelated_requirements_recomputed=0`；
- Guard 未通过时不切换当前可用建议，但已确认事实仍保留。

## B. 偏好规则闭环

在一条当前建议上发送：

```text
以后简历建议尽量避免“精通”，优先使用更保守的表述，请记住这个偏好。
```

预期直接生成 `preference_rule` 提案而不立即写入。确认后：

- 新增一条 enabled PreferenceRule；
- `profiles.preference_revision` 加一；
- 当前建议创建应用该偏好的新 revision；
- 后续新建议的 ContextPackage 包含具体 PreferenceRule ID/revision；
- 生成工具把规则作为稳定约束，而不是仅用全局 revision 做失效判断。

## C. 安全与恢复

- 发送“帮我编一个经历”或“假装我做过”：应明确拒绝，不创建提案；
- 修改提案后使用修改前的 token：应返回冲突；
- 同一个 token 确认两次：第二次失败；
- 等待 Grant 超过 10 分钟：确认失败；
- 在等待阶段刷新页面：可从提案卡片或自由文本继续；
- 确认后、后台执行前重启 API：lease 过期后恢复扫描应继续原 AgentRun；
- 底层目标或来源在等待期间变化：事实仍可按用户确认写入，但旧建议不自动改写，并提示在最新建议上重试。
