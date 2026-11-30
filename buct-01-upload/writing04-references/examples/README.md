# 最小调用示例

> **说明：本文所有输入数据与示意输出均为“示例，非正式案例结果”。**
> 文献条目为合成数据，DOI 为占位符，不代表任何真实文献；仅用于演示接口与流程，
> 不得作为正式案例结果或引用依据。

本示例演示完整闭环：`refs_check.py`（去重/一致性）→ `refs_renumber.py`（重编号）。

## 1. 输入示例

### 1.1 `examples/refs.json`（示意内容）

```json
[
  {
    "id": "demo-1",
    "authors": "Zhang, San; Li, Si",
    "year": "2023",
    "title": "A Demo Study on Reference Deduplication",
    "source": "Journal of Demonstration",
    "volume": "12",
    "issue": "3",
    "pages": "100-120",
    "doi": "10.9999/demo.0001",
    "type": "journal article"
  },
  {
    "id": "demo-2",
    "authors": "Zhang S.",
    "year": "2023",
    "title": "A Demo Study on Reference Deduplication!",
    "source": "J. Demonstration",
    "volume": "12",
    "issue": "3",
    "pages": "100-120",
    "doi": "https://doi.org/10.9999/demo.0001",
    "type": "J"
  },
  {
    "id": "demo-3",
    "authors": "Wang, Wu",
    "year": "2024",
    "title": "Second Synthetic Paper",
    "source": "Proc. of Demo Conference",
    "pages": "1-9",
    "type": "conference paper"
  }
]
```

### 1.2 `examples/manuscript.md`（示意内容）

```markdown
# 演示正文（示例，非正式案例结果）

第一处论断需要来源支撑，引用[1]。

第二处论断同时引用两条[2,3]。

## 参考文献

[1] Zhang, San; Li, Si. A Demo Study on Reference Deduplication[J]. Journal of Demonstration, 2023, 12(3): 100-120.
[2] Zhang S. A Demo Study on Reference Deduplication![J]. J. Demonstration, 2023, 12(3): 100-120.
[3] Wang, Wu. Second Synthetic Paper[C]. Proc. of Demo Conference, 2024: 1-9.
```

## 2. 调用方式

```bash
# 本地（在 skill 目录下）
python scripts/refs_check.py \
  --refs examples/refs.json \
  --manuscript examples/manuscript.md \
  --workdir _tmp_check \
  --outdir _tmp_check

python scripts/refs_renumber.py \
  --merged _tmp_check/references.merged.json \
  --manuscript examples/manuscript.md \
  --workdir _tmp_check \
  --outdir _tmp_final

# 平台运行时
python /skills/weekly-skill/scripts/refs_check.py \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/work

python /skills/weekly-skill/scripts/refs_renumber.py \
  --merged /app/work/references.merged.json \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/output
```

## 3. 步骤 1 示意输出（示例，非正式案例结果）

`refs_check.py` 生成三个 JSON 文件。

### 3.1 `references.merged.json`（节选示意）

```json
{
  "schema": "merged-reference-list",
  "original_total": 3,
  "total": 2,
  "references": [
    {
      "new_number": 1,
      "id": "demo-1",
      "merged_ids": ["demo-1", "demo-2"],
      "original_numbers": [1, 2],
      "dedup_basis": "doi",
      "dedup_confidence": "high",
      "missing_fields": [],
      "formatted_gbt7714": "Zhang, San, Li, Si. A Demo Study on Reference Deduplication[J]. Journal of Demonstration, 2023, 12(3): 100-120.",
      "format_notes": []
    },
    {
      "new_number": 2,
      "id": "demo-3",
      "merged_ids": ["demo-3"],
      "original_numbers": [3],
      "dedup_basis": null,
      "dedup_confidence": "high",
      "missing_fields": ["volume", "issue", "doi"],
      "formatted_gbt7714": "Wang, Wu. Second Synthetic Paper[C]. Proc. of Demo Conference, 2024: 1-9.",
      "format_notes": ["卷缺失", "期缺失"]
    }
  ]
}
```

### 3.2 `consistency_report.json`（节选示意）

```json
{
  "schema": "citation-consistency-report",
  "citations": [
    {"raw": "[1]", "numbers": [1], "line": 3, "context": "第一处论断需要来源支撑，引用[1]。"},
    {"raw": "[2,3]", "numbers": [2, 3], "line": 5, "context": "第二处论断同时引用两条[2,3]。"}
  ],
  "numbering": {
    "cited_numbers": [1, 2, 3],
    "continuous": true,
    "one_to_one": true,
    "gaps": [],
    "out_of_range": [],
    "uncited_entries": []
  },
  "renumbering_suggestion": {"1": 1, "2": 1, "3": 2}
}
```

