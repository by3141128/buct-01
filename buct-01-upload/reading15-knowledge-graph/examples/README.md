# 最小调用示例

> **注意：本页全部内容为「示例，非正式案例结果」。** 其中的节点、关系、查询与引用均为演示接口用途的占位示意，不来自任何正式科研案例，也不得当作正式结果提交。

本示例演示一个最小但完整的调用链路：两篇论文（`paper-a`、`paper-b`）→ 一张图谱 `graph.json` → 三条查询 `queries.json` → 运行 `kg_validate.py` 自检 → 运行 `export_graph.py` 导出，得到 `validation.json`、`nodes.jsonl`、`edges.jsonl`、`query_subgraphs.jsonl`、`graph_stats.json` 与最终 `result.json`。

## 1. 目录结构

```
skill/
├── SKILL.md
├── scripts/
│   ├── kg_validate.py
│   └── export_graph.py
└── examples/
    └── README.md   # 本文件

# 运行时示例（演示目录，非正式产物）
work/
├── corpus-manifest.json
├── material.json
├── graph.json
├── queries.json
└── output/
    ├── validation.json
    ├── nodes.jsonl
    ├── edges.jsonl
    ├── query_subgraphs.jsonl
    ├── graph_stats.json
    └── result.json
```

## 2. corpus-manifest.json（示例）

```json
{
  "sources": [
    {
      "source_id": "paper-a",
      "doi": "10.1000/example-a",
      "title": "示例论文 A",
      "authors": ["作者甲"],
      "license": "CC BY 4.0",
      "source_hash": "sha256:aaaa"
    },
    {
      "source_id": "paper-b",
      "doi": "10.1000/example-b",
      "title": "示例论文 B",
      "authors": ["作者乙"],
      "license": "CC BY 4.0",
      "source_hash": "sha256:bbbb"
    }
  ]
}
```

## 3. material.json（示例）

```json
{
  "paper-a": { "pa-1": "论文 A 第 1 段", "pa-2": "论文 A 第 2 段" },
  "paper-b": { "pb-1": "论文 B 第 1 段", "pb-2": "论文 B 第 2 段" }
}
```

## 4. graph.json（示例）

```json
{
  "meta": {
    "case_id": "example-case-001",
    "change_records": [],
    "uncertainty": { "notes": ["示例图谱，非正式结果"] }
  },
  "nodes": [
    {
      "id": "n1",
      "label": "作者甲",
      "type": "研究者",
      "source_id": "paper-a",
      "paragraph_id": "pa-1",
      "quote": "作者甲提出模型 X",
      "aliases": ["甲"],
      "merged": false,
      "merged_from": [],
      "merge_rationale": "",
      "conflict": false,
      "conflict_note": ""
    },
    {
      "id": "n2",
      "label": "模型 X",
      "type": "方法",
      "source_id": "paper-a",
      "paragraph_id": "pa-2",
      "quote": "本文使用模型 X",
      "aliases": ["Model X"],
      "merged": true,
      "merged_from": [
        { "node_id": "n3", "source_id": "paper-b", "paragraph_id": "pb-1", "quote": "模型 X 被再次使用" }
      ],
      "merge_rationale": "两篇均指同一公开模型 X，名称归一一致且身份信息一致（示例）",
      "conflict": false,
      "conflict_note": ""
    },
    {
      "id": "n3",
      "label": "模型 X",
      "type": "方法",
      "source_id": "paper-b",
      "paragraph_id": "pb-1",
      "quote": "模型 X 被再次使用",
      "aliases": [],
      "merged": false,
      "merged_from": [],
      "merge_rationale": "",
      "conflict": false,
      "conflict_note": ""
    },
    {
      "id": "n4",
      "label": "模型 X 有效",
      "type": "结论",
      "source_id": "paper-b",
      "paragraph_id": "pb-2",
      "quote": "结果表明模型 X 有效",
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
      "relation": "提出",
      "source_id": "paper-a",
      "paragraph_id": "pa-1",
      "quote": "作者甲提出模型 X",
      "evidence_strength": "direct",
      "condition": "",
      "cross_source": false,
      "cross_rationale": "",
      "conflict": false,
      "conflict_note": ""
    },
    {
      "id": "e2",
      "head": "n3",
      "tail": "n4",
      "relation": "支持",
      "source_id": "paper-b",
      "paragraph_id": "pb-2",
      "quote": "结果表明模型 X 有效",
      "evidence_strength": "direct",
      "condition": "",
      "cross_source": false,
      "cross_rationale": "",
      "conflict": false,
      "conflict_note": ""
    }
  ]
}
```

