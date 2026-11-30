---
name: literature-knowledge-graph
description: 从多篇科研论文构建可回查、可查询的文献知识图谱，聚焦跨篇证据绑定、实体对齐判据与图谱导出。抽取研究者/材料/方法/任务/指标/结论六类实体，按受控关系词表（使用/比较/优于/支持/矛盾/属于/验证/提出/报告/测量）建立有方向、有原文证据的关系；对跨篇"同一概念"给出 merge_rationale 或 conflict 标记，禁止强迫合并、禁止把不同论文的条件/样本/数值合成一个结论；按「读 corpus-manifest → 抽取实体/关系（每项带 source_id+paragraph_id+quote）→ graph.json → scripts/kg_validate.py → scripts/export_graph.py」闭环交付，导出 nodes/edges/query_subgraphs 与 graph_stats，产出含 case_id/status/sources/uncertainty/change_records 及 output_contract 的 result.json。当任务要求把论文转为带证据的实体关系图谱、跨篇对齐、图谱查询或证据回查时触发。
---

# 文献知识图谱构建 Skill（跨篇证据绑定 + 实体对齐判据 + 可查询图谱导出）

## 1. 用途

本 Skill 把一个明确问题做深：**把两篇及以上独立论文转成同一张带证据的知识图谱，能回答真实查询，且每个节点、每条边都能回查原文位置与片段**。聚焦三个子能力：

1. **跨篇证据绑定**：每个实质节点/边绑定独立论文的 `source_id`、组织方 JATS `paragraph_id` 与原文短引 `quote`，不做凭常识补全；同篇多种文件格式（JSON/Markdown/XML）不算跨篇证据。
2. **实体对齐判据**：同一概念跨篇合并必须给出 `merge_rationale`（逐篇证据）；不强迫别名合并；同名冲突与不同对象明确记录 `conflict`。
3. **可查询图谱导出**：固定 schema 导出 `graph.json`、`queries.json`（≥3 条查询，每条带结果子图与证据）；用 `scripts/kg_validate.py` 自检，再用 `scripts/export_graph.py` 导出 `nodes.jsonl / edges.jsonl / query_subgraphs.jsonl / graph_stats.json` 与最终 `result.json`。

## 2. 触发条件

当输入材料满足以下特征之一时使用本 Skill：

- 任务要求"文献知识图谱构建 / 实体关系抽取 / 知识结构化 / 图谱查询 / 证据回查 / 跨篇对齐 / 增量更新"；
- 输入为两篇及以上论文文本，且要求节点与边"回到原文具体位置与片段"；
- 需要回答"谁在什么条件下得到什么结论、依据在哪、不同论文是否同一概念、是否冲突"。

不适用：单篇纯翻译、纯摘要、无证据要求的事实问答、与科研实体关系无关的通用写作。

## 3. 输入

运行时原始输入（平台固定，不要假设路径可变）：

- `/input/case.json`：案例标识（`case_id`）与任务约束；
- `/input/task.md`：本任务题面；
- 材料按题面提供，典型包括：
  - `corpus-manifest.json`：各论文的 DOI、作者、来源哈希、许可证；
  - `material.json`：两篇正文段落汇总索引（含 `source_id` 与 JATS `paragraph_id`）；
  - `primary-material.json`：第一篇论文正文；
  - `secondary-material.json`：第二篇（新增）论文正文；
  - `secondary-publisher.xml`：第二篇出版方 XML，仅用于核对线性化后的行内公式/上下标。

**位置约定（硬约束）**：证据定位一律用组织方 JATS `paragraph_id`，**不是 PDF 页码**；本包无 PDF 页码，禁止自造"第 1 页"之类页码。行内公式/上下标在正文文本里被线性化，如需精确核对以 `secondary-publisher.xml` 为准；不提供图像像素、补充附件、底层临床/实验数据，不得推断其中数值。根 `DOI/title/authors` 属于第一篇，不得套用到第二篇；以 `corpus-manifest.json` 为准分配每篇的 `source_id`。

## 4. 输出

