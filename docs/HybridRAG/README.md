# CareerTrace Hybrid RAG 2.0 设计

> 状态：待实现设计基线  
> 记录日期：2026-09-18  
> 适用范围：Career Copilot 的 CareerFact 召回与 Evidence 展开  
> 当前实现：词法召回 CareerFact，再通过关系表展开 Evidence  
> 目标实现：Lexical / Vector / Hybrid 三种可切换策略

## 1. 为什么升级

当前 `search_claims` 使用可信状态过滤、关键词匹配、中文 2～4 字符片段匹配和当前简历版本加权，从 CareerFact 中选择 Top-K；随后 `expand_evidence` 沿 `CareerFactEvidence` 关系展开原始 Evidence。

当前方案可解释、成本低且可稳定降级，但存在以下不足：

- 同义表达没有明显词面重合时容易漏召回；
- 中英文混合表达、简称和改写的召回能力有限；
- 词项命中次数不能充分表示语义相关性；
- 尚未形成 lexical、vector、hybrid 的可比较实验基线。

本次升级不推翻 Fact→Evidence 两阶段结构，只增强第一阶段 CareerFact 候选召回。

## 2. 目标与非目标

### 2.1 目标

- 保留现有词法检索，作为稳定降级路径和 C5 基线；
- 引入 pgvector CareerFact 语义召回；
- 使用 RRF 融合词法和向量排名；
- 在融合后执行当前简历、Requirement 和业务范围重排；
- 确保向量相关性不能绕过审核、支持状态和 Evidence 约束；
- 记录每个候选的召回通道、排名、分数、加权原因和淘汰原因；
- 支持 embedding 增量生成、历史回填、失效和重新索引；
- 为 C5 提供 lexical、vector、hybrid 的公平对照实验。

### 2.2 非目标

- 不把 Conversation Transcript 直接作为可信职业事实向量库；
- 不用向量相似度替代 CareerFact 审核和 Evidence Guard；
- 第一版不对所有 Evidence 建立向量索引；
- 第一版不引入多智能体；
- 第一版不默认引入 cross-encoder reranker；
- 不声称混合检索必然优于词法检索，最终结论必须来自 C5 评测。

## 3. 设计原则

1. **可信性先于相关性**：Fact 状态是硬过滤，相似度只能影响可信候选之间的排序。
2. **检索 Fact，验证 Evidence**：CareerFact 用于语义召回，Evidence 仍是最终原始依据。
3. **保留基线**：词法检索不能被删除，必须支持独立运行和故障降级。
4. **分数可解释**：不能只返回一个不可解释的综合分数。
5. **模型可替换**：embedding provider、模型和维度通过配置与元数据管理。
6. **内容变更即失效**：Fact 文本或 embedding 模型变化后，旧向量不能继续冒充当前向量。
7. **复杂度由评测证明**：reranker、Evidence 向量召回和 ANN 索引均以评测结果为启用依据。

## 4. 总体流程

```text
User Query + Requirement + Keywords
                 │
                 ▼
        Retrieval Query Builder
                 │
        ┌────────┴────────┐
        ▼                 ▼
Lexical Retriever   Vector Retriever
        │                 │
        └────────┬────────┘
                 ▼
           RRF Fusion
                 │
                 ▼
 Business Filtering & Reranking
                 │
                 ▼
        Top-K trusted CareerFact
                 │
                 ▼
 CareerFactEvidence relational expansion
                 │
                 ▼
       ContextPackage → Generator
                 │
                 ▼
           Evidence Guard
```

这里的两阶段是：

1. 召回与任务相关的可信 CareerFact；
2. 沿显式关系展开这些 Fact 的原始 Evidence。

它不同于搜索系统中“粗召回→模型精排”的两阶段定义。若以后增加 reranker，会在 CareerFact 候选融合之后形成额外精排步骤。

## 5. 检索前硬过滤

进入 lexical/vector 候选集合前，CareerFact 必须满足：

```text
profile_id = current_profile
enabled = true
review_status in (confirmed, edited_confirmed)
support_status = valid
```

以下信号不能通过加分绕过：

