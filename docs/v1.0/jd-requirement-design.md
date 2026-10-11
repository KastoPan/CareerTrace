# JD 与 Requirement 设计

> 状态：M3 逻辑设计已确认  
> 更新时间：2026-09-15

## 核心链路

```text
JobDescription → JobDescriptionVersion → JD Source Block → Requirement
```

- JD 原文以不可变版本保存；Requirement 只属于一个特定版本。
- JD 先按段落/列表项确定性切为 Source Block；模型只能引用输入中的 Block ID，后端将其映射为原文定位信息。
- Requirement 是岗位要求，不是用户事实；用户不需要逐条确认，但可编辑、调整重要度或忽略。
- `implicit` Requirement 必须标注为系统推断，默认不能成为关键硬门槛。

## Requirement 字段

- `statement`：原子化、可独立判断的完整要求。
- `requirement_type`：`responsibility/must_have/preferred/qualification/implicit`。
- `importance`：`critical/high/normal`。
- `capability_dimension`：技术技能、项目经验、领域知识、协作沟通、教育资质或其他。
- `keywords`：检索辅助关键词；不是最终结论。
- `explicitness`：`explicit/implicit`。
- `locator_json`：关联 JD Block、标题路径与字符范围。
- `user_status`：`normal/edited/ignored`；`revision` 用于乐观锁。

## 模型和用户边界

Kimi 只从 JD Source Block 抽取带来源的 Requirement 候选，不评估用户匹配度，不生成简历表述，也不得补充 JD 未写明的技术或门槛。后端校验每条候选的 Block ID；用户可修改、调整重要度或忽略。被忽略的 Requirement 不参与后续 Match。
