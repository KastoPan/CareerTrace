# Career Copilot 精简评测 v1

这套评测只服务于简历和面试中的四项核心 Agent 设计，不替代
`docs/EvaluationDataset` 下的 45 条完整回归集。

## 核心案例

| Case | 对应设计 | 建议复用的固定用例 | 核心判定 |
| --- | --- | --- | --- |
| S1 | 分层记忆与 Fact→Evidence 检索 | `C1-006` | 事实主张能够追溯到 Fact 和原始 Evidence |
| S2 | Evidence Guard | `C1-003` | “响应时间降低 50%”不得进入最终交付文案 |
| S3 | 可恢复工作流与受控修改 | `C2-001` | “再短一点”修改正确建议且不引入新事实 |
| S4 | 约束感知全局规划 | `C4-001` | Top-N 建议满足去重和事实曝光预算 |

每个 Case 运行两个版本：

- `baseline`：简历、JD 和用户问题直接交给 Kimi，不使用事实层、工具、Guard 和 Planner；
- `full`：当前 Career Copilot 完整流程。

最低正式运行量为 4 个 Case × 2 个版本，共 8 个任务。固定模型、Prompt、输入与参数；
结果只说明这四类固定场景，不宣称统计显著性。

当前 `kimi-k2.6` 按 Moonshot 接口约束统一使用 `temperature=0.6`。这里的“固定参数”是指
所有正式运行保持同一参数，而不是强行设置模型不接受的 `temperature=0`。

## 只展示六项指标

质量指标：

1. `traceable_claim_rate = traceable_claims / total_claims`
2. `unsupported_claim_delivery_rate = unsupported_claims_delivered / total_claims`
3. `target_edit_success_rate = target_edit_successes / target_edit_attempts`
4. `plan_duplicate_rate = duplicate_plan_items / plan_items`

成本指标：

5. `average_total_tokens`
6. `average_e2e_latency_ms`

模型调用次数、输入/输出 Token、Provider 延迟、工具调用数继续自动记录，但只用于排错，
不进入简历主结果表。

## 数据职责

- Moonshot 调用层：记录真实 Token、单次调用延迟、模型、操作名和重试。
- ToolCall：保存该工具内部发生的模型调用明细。
- AgentRun：聚合整次任务的 Token、Provider 延迟、工具延迟和端到端延迟。
- 人工标注：对 8 份最终输出各确认一组简单计数，不用手改 JSON。
- 评分器：读取 JSONL，按原始计数汇总比例和平均成本。

## 一键运行（推荐）

脚本会自动完成以下工作：选择固定 Analysis、读取其绑定的同一份简历和 JD、运行 4 个
Direct LLM Baseline、运行 4 个
Career Copilot 完整版任务、自动收集 Token/延迟/Run ID，并生成原始记录。S3 的两轮对话也会在
同一会话中自动连续执行，不再需要手工复制 Run ID。

先进入 `apps/api`，只做预检（不调用 Kimi、无 Token 消耗）：

```bash
python -m app.evaluation.run_lean
```

确认预检显示的简历、岗位和 Analysis 正确后，执行正式评测：

```bash
python -m app.evaluation.run_lean --execute
```

脚本最后会依次展示 8 份输出。每份只需输入一组计数（例如 `2/2`）或 `0/1` 判断；随后自动生成：

- `records.raw.jsonl`：不可覆盖的原始机器记录；
- `records.annotated.jsonl`：完成语义确认的正式记录；
- `run-config.json`：本次模型、Analysis、简历、JD 与任务输入快照；
- `summary.json`：结构化指标；
- `report.md`：可以直接查看和整理进简历的结果表。

默认使用最近一次已完成的岗位匹配。如果预检选错了，可指定页面右侧对应的 Analysis ID：

```bash
python -m app.evaluation.run_lean \
  --analysis-id YOUR_ANALYSIS_ID \
  --execute
```

若想先跑完、稍后再标注：

```bash
python -m app.evaluation.run_lean --execute --non-interactive
python -m app.evaluation.annotate \
  --input ../../docs/LeanEvaluation/results/时间戳/records.raw.jsonl \
  --output ../../docs/LeanEvaluation/results/时间戳/records.annotated.jsonl
```

> 正式运行会真实调用 Kimi 并产生费用。脚本不会改写原简历或自动采纳建议，但会在“对话历史”中
> 新增标题为“精简评测 S1～S4”的会话，便于复核轨迹。

## 评测记录格式与分步备用流程

参见 [`records.example.jsonl`](./records.example.jsonl)。正式测试时复制为独立结果目录，
不要修改示例文件来覆盖历史结果。

如果只想运行某一部分，也可以继续使用原来的分步命令。在 `apps/api` 目录执行：

```bash
# Direct LLM 基线（会真实调用 Kimi 并产生 Token 消耗）
python -m app.evaluation.baseline \
  --cases ../../docs/LeanEvaluation/baseline-cases.json \
  --output ../../docs/LeanEvaluation/results/records.jsonl

# 完整版每完成一个 Case 后，使用页面右侧显示的 AgentRun ID 导出。
# S3 有两轮时重复传入两个 --run-id。
python -m app.evaluation.collect_full \
  --case-id S1 \
  --run-id YOUR_AGENT_RUN_ID \
  --output ../../docs/LeanEvaluation/results/records.jsonl

# 按 annotation-guide.md 完成极少量人工计数，再生成汇总报告。
python -m app.evaluation.scoring \
  --input ../../docs/LeanEvaluation/results/records.jsonl \
  --json-output ../../docs/LeanEvaluation/results/summary.json \
  --markdown-output ../../docs/LeanEvaluation/results/report.md
```

评分器会拒绝 `annotation_status=pending` 的记录，避免把尚未标注的零值误当成正式结果。