- 未确认 Fact；
- rejected Fact；
- needs_review Fact；
- invalid Fact；
- disabled Fact；
- 已删除或不可用材料的无效 Evidence 关系。

向量相似度表达“相关”，不表达“真实”“已审核”或“证据充分”。

## 6. Retrieval Query Builder

检索查询由结构化字段组成，不只拼接用户原句：

```json
{
  "user_query": "这个项目怎么突出 Agent 能力？",
  "requirement_statement": "具备 LLM Agent 工作流设计经验",
  "requirement_keywords": ["Agent", "tool calling", "workflow", "RAG"],
  "task_type": "targeted_resume_advice",
  "target_material_version_id": "..."
}
```

用于 embedding 的规范化文本建议为：

```text
用户需求：{user_query}
岗位要求：{requirement_statement}
关键词：{requirement_keywords}
任务：{task_type}
```

需要保存 query content hash，便于 Trace、缓存和离线复现。不得把未经信任的材料文本当作系统指令拼入查询模板。

## 7. 词法召回

保留当前实现并封装为独立 `LexicalFactRetriever`：

- 英文单词和技术词匹配；
- 中文 2～4 字符 n-gram；
- Requirement keywords；
- Requirement statement；
- CareerFact `statement` 与 `attributes_json`；
- 当前简历版本范围信号。

输出必须保留原始排名信息：

```json
{
  "fact_id": "...",
  "channel": "lexical",
  "rank": 2,
  "raw_score": 7,
  "matched_terms": ["Agent", "工作流"]
}
```

第一版继续使用现有词法算法作为 baseline，后续是否改为 PostgreSQL FTS 或 BM25 由 C5 结果决定。

## 8. 向量召回

第一版只为 CareerFact 建 embedding。用于 embedding 的内容建议包含：

```text
事实类型：{fact_type}
事实陈述：{statement}
结构化属性：{normalized_attributes}
```

查询使用 pgvector 余弦距离，从通过硬过滤的 CareerFact 中取得 semantic Top-N。

输出示例：

```json
{
  "fact_id": "...",
  "channel": "vector",
  "rank": 1,
  "cosine_similarity": 0.84,
  "embedding_model": "configured-model",
  "embedding_content_hash": "..."
}
```

不得把不同模型或不同维度的 embedding 放在同一次距离计算中。

## 9. RRF 融合

词法命中次数与余弦相似度的量纲不同，第一版不直接线性相加，采用 Reciprocal Rank Fusion：

```text
rrf_score(fact)
  = Σ 1 / (rrf_k + rank_channel(fact))
```

建议初始配置：

```text
lexical_candidate_limit = 20
vector_candidate_limit = 20
final_fact_limit = 6
rrf_k = 60
```

这些值是初始配置，不是最终结论，必须通过 C5 数据调整。

仅在一个通道出现的 Fact 仍可进入融合候选；两个通道均高排名的 Fact 会自然获得更高融合分数。

## 10. 业务重排

RRF 后可以使用以下业务信号调整最终顺序：

- `preferred_material_version_id`：Fact 是否由当前目标简历版本支持；
- Requirement 关联：Fact 是否已被当前 Match 使用；
- Fact 来源类型：材料 Evidence 与用户确认澄清需要明确区分；
- 当前任务范围：指定项目、简历位置或 Analysis；
- C4 去重：Fact 是否已在其他 PlanItem 曝光。

建议将业务重排记录为独立字段，而不是覆盖原始分数：

```json
{
  "rrf_score": 0.0315,
  "scope_bonus": 0.008,
  "match_bonus": 0.004,
  "final_score": 0.0435,
  "ranking_reasons": ["supported_by_target_resume", "linked_to_current_match"]
}
```

业务重排只能改变相关事实的优先级，不能把 partial Evidence 提升为 direct，也不能提高 Match 的表达边界。

## 11. Evidence 展开保持确定性

最终 Top-K CareerFact 仍通过以下关系展开：

```text
CareerFact
→ CareerFactEvidence
→ Evidence
→ MaterialVersion
→ Material
```

`expand_evidence` 继续过滤：

