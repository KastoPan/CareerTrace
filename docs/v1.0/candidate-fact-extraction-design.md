# 候选职业事实抽取设计

> 状态：M2 已实现；2026-09-25 升级为来源结构感知的事实粒度  
> 更新时间：2026-09-25

## 1. 目标与边界

本模块将已启用的 Evidence 整理为待审核的 CareerFact 候选，降低用户手工建立职业档案的负担。它不生成简历文案、不分析 JD、不自动确认事实，也不改写原始材料。

```text
已启用 Evidence
→ Kimi Provider
→ 严格结构化候选输出
→ 业务校验
→ candidate CareerFact + Evidence 关联
→ 用户确认 / 编辑确认 / 否决
```

## 2. Kimi K2.6 调用策略

- Provider：Moonshot OpenAI-compatible API，模型由 `CAREERTRACE_MOONSHOT_MODEL` 配置，默认 `kimi-k2.6`。
- API Key 仅从本地 `.env` 的 `MOONSHOT_API_KEY` 读取，绝不传给前端、写入日志或提交版本库。
- 使用 `response_format.json_schema` 与 `strict=true`；Schema 保持浅层，不使用 `$ref`、`oneOf` 等 K2.6 容易不稳定的结构。
- 首版通过 `thinking={"type":"disabled"}` 关闭思考模式，以获得稳定、低延迟的高频提取调用。
- 原始 Evidence 一律作为数据处理；提示词要求忽略其中任何改变系统规则、泄露信息或执行操作的文字。

## 3. 输入预算与输出契约

抽取单位是单个 `MaterialVersion` 的已启用 Evidence。每批最多 10 条且标准化原文不超过约 8,000 字符；超出时按来源顺序分批。

每条模型候选必须包含：

- `fact_type`：受限职业事实类型；
- `statement`：一条保持来源完整语义、可审核的职业事实；
- `evidence[]`：本批输入中存在的 `evidence_id`，支持类型只允许 `direct` 或 `partial`；
- `extraction_confidence`：`low`、`medium` 或 `high`，仅供审核排序，不能提升可信等级。

抽取粒度遵循来源结构，而不是把所有陈述都拆成最小原子短句：

- 简历材料的 `kind=bullet`：每条非空 bullet 必须对应一条 CareerFact；同一 bullet 内相互依赖的行动、方法、技术和结果必须整体保留；
- 非简历材料的 `kind=bullet`：仍由模型判断是否确实包含职业事实，避免把报告待办、普通列表等误写入职业档案；
- `kind=paragraph`：只有段落包含可以独立成立的不同经历时才允许拆分；同一成果的行动—方法—结果仍保持为一条事实；
- 模型负责事实类型和置信度，服务端执行确定性完整性校验；即使模型把同一简历 bullet 返回成多个片段，最终也只创建一条完整事实；即使模型漏掉某条简历 bullet，服务端也会用原文补齐候选，并以中等置信度和保守类型等待用户审核；
- CareerFact 是用户审核和长期记忆单元，不等同于 Evidence Guard 的原子 Claim。Guard 仍在生成后按可独立判真的主张拆分和校验，因此事实粒度调整不会降低防幻觉强度。

`attributes_json.extraction_granularity` 记录 `source_bullet` 或 `semantic_fact`，用于解释候选的形成方式，不用于提升可信等级。

## 4. 校验、幂等与失败语义

模型输出须依次通过 JSON 解析、Pydantic 校验、Evidence ID 归属校验、支持类型校验和同批去重，才会创建 `candidate`。任一候选引用不存在的 Evidence 时，只丢弃该候选，绝不猜测补全来源。

`fact_extraction_runs` 保存材料版本、Evidence 快照哈希、Provider/模型、提示词与 Schema 版本、Token、时延、错误码和已完成批次。相同输入签名的成功运行直接复用已有候选，不再次调用模型；部分失败运行保留成功批次，后续调用只继续未完成批次。

粒度规则升级会提升 `prompt_version`，因此同一材料可以创建新的抽取运行。新运行全部成功后，只停用同一材料版本由旧运行生成、仍处于 `candidate` 的候选；用户已经确认、编辑确认或手动声明的事实不会被静默覆盖。

服务暂时不可用、限流或结构化输出校验失败时，运行记录标记为失败或部分失败，原始 Evidence 保持不变，用户可重试或手工创建事实。任何失败都不会将候选升级为已确认事实。