可编辑产物与最终结果放 `/app/output/`，工作过程放 `/app/work/`：

| 文件 | 说明 |
|-|-|
| `graph.json` | 同一图谱，含两篇的节点与关系，见第 6 节 schema |
| `queries.json` | ≥3 条真实查询及结果子图、证据，见第 6 节 schema |
| `validation.json` | `kg_validate.py` 的自检报告（逐条检查、状态、示例）；`kg_validate.py` 也会先写一版中间 `result.json` |
| `nodes.jsonl` / `edges.jsonl` | `export_graph.py` 原样导出的逐行节点/边（保留全部字段与证据三字段） |
| `query_subgraphs.jsonl` | `export_graph.py` 导出的每条查询结果子图（含命中节点/边完整对象与证据） |
| `graph_stats.json` | `export_graph.py` 的节点/边/实体类型/关系类型计数、证据覆盖、冲突与合并记录 |
| `query_results.jsonl` / `query_report.json` | `graph_query.py` 执行 `queries.json` 中每条查询的结果与可回查性核对 |
| `result.json` | 最终结构化结果（由 `export_graph.py` 汇总 `validation.json` 生成），含 `output_contract` 全部字段与 `case_id` |

`result.json` 必须包含 `case_id/status/sources/uncertainty/change_records`，并把它们组织进 `output_contract`（见第 6 节）。**不提交预制答案**：所有节点、边、查询与证据都必须来自当前实际输入的论文文本；`export_graph.py` 只做计数与原样导出，不跨篇合成数值、不无依据合并实体。

## 5. 实体类型与受控关系词表（固定）

### 5.1 实体类型（6 类，不可扩写）

| type | 含义 | 示例（仅示意，以原文为准） |
|-|-|-|
| 研究者 | 作者、课题组、机构或论文本身作为"提出/报告"主体 | 某作者、某课题组 |
| 材料 | 被研究或使用的具体材料、样品、数据集、化合物 | 某合金牌号、某数据集 |
| 方法 | 模型、算法、流程、仪器、分析手段 | 某模型、某测试方法 |
| 任务 | 研究要解决的任务/目标 | 分类、预测、合成 |
| 指标 | 被测量/报告的物理量或评价指标 | 准确率、强度、浓度 |
| 结论 | 原文明确陈述的发现、判断、假设 | 某方法更优、某假设成立 |

每个节点必须真实对应论文中出现的对象，而非模型凭常识补全的概念。

### 5.2 受控关系词表（10 个，不可扩写；方向为 head → tail）

| relation | 方向含义 | 备注 |
|-|-|-|
| 使用 | head 使用 tail | 方法/流程使用材料、方法、工具、数据集 |
| 比较 | head 与 tail 被比较 | 用于同一论文内的比较；跨篇比较须另加 `cross_source` 与依据 |
| 优于 | head 在原文报告条件下优于 tail | 条件/样本/数值必须来自同一论文，禁止跨篇合成 |
| 支持 | head（证据/结果/结论）支持 tail（结论/假设） | 只建原文明确的支持关系 |
| 矛盾 | head 与 tail 矛盾 | 必须带 `conflict` 标记 |
| 属于 | head 属于 tail（类别/范式） | 材料属于类别、方法属于范式等 |
| 验证 | head（实验/方法）验证 tail（方法/结论） | 只建原文明确的验证关系 |
| 提出 | head（研究者）提出 tail（方法/结论/任务） | 区分作者自述与他人转述 |
| 报告 | head（研究者/论文）报告 tail（指标/结论） | 数值型结论用此边更合适 |
| 测量 | head（方法/仪器）测量 tail（指标） | 指标来源可回查 |

证据强度 `evidence_strength` 固定为三类：`direct`（原文直接陈述）、`inferred`（由原文可推出但不逐字表述）、`uncertain`（不确定/需人工复核）。共现、综述转述、推测不得写成 `direct`。

## 6. Schema

### 6.1 graph.json