- Evidence enabled；
- Material active；
- MaterialVersion ready；
- support_type 为 direct 或 partial；
- Evidence 数量和字符预算未超限。

第一版不对 Evidence 做第二次向量检索，避免把语义相似但不属于该 Fact 来源链的材料混入 ContextPackage。

## 12. 数据模型建议

可选择直接在 `career_facts` 增加当前向量投影，也可使用独立表保存多模型版本。为了后续切换模型、回填和对照实验，推荐独立表：

```text
career_fact_embeddings
  id
  profile_id
  career_fact_id
  fact_revision
  provider
  model
  dimension
  content_hash
  embedding vector(n)
  status                pending / ready / failed / stale
  error_code
  created_at
  updated_at
```

建议唯一约束：

```text
(career_fact_id, fact_revision, provider, model, content_hash)
```

独立表的优点：

- 保留不同模型的实验结果；
- 不污染 CareerFact 可信业务字段；
- 方便切换 active embedding 配置；
- 便于回填、失败重试和 stale 管理；
- 支持 C5 对不同 embedding 模型做对照。

具体 `vector(n)` 维度必须在确定 embedding 模型后锁定，不能先猜测。

## 13. Embedding 服务抽象

业务代码只能依赖统一接口：

```python
embed_query(text) -> EmbeddingResult
embed_documents(texts) -> list[EmbeddingResult]
```

`EmbeddingResult` 至少包含：

```text
vector
provider
model
dimension
input_hash
input_tokens
latency_ms
```

生成模型与 embedding 模型可以来自不同 provider。Kimi 继续负责对话与文案生成，不应因此在业务层写死为 embedding provider。

## 14. 向量生命周期

### 14.1 创建或更新

以下事件应创建新的 embedding 任务：

- CareerFact 首次确认；
- MemoryProposal 确认后创建澄清 Fact；
- CareerFact 编辑确认并增加 revision；
- active embedding 模型或规范化模板变化；
- 历史数据回填。

### 14.2 失效

以下变化应使旧 embedding 不再参与当前检索：

- Fact revision 改变；
- embedding content hash 不匹配；
- embedding provider/model 已切换；
- Fact 被 disabled/rejected；
- Fact support_status 不是 valid。

Fact 的审核或支持状态可以在查询时硬过滤，不要求删除历史向量；这样更利于审计和离线实验。

### 14.3 回填

需要提供可重复执行的回填命令，具备：

- 按 profile 分批；
- 跳过相同 content hash 的 ready 记录；
- 失败可重试；
- 批次大小和速率限制；
- 进度统计；
- dry-run；
- 不输出密钥或完整敏感文本到日志。

## 15. 检索策略配置

至少支持：

```text
COPILOT_RETRIEVAL_STRATEGY=lexical|vector|hybrid
COPILOT_EMBEDDING_PROVIDER=...
COPILOT_EMBEDDING_MODEL=...
COPILOT_EMBEDDING_DIMENSION=...
COPILOT_LEXICAL_CANDIDATE_LIMIT=20
COPILOT_VECTOR_CANDIDATE_LIMIT=20
COPILOT_FINAL_FACT_LIMIT=6
COPILOT_RRF_K=60
```

线上默认策略在 C5 评测前不直接定为 hybrid。实现完成后应允许同一测试集显式选择策略。

## 16. 降级与错误处理

| 情况 | 行为 |
| --- | --- |
| embedding provider 超时 | hybrid 降级为 lexical，并记录降级原因 |
| query embedding 失败 | 不执行 vector SQL；继续 lexical |
| 部分 Fact 尚未生成向量 | vector 通道跳过，lexical 仍可召回 |
| 向量维度不一致 | 阻止该向量进入查询并记录配置错误 |
| pgvector 不可用 | 服务健康状态 degraded；运行时回退 lexical |
| lexical 无结果但 vector 有结果 | 允许 vector 候选进入融合，仍需可信状态过滤 |
| 两个通道均无结果 | 返回证据不足，不允许生成无来源答案 |

降级信息需要进入 ToolCall 和 ContextPackage，不能在界面上假装本次使用了完整 hybrid。