## 4. 步骤 2 示意输出（示例，非正式案例结果）

`refs_renumber.py` 生成四个文件。

### 4.1 `manuscript.final.md`（完整示意）

```markdown
# 演示正文（示例，非正式案例结果）

第一处论断需要来源支撑，引用[1]。

第二处论断同时引用两条[1,2]。

## 参考文献

[1] Zhang, San; Li, Si. A Demo Study on Reference Deduplication[J]. Journal of Demonstration, 2023, 12(3): 100-120.
[2] Wang, Wu. Second Synthetic Paper[C]. Proc. of Demo Conference, 2024: 1-9.
```

### 4.2 `references.final.json`（节选示意）

```json
{
  "schema": "final-reference-list",
  "original_total": 3,
  "merged_total": 2,
  "total": 2,
  "references": [
    {
      "final_number": 1,
      "id": "demo-1",
      "merged_ids": ["demo-1", "demo-2"],
      "original_numbers": [1, 2],
      "dedup_basis": "doi",
      "dedup_confidence": "high"
    },
    {
      "final_number": 2,
      "id": "demo-3",
      "merged_ids": ["demo-3"],
      "original_numbers": [3],
      "dedup_basis": null,
      "dedup_confidence": "high"
    }
  ]
}
```

### 4.3 `renumber_report.json`（节选示意）

```json
{
  "schema": "renumber-report",
  "mapping": {"1": 1, "2": 1, "3": 2},
  "body_citation_changes": [
    {
      "before": "[2,3]",
      "after": "[1,2]",
      "old_numbers": [2, 3],
      "new_numbers": [1, 2],
      "line": 5
    }
  ],
  "unmapped_citations": [],
  "reference_section": {
    "detected": true,
    "detection_method": "heading",
    "original_entry_count": 3,
    "final_entry_count": 2,
    "removed_duplicate_entries": [
      {
        "old_number": 2,
        "new_number": 1,
        "kept_old_number": 1,
        "removed_text": "Zhang S. A Demo Study on Reference Deduplication![J]. J. Demonstration, 2023, 12(3): 100-120."
      }
    ],
    "added_from_merged": [],
    "unmapped_entries_kept": []
  },
  "body_text_unchanged_except_markers": true
}
```

### 4.4 `result.json`（节选示意）

```json
{
  "case_id": "demo-case-001",
  "status": "ok",
  "sources": [
    {"type": "references_merged", "path": "_tmp_check/references.merged.json"},
    {"type": "manuscript", "path": "examples/manuscript.md", "characters": 360}
  ],
  "uncertainty": [],
  "change_records": [
    {"action": "merge", "basis": "doi", "confidence": "high", "source_ids": ["demo-1", "demo-2"]},
    {"action": "renumber_citations", "mapping": {"1": 1, "2": 1, "3": 2}},
    {"action": "remove_duplicate_list_entry", "old_number": 2, "new_number": 1, "kept_old_number": 1}
  ],
  "output_contract": {},
  "outputs": {
    "manuscript_final": "manuscript.final.md",
    "references_final": "references.final.json",
    "renumber_report": "renumber_report.json",
    "result": "result.json"
  }
}
```

## 5. 关键字段速查

| 字段 | 含义 |
|-|-|
| `dedup_basis` | 归并依据：`doi` / `dedup_key` / `title`，或 `null`（未归并） |
| `dedup_confidence` | 置信度：`high` / `medium` / `uncertain` |
| `missing_fields` | 缺失字段（卷/期/页/DOI/文献类型），不臆造 |
| `renumbering_suggestion` | refs_check 给出的原始编号 → 合并后新编号 |
| `mapping` | refs_renumber 实际应用的原始编号 → 新编号 |
| `body_citation_changes` | 正文引用标记改动（before/after/行号） |
| `body_text_unchanged_except_markers` | 自检：除 `[n]` 标记外正文文字是否逐字未改 |
| `uncertainty` | 需人工确认项（歧义、冲突、无法核验等） |
| `change_records` | 每步改动记录（归并、字段补齐、冲突、重编号、列表合并） |
| `status` | `ok` / `partial` / `error` |