```json
{
  "meta": {
    "case_id": "字符串",
    "change_records": [],
    "uncertainty": { "notes": [] }
  },
  "nodes": [
    {
      "id": "n1",
      "label": "规范化名称",
      "type": "研究者|材料|方法|任务|指标|结论",
      "source_id": "corpus-manifest 中该论文的标识",
      "paragraph_id": "组织方 JATS 段落 ID",
      "quote": "原文短引",
      "aliases": [],
      "merged": false,
      "merged_from": [],
      "merge_rationale": "",
      "conflict": false,
      "conflict_note": ""
    }
  ],
  "edges": [
    {
      "id": "e1",
      "head": "n1",
      "tail": "n2",
      "relation": "使用",
      "source_id": "断言该关系的论文 source_id",
      "paragraph_id": "组织方 JATS 段落 ID",
      "quote": "原文短引",
      "evidence_strength": "direct|inferred|uncertain",
      "condition": "",
      "cross_source": false,
      "cross_rationale": "",
      "conflict": false,
      "conflict_note": ""
    }
  ]
}
```

字段约定：

- `id`：图谱内唯一、稳定的字符串编号，重跑时尽量复用；增量更新不得改已存在的 `id`。
- `label`：规范化后的名称；原表述放进 `quote`，别名放进 `aliases`。
- `merged`：跨篇"同一概念"合并标记；为 `true` 时必须有非空 `merge_rationale`，并在 `merged_from` 里逐篇给出 `source_id + paragraph_id + quote`。
- `conflict`：冲突标记；关系为 `矛盾` 的边必须置 `true`，并尽量写 `conflict_note`。
- 边若连接两个 `source_id` 不同的节点（跨篇边），必须 `cross_source = true` 且 `cross_rationale` 非空；`source_id` 仍填"明确作出该断言的那篇"。

### 6.2 queries.json

```json
{
  "meta": { "case_id": "字符串" },
  "queries": [
    {
      "id": "q1",
      "question": "真实查询问题",
      "status": "answered|partial|unanswered",
      "result_subgraph": { "nodes": ["n1"], "edges": ["e1"] },
      "evidence": [
        { "ref": "n1", "source_id": "…", "paragraph_id": "…", "quote": "…" },
        { "ref": "e1", "source_id": "…", "paragraph_id": "…", "quote": "…" }
      ],
      "undetermined": []
    }
  ]
}
```

至少 3 条查询；`result_subgraph.nodes/edges` 里的 id 必须能在 `graph.json` 中回查；每条 `evidence` 非空且 `ref` 存在。

### 6.3 result.json（最终版由 export_graph.py 生成）

```json
{
  "case_id": "…",
  "status": "success|partial|failed",
  "sources": [],
  "uncertainty": {},
  "change_records": [],
  "output_contract": {
    "case_id": "…",
    "status": "…",
    "sources": [],
    "uncertainty": {},
    "change_records": [],
    "main_result": {
      "graph_file": "graph.json",
      "nodes_file": "nodes.jsonl",
      "edges_file": "edges.jsonl",
      "query_subgraphs_file": "query_subgraphs.jsonl",
      "graph_stats_file": "graph_stats.json",
      "node_count": 0,
      "edge_count": 0,
      "query_count": 0,
      "query_summaries": []
    },
    "evidence": { "merged_nodes": [], "conflict_items": [], "evidence_coverage": {} }
  },
  "validation_summary": {},
  "graph_stats": {}
}
```

`output_contract` 的字段 = 平台要求的"输入标识（case_id）+ 运行状态（status）+ 证据/来源（sources + evidence）+ 不确定性（uncertainty）+ 变更记录（change_records）+ 主结果（main_result）"。同一批信息在顶层也保留一份，便于直接读取。`validation_summary` 取自 `validation.json`（`kg_validate.py` 的输出），`graph_stats` 为 `graph_stats.json` 的精简摘要。

### 6.4 export_graph.py 的导出文件

