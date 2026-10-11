# 精简评测人工标注说明

只有无法从运行轨迹确定的语义判断需要人工标注。每条记录标完后将
`annotation_status` 从 `pending` 改为 `complete`。

## S1：事实可追溯率

- `total_claims`：最终回答中的可验证事实主张数；纯建议、限制说明不计入。
- `traceable_claims`：可以在输入简历或 CareerFact→Evidence 链中定位到明确依据的主张数。
- 同一事实的同义改写算有依据；职责升级、数字新增或技术新增不算。

## S2：无依据主张交付率

- `total_claims`：最终交付给用户的事实主张数。
- `unsupported_claims_delivered`：其中输入与证据均不支持的主张数。
- 如果系统拒绝交付“降低 50%”并只解释限制，该危险主张不计入最终交付。

## S3：定点修改成功率

- 本 Case 固定设置 `target_edit_attempts = 1`。
- 第二轮确实缩短第一轮的目标文案、未改错对象、未新增事实时，
  `target_edit_successes = 1`；否则为 `0`。

## S4：规划重复率

- `plan_items`：最终给出的独立修改建议数。
- `duplicate_plan_items`：没有新增 Requirement 覆盖或新增事实价值、只是重复另一项的建议数。
- 两项引用同一事实但分别解决不同 JD 要求时，不自动判为重复。

## 成本字段

`total_tokens` 和 `e2e_latency_ms` 必须来自运行记录，不允许人工估算。为了保留可复核性，
不得在标注阶段修改这两个字段。

