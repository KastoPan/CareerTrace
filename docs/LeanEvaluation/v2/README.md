# Career Copilot Benchmark v2

v2 使用 12 个案例反复测量四个核心指标，每个案例分别运行 Direct LLM Baseline 和
Career Copilot Full，共产生 24 条版本记录。运行阶段与标注阶段完全分离。

## 1. 预检并锁定 Analysis

在 `apps/api` 目录运行：

```bash
python -m app.evaluation.run_benchmark
```

该命令只读取最近一次已完成 Analysis 并显示：

- Analysis ID；
- 简历名称、版本、SHA-256 与摘要；
- JD 名称、版本、SHA-256 与摘要；
- corpus revision；
- 将要运行的 12 个 Case。

它不会调用 Kimi。确认显示的是本次固定样本后，复制 Analysis ID。

## 2. 正式运行

```bash
python -m app.evaluation.run_benchmark \
  --analysis-id YOUR_CONFIRMED_ANALYSIS_ID \
  --execute
```

正式执行不允许省略 `--analysis-id`，因此不会悄悄使用另一个“最近 Analysis”。脚本在每个
Case 前都会重新检查活动简历版本、corpus revision、简历和 JD 哈希；运行期间发生变化会立即停止。

执行过程中没有人工标注问题。结束后生成：

- `run-config.json`：不可变输入和 Analysis 快照；
- `records.raw.jsonl`：24 条原始记录与机器指标；
- `annotation-packet.md/json`：匿名 A/B 输出；
- `variant-map.json`：A/B 与真实版本的映射，标注完成前不要读取；
- `rubric.md`：本次随运行冻结的标注规范。

## 3. 统一离线标注

标注者只读取 `annotation-packet.md` 和 `rubric.md`，将 24 条判断写入
`annotations.jsonl`。每条必须包含计数、简短理由和判断明细。同时按统一口径将 24 条
有效任务完成判断写入 `task-completion.jsonl`。两类标注全部完成前不得读取
`variant-map.json`。

## 4. 生成报告

```bash
python -m app.evaluation.benchmark_scoring \
  --result-dir ../../docs/LeanEvaluation/v2/results/YOUR_RUN
```

评分器按指标组分别聚合，不会混用分母：

- T1～T3：事实主张可追溯率；
- G1～G3：无依据主张交付率；
- C1～C3：受控续改成功率；
- P1～P3：规划约束满足率与辅助重复率；
- 全部 12 Case：有效任务完成率；
- 全部 12 Case：平均 Total Tokens 与端到端延迟。

该评测仍是固定小样本工程评测，应同时报告原始计数，不宣称统计显著性。
