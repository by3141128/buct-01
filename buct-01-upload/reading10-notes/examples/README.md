# 最小调用示例（仅为标注示例，非正式案例结果）

> 本目录只说明接口与流程。下面的论文内容、数值和锚点均为**虚构示意**，不能用于正式案例，也不是预制答案；实际运行必须读取真实材料。

## 1. 示意输入

`/input/case.json`：

```json
{
  "case_id": "demo-001",
  "output_contract": {
    "required": ["notes.md", "source_map.md", "result.json"]
  }
}
```

假设 `/input/paper.pdf` 是一篇实验论文。先提取正文、保留页码，按原章节编号段落，并建立只含真实锚点的 `materials_index.json`：

```json
{
  "sources": [
    "Introduction, ¶2, p.1",
    "Methods, ¶1, p.2",
    "Results, ¶3, p.4 / Fig.2"
  ]
}
```

正式运行时索引须包含笔记用到的**每一个完整锚点字符串**；上面仅为截短示意。

`/app/work/notes.json`：

```json
{
  "case_id": "demo-001",
  "output_contract": {"required": ["notes.md", "source_map.md", "result.json"]},
  "question": {
    "text": "如何提高 X 催化剂在低温下的 Y 反应活性？",
    "source": "Introduction, ¶2, p.1"
  },
  "method": {
    "text": "以 Z 前驱体水热合成，300 °C 焙烧 4 h，固定床评价。",
    "source": "Methods, ¶1, p.2"
  },
  "results": [
    {"text": "X-300 样品 200 °C 转化率达 92%。", "source": "Results, ¶3, p.4 / Fig.2"},
    {"text": "活性与表面氧空位浓度线性相关（R²=0.97）。", "source": "Results, ¶5, p.5 / Fig.4"},
    {"text": "连续运行 100 h 无明显失活。", "source": "Results, ¶7, p.5 / Fig.6"}
  ],
  "limitations": [
    {"text": "仅考察单一粒径，工业成型条件未验证。", "source": "Discussion, ¶4, p.6"},
    {"text": "机理推测基于原位表征，缺少动力学同位素实验。", "source": "Discussion, ¶5, p.6"}
  ],
  "extensions": [
    {"text": "在真实工业气氛（含水/硫）下复测稳定性。", "source": "Conclusion, ¶1, p.7", "note": "依据作者局限提出的延伸，非作者已验证结论"}
  ],
  "uncertainty": [],
  "change_records": []
}
```

若某要素未报告或不可读，使用带原因的占位，不补造来源：

```json
{"text": "missing", "source": "missing", "note": "原文未报告催化剂成本分析"}
```

## 2. 成稿、校验、修复、定稿

```bash
# A. 先成稿；此时未合并校验，status 至多为 partial。
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json \
  --case /input/case.json \
  --outdir /app/output

# B. 校验数量、文本、missing note 和来源索引。
python3 /skills/weekly-skill/scripts/notes_audit.py \
  --notes /app/work/notes.json \
  --index /app/work/materials_index.json \
  --outdir /app/work/audit \
  --case-id demo-001

# C. 若退出码为 2，按 /app/work/audit/validation.json 修复 notes.json，
#    再从 A 重跑并重新执行 B；退出码为 3 时先修复路径或 JSON。
# D. 仅将最新校验合并进最终结果（FAIL 时仍会诚实标 partial/unable）。
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json \
  --case /input/case.json \
  --validation /app/work/audit/validation.json \
  --outdir /app/output
cp /app/work/notes.json /app/output/notes.json
cp /app/work/audit/validation.json /app/output/validation.json
```

## 3. 示意输出

- `notes.md`：固定五个板块、共八条；每条下列出 `source`，存在 `note` 时一并列出。
- `source_map.md`：表格逐条记录“结论 → 来源段落”，缺失项显示 `missing` 和原因。
- `validation.json`：`{"case_id":"demo-001","overall":"PASS","checks":[...]}`。
- `result.json`（省略逐条来源，仅展示结构）：

```json
{
  "case_id": "demo-001",
  "status": "success",
  "sources": [
    {"item": "question[0]", "source": "Introduction, ¶2, p.1"}
  ],
  "uncertainty": [],
  "change_records": [
    {
      "action": "render_notes",
      "script": "render_notes.py",
      "notes_sha256": "实际运行时为输入文件的 SHA-256",
      "validation_overall": "PASS",
      "generated": ["notes.md", "source_map.md", "result.json"]
    }
  ],
  "output_contract": {
    "required": ["notes.md", "source_map.md", "result.json"]
  },
  "validation": {"overall": "PASS", "checks": 24}
}
```

最终 `/app/output` 应包含 `notes.json`、`notes.md`、`source_map.md`、`validation.json`、`result.json`。只有实际八条齐全、来源有效且最新审计 `PASS` 时才使用 `success`；否则保留 `partial` 或 `unable` 及具体不确定性。
