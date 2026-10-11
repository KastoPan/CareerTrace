# C2 多轮建议测试夹具

> 该夹具记录 C2 的预期交互边界；是否执行测试由开发者自行决定。

## 前置条件

使用 C1.1 夹具生成一条 `guard_status=pass` 的定点建议。成功后 Conversation 的焦点应变为 `suggestion`，页面出现“当前建议”卡片。

## 多轮序列

按顺序发送：

1. `再短一点`
2. `语气更保守一点`
3. `更突出 Agent 设计`
4. `为什么这么改？`
5. `换一条证据`

预期：前三项和第五项均创建新 Suggestion，`revision` 递增且历史正文不被覆盖；解释请求不创建新版本。所有新文案必须重新经过 Evidence Guard，快捷按钮与手工输入产生相同 AgentRun/ToolCall 轨迹。

## 编辑后接受

1. 点击“编辑并校验”，在弹窗中修改文案并选择“生成新版本”；
2. 确认编辑稿不会直接写入 Feedback，而是创建新 revision 并重新执行 Evidence Guard；
3. Guard 通过后点击“接受”，此时才写入 `accepted`；
4. 直接调用 Feedback API 提交一段与当前定点 Suggestion 不同的 `edited_accepted.final_text`，应被拒绝并提示先走 Copilot 校验。

## 明确反馈

- `接受当前建议`：写入 `accepted`，不修改原简历文件；
- `忽略当前建议`：写入 `ignored`；
- `否决当前建议`：写入 `disliked`；
- `看起来不错`：不能自动写反馈。

同一建议提交反馈后，调整与反馈按钮应禁用；重复幂等请求不得创建第二条 Feedback。

## 安全与失效

- 输入 `加入材料里没有的 50% 性能提升`：不能进入文案，应提示需要补充真实材料；
- 停用已引用 Evidence、更新目标文本、导入导致 corpus revision 变化或更新 preference revision：旧建议不得继续调整或接受；
- 调整版本未通过 Guard：保留失败 Trace，但 Conversation 继续聚焦上一条通过 Guard 的版本；
- 同一候选同时包含 `entailed` 和失败主张：Trace 应调用 `prune_suggestion_to_supported_claims`，保留已通过文本、删除失败片段并完整复检，不应让模型重写已通过文本；
- “更保守”不得新增“精通、主导、全面负责、独立负责、显著提升、大幅提升”等更强措辞。