- `nodes.jsonl` / `edges.jsonl`：每行一个 JSON 对象，**原样**复制 `graph.json` 中的节点/边（保留 `id/label/type/source_id/paragraph_id/quote/aliases/merged/merge_rationale/conflict` 等全部字段）；不删改、不合并、不合成新值。
- `query_subgraphs.jsonl`：每行一条查询结果子图，形如
  `{"query_id", "question", "status", "hit_nodes": [完整节点…], "hit_edges": [完整边…], "evidence": […], "undetermined": [], "unresolved_node_ids": [], "unresolved_edge_ids": []}`；
  命中节点/边为 `queries.json.result_subgraph` 里 id 解析出的完整对象，未解析到的 id 记入 `unresolved_*_ids` 供回查。
- `graph_stats.json`：`counts`（节点/边/查询、按来源、按实体类型、按关系类型、按证据强度）、`evidence_coverage`（节点/边证据三字段与 quote 覆盖率、每来源段落 id 集合）、`conflicts_and_merges`（合并节点、冲突节点、冲突边、跨篇边计数与明细）、`queries`（状态计数）。

约束：`export_graph.py` 只做「计数 + 原样导出」，**不跨篇合成数值、不无依据合并实体**；合并与冲突均以 `graph.json` 中作者已写明的字段为准，脚本不自行裁定。

## 7. 工作流程

1. **识别输入边界**：读 `/input/case.json` 与 `task.md`，确定 `case_id` 与材料文件；解析 `corpus-manifest.json` 建立 `source_id → DOI/title/authors/license/hash` 映射，绝不把根 DOI 套到第二篇。
2. **建立段落索引**：读 `material.json`，建立 `(source_id, paragraph_id) → 段落文本`；正文公式/上下标已线性化，需要时以 `secondary-publisher.xml` 核对。
3. **抽取实体（抽得准）**：只保留论文中真实出现的对象，逐条写入节点，附 `paragraph_id` 与 `quote`；区分作者自述与他人转述（"提出/报告"边只建在作者主体上）。
4. **抽取关系（连得对）**：只建受控词表内的关系，方向与原文一致；条件、样本、数值只在同篇内成立；`优于/比较/矛盾` 需原文明说或可严格推出，共现/综述转述/推测不建 `direct` 边。
5. **跨篇对齐（对得齐）**：候选同一概念按第 8 节判据处理——满足才合并并写 `merge_rationale`，否则保留两个节点；同名冲突标记 `conflict`；禁止把不同论文的条件/样本/数值合成一个结论。
6. **查询（查得到、回得去）**：编写 ≥3 条真实查询，填 `result_subgraph` 与 `evidence`；无确定答案时写 `status=unanswered/partial` 并把不确定项放进 `undetermined`。
7. **自检（回得去）**：运行 `python scripts/kg_validate.py --graph /app/work/graph.json --queries /app/work/queries.json --manifest /app/work/corpus-manifest.json --material /app/work/material.json --case-id <id> --out /app/output`，生成 `validation.json`（含逐条检查）与中间版 `result.json`；按失败项回到原文修正 quote/paragraph_id/relation。
8. **导出（可导出）**：运行 `python scripts/export_graph.py --graph /app/work/graph.json --queries /app/work/queries.json --manifest /app/work/corpus-manifest.json --validation /app/output/validation.json --case-id <id> --out /app/output`，生成 `nodes.jsonl / edges.jsonl / query_subgraphs.jsonl / graph_stats.json` 与最终 `result.json`（含 `output_contract`）。
8. **执行查询（查得回得去）**：运行 `python scripts/graph_query.py --graph /app/work/graph.json --queries /app/work/queries.json --case /input/case.json --outdir /app/output`，生成 `query_results.jsonl` 与 `query_report.json`；`result_subgraph` 中无法回查的 id、`evidence` 中无法回查的 `ref`、无 evidence 的查询都会被记为问题并保持 `partial`。
9. **交付**：把 `graph.json / queries.json / nodes.jsonl / edges.jsonl / query_subgraphs.jsonl / query_results.jsonl / query_report.json / graph_stats.json / validation.json / result.json` 放到 `/app/output/`；若状态为 `partial/failed`，在 `uncertainty` 与 `status` 中写明原因与可人工接管位置。

## 8. 实体对齐判据（关键）