## 5. queries.json（示例）

```json
{
  "meta": { "case_id": "example-case-001" },
  "queries": [
    {
      "id": "q1",
      "question": "模型 X 由谁提出？",
      "status": "answered",
      "result_subgraph": { "nodes": ["n1", "n2"], "edges": ["e1"] },
      "evidence": [
        { "ref": "n1", "source_id": "paper-a", "paragraph_id": "pa-1", "quote": "作者甲提出模型 X" },
        { "ref": "e1", "source_id": "paper-a", "paragraph_id": "pa-1", "quote": "作者甲提出模型 X" }
      ],
      "undetermined": []
    },
    {
      "id": "q2",
      "question": "第二篇论文得到什么结论？",
      "status": "answered",
      "result_subgraph": { "nodes": ["n4"], "edges": [] },
      "evidence": [
        { "ref": "n4", "source_id": "paper-b", "paragraph_id": "pb-2", "quote": "结果表明模型 X 有效" }
      ],
      "undetermined": []
    },
    {
      "id": "q3",
      "question": "两篇论文中的「模型 X」是否为同一概念？",
      "status": "answered",
      "result_subgraph": { "nodes": ["n2", "n3"], "edges": [] },
      "evidence": [
        { "ref": "n2", "source_id": "paper-a", "paragraph_id": "pa-2", "quote": "本文使用模型 X" },
        { "ref": "n3", "source_id": "paper-b", "paragraph_id": "pb-1", "quote": "模型 X 被再次使用" }
      ],
      "undetermined": []
    }
  ]
}
```

## 6. 运行命令

```bash
cd work
python ../skill/scripts/kg_validate.py \
  --graph graph.json \
  --queries queries.json \
  --manifest corpus-manifest.json \
  --material material.json \
  --case-id example-case-001 \
  --out output

python ../skill/scripts/export_graph.py \
  --graph graph.json \
  --queries queries.json \
  --manifest corpus-manifest.json \
  --validation output/validation.json \
  --case-id example-case-001 \
  --out output
```

## 7. 预期输出（示例，非正式案例结果）

- `output/validation.json`：逐条检查，预期 `summary.status = success`（示例数据满足全部硬性规则）。
- `output/nodes.jsonl` / `output/edges.jsonl`：示例图谱节点/边的逐行原样导出。
- `output/query_subgraphs.jsonl`：3 条示例查询的结果子图（每条含命中节点/边与证据）。
- `output/graph_stats.json`：示例计数（节点/边/实体类型/关系类型/证据覆盖/合并与冲突记录）。
- `output/result.json`：最终结果，包含 `case_id / status / sources / uncertainty / change_records / output_contract / validation_summary / graph_stats`，其中 `output_contract.main_result` 记录节点数、边数与 3 条查询摘要。

> 以上 `nodes.jsonl`、`edges.jsonl`、`query_subgraphs.jsonl`、`graph_stats.json`、`result.json` 均由示例数据生成，**均为示例，非正式案例结果**。

## 8. 失败项示例（教学用）

若把 `e1` 的 `relation` 改成 `"超过"`（不在受控词表），`validation.json` 中 `relation_vocab` 检查会变为 `fail`，`result.json.status` 变为 `partial`，并在 `examples` 中定位到 `e1:relation=超过`。据此回到原文改用受控词表内的关系（如 `优于` 且原文确有比较证据）或保留为 `undetermined`。
