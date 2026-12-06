# Single-Agent 与 Multi-Agent 对比评测

> 状态：Implemented  
> 版本：1.0  
> 更新时间：2026-12-05

## 1. 评测目标

本项目把完整 Multi-Agent 流程视为一个整体，只回答一个问题：

> 与使用相同模型、相同输入和相同输出 Schema 的 Single-Agent Baseline 相比，完整
> Multi-Agent 系统是否能生成更可靠、更完整的简历–JD 对齐报告，以及代价是多少？

不单独测量每个 Agent 的贡献，也不统计 Reviewer 的净修复率。

## 2. 对比方案

### Single-Agent Baseline

一个 Agent 同时读取简历和 JD，一次生成 `AlignmentReport`。Baseline 受到与完整系统相同
的事实边界、来源引用和结构化输出约束，避免通过降低 Baseline 要求制造不公平优势。

### Multi-Agent

运行当前完整产品流程：

```text
Resume Analyst + JD Analyst
              ↓
      Alignment Advisor
              ↓
          Reviewer
              ↓
        有界修订或降级
```

## 3. 测试集

正式数据位于 `data/evaluation/benchmark.jsonl`，共 10 条合成脱敏样本、30 条 gold JD
要求，覆盖以下五种判断：

- `explicitly_covered`：简历明确覆盖；
- `partially_expressed`：存在相关内容但表达或范围不足；
- `needs_verification`：可能相关，但简历不能确认；
- `not_observed`：当前简历未体现；
- `conflicting`：简历信息与明确门槛冲突。

每条 JD 都使用编号、原子化要求，保持 `req-001`、`req-002`、`req-003` 与 gold 标注稳定
对应。该数据集直接用于最终测试，不设置 development/validation 划分。

## 4. 自动指标

| 指标 | 含义 |
|---|---|
| 有效报告完成率 | 成功生成可解析 `AlignmentReport` 的样本比例 |
| JD 要求覆盖率 | gold requirements 中出现在报告里的比例 |
| 高优先级要求覆盖率 | high-priority gold requirements 的覆盖比例 |
| 对齐状态准确率 | 预测状态与 gold 状态完全一致的比例 |
| 对齐状态 Macro F1 | 五种状态的宏平均 F1，避免多数类别掩盖弱项 |
| 引用有效率 | 引用的所有 source block ID 均存在的比例 |
| 原文匹配率 | evidence text 确实来自被引用 block 的比例 |
| 建议类型合规率 | 状态与建议类型满足业务规则的比例 |
| 平均 Token | 每份成功报告的输入与输出 Token |
| 平均耗时 | 每份成功报告的端到端延迟 |

引用有效率和原文匹配率是“无依据断言”的自动代理指标，不能完全取代人工语义核验。
最终展示典型案例时，应人工检查报告是否把弱证据夸大成强事实。

## 5. 公平性控制

- 两组使用相同 ChatAnywhere Provider 和相同模型；
- 两组读取完全相同的简历与 JD；
- 两组输出相同的 `AlignmentReport` Schema；
- 不因某一组失败而删除样本；
- API 网络错误与报告质量分开解释；
- 不在看到最终结果后修改 gold 标注。

## 6. 运行方法

在用户自己的 Python 环境中进入 `apps/api`：

```bash
# 先运行一个样本，确认真实 API 调用正常
python -m app.evaluation.compare \
  --dataset ../../data/evaluation/benchmark.jsonl \
  --output-dir ../../data/evaluation-runs/smoke \
  --limit 1

# 再运行完整测试集
python -m app.evaluation.compare \
  --dataset ../../data/evaluation/benchmark.jsonl \
  --output-dir ../../data/evaluation-runs/benchmark
```

第一条命令会调用一次 Single-Agent 和一次 Multi-Agent；完整命令会分别运行 10 条样本。
真实运行会产生 API Token 费用。

## 7. 输出文件

- `comparison.md`：总体指标和差值，适合项目报告引用；
- `comparison.csv`：总体指标表，可用 Excel 打开；
- `case-results.csv`：逐样本状态正确数、Token、耗时和错误；
- `comparison.json`：完整报告和原始遥测，用于复核典型案例。

## 8. 结论表达

只有实际结果支持时，才可以声称 Multi-Agent 带来提升。推荐使用如下表述：

> 在相同模型、输入和输出契约下，Multi-Agent 的状态准确率从 X 提升到 Y，证据匹配率
> 从 A 提升到 B；代价是平均 Token 增加 C、平均延迟增加 D。

如果质量没有提升，也应如实报告结果，不能仅凭架构复杂度宣称效果更好。