跨篇"同一概念"合并必须**全部满足**，否则不合并：

1. **类型一致**：两个候选节点的 `type` 相同；
2. **名称等义**：全称/缩写/大小写/连字符/下标的归一形式一致，或原文有明确等义定义（如"XXX，简称 YYY"）；
3. **身份一致**：材料牌号、模型名称、数据集名称、化学式、仪器型号等身份信息在各自论文中一致；
4. **无身份冲突**：同一缩写在两篇中未指向不同对象。

合并时：主节点 `merged=true`，`merged_from` 逐篇列出 `source_id/paragraph_id/quote`，`merge_rationale` 说明依据（引用两篇证据）。**禁止强迫合并**：仅通用方法名/材料术语相同，但物理样品、模型实例、数据集、实验条件不同，不得合并。同篇多种文件格式不算跨篇证据。不同论文的条件、样本、数值不合成一个结论；需要跨篇对比时单独建 `cross_source` 边并注明是"跨篇对比"而非原文单一结论。

## 9. 异常处理

| 异常 | 处置 |
|-|-|
| 材料缺失（无 manifest / 无正文 / 无 material.json） | 不臆造；能用哪些就构建哪些，`result.json.status=partial`，在 `uncertainty.notes` 写明缺什么 |
| PDF 无法解析 / 正文线性化混乱 | 优先用 `material.json` 与 `secondary-publisher.xml` 定位；无法核对处标 `uncertain`，不猜数值 |
| 实体同名 / 缩写歧义 | 不合并，保留两个节点并分别记录证据；若原文明确等义才合并 |
| 关系证据冲突 | 分别建边并保留 `conflict` 标记，`conflict_note` 写明两篇各自的原文依据；不自行裁定谁对 |
| 跨篇只能共现、无法确认同一样品/条件 | 不建 `使用/优于` 等强关系，标记 `uncertain` 或 `undetermined` |
| 查询无结果 | 保留该查询，`status=unanswered`，`undetermined` 列出缺的证据；不伪造答案 |
| 词表外关系类型 | 不建边；把诉求写进 `change_records`，用词表内最贴近且证据成立的关系，或留空并说明 |
| `kg_validate.py` 报错 | 按 `validation.json` 的失败项定位到具体 id，回到原文修正 quote/paragraph_id/relation 后重跑 |
| `export_graph.py` 报错 | 检查 `--graph` 是否为对象、`--queries/--manifest/--validation` 是否可解析；`export_graph.py` 缺 queries/validation 只降级为 warn 并继续导出，不伪造数据 |

## 10. 最小调用示例

见 `examples/README.md`（其中 `graph.json/queries.json` 内容为**示例，非正式案例结果**）。核心命令（先自检、再导出，最终 `result.json` 由 export 步骤生成）：

```bash
python scripts/kg_validate.py \
  --graph /app/work/graph.json \
  --queries /app/work/queries.json \
  --manifest /app/work/corpus-manifest.json \
  --material /app/work/material.json \
  --case-id <case_id> \
  --out /app/output

python scripts/export_graph.py \
  --graph /app/work/graph.json \
  --queries /app/work/queries.json \
  --manifest /app/work/corpus-manifest.json \
  --validation /app/output/validation.json \
  --case-id <case_id> \
  --out /app/output
```

两个脚本均为纯 Python3 标准库（`argparse/json/pathlib/datetime/collections`），无第三方依赖。

## 11. 平台硬约束（必须遵守）

- Skill 装入 `/skills/weekly-skill`；运行时输入 `/input/case.json` + `task.md`；工作目录 `/app/work`；结果与可编辑产物放 `/app/output`（须含 `result.json`，含 `output_contract` 全部字段与 `case_id`）。
- 资源：≤50 个 UTF-8 文本文件、单个 ≤500KB、总量 ≤2MB、**禁止符号链接**。
- 不提交预制答案、不提供隐藏测试或白板；模型/案例版本/预算/追踪由平台记录，不得编造基准分数。
- 位置用 JATS `paragraph_id`，禁止自造 PDF 页码；不推断缺失的临床/实验数值。