## 17. Tool 与 ContextPackage 输出

`search_claims` 建议扩展输入：

```json
{
  "query": "...",
  "requirement_ids": [],
  "preferred_material_version_id": "...",
  "strategy": "hybrid",
  "limit": 6
}
```

输出中的每个 Fact 增加：

```json
{
  "retrieval": {
    "channels": ["lexical", "vector"],
    "lexical_rank": 2,
    "lexical_score": 7,
    "vector_rank": 1,
    "cosine_similarity": 0.84,
    "rrf_score": 0.0315,
    "final_score": 0.0435,
    "ranking_reasons": ["supported_by_target_resume"]
  }
}
```

ContextPackage 增加或明确记录：

- requested strategy；
- effective strategy；
- provider/model/version；
- query hash；
- 各通道候选数量；
- 最终选择数量；
- fallback reason；
- retrieval budget 和 stop reason。

## 18. 索引策略

数据量很小时，可以先使用 pgvector 精确余弦查询，避免过早增加 ANN 参数复杂度。

只有当数据量、延迟测试或并发要求证明有必要时，再选择：

- HNSW；
- IVFFlat；
- 对应的 lists、probes、ef_search 等参数。

索引方案必须与真实数据规模和 C5 P95 延迟结果对应，不能只为了技术名词提前引入。

## 19. C5 评测设计

同一批固定查询分别运行：

```text
strategy=lexical
strategy=vector
strategy=hybrid
```

核心检索指标：

- Recall@K：标注相关 Fact 是否进入 Top-K；
- MRR：第一个相关 Fact 的排名；
- nDCG@K：多个不同相关等级 Fact 的排序质量；
- Evidence Recall：相关 Evidence 是否通过 Fact 成功展开；
- Citation precision：最终引用是否真正支持主张；
- Zero-result rate：有相关事实却没有召回的比例。

端到端指标：

- Suggestion task success；
- Unsupported claim rate；
- Evidence Guard pass/revise/block 分布；
- 自动安全修正成功率；
- P50/P95 latency；
- embedding 调用次数与成本；
- 总 Token 和模型调用次数。

至少覆盖：

- 词面高度一致；
- 中文同义改写；
- 中英文混合；
- 技术简称；
- 专有名词；
- 数字敏感；
- 相似但事实强度不同；
- 当前简历与历史材料冲突；
- 无相关事实；
- embedding provider 故障降级。

## 20. 验收条件

实现层：

- 三种 strategy 可配置且返回一致 Schema；
- hybrid 同时执行两路召回并正确进行 RRF；
- Fact 状态硬过滤不可被任何分数绕过；
- Evidence 仍由显式关系展开；
- embedding 版本和 content hash 可审计；
- provider/pgvector 故障能安全降级；
- Trace 能区分 requested/effective strategy；
- 历史 Fact 可幂等回填。

评测层：

- 使用同一数据集对比 lexical/vector/hybrid；
- 报告 Recall@K、MRR、引用准确率、延迟和成本；
- hybrid 是否成为默认策略由测评结果决定；
- 若收益不足，应允许继续使用 lexical，而不是为了展示技术强行上线 hybrid。

## 21. 面试表述边界

推荐表述：

> 在经过审核且支持有效的 CareerFact 集合上并行执行词法召回和 pgvector 语义召回，通过 RRF 融合及目标简历范围重排得到事实候选，再沿显式 Fact–Evidence 关系展开原始来源。向量相关性不能绕过事实审核，检索失败会降级到词法通道，最终通过 Evidence Guard 校验生成主张。

不应表述为：

- 发明了新的向量检索算法；
- 使用向量相似度证明事实真实性；
- 已实现 BM25、reranker 或 Evidence 向量检索；
- hybrid 一定优于 lexical；
- pgvector 已经接入生产检索——在本设计真正实现前，它仍只是待实现能力。

本方案的工程亮点不是单独使用 pgvector，而是把混合相关性检索、可信事实状态、原始 Evidence 追溯、失败降级、ContextPackage 审计和 Evidence Guard 组合成一条可评测的检索生成链路。
