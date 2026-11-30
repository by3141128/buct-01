# 最小示例（非正式案例）

以下所有输入/输出仅用于演示接口与流程，**均为示例，不是正式案例结果**。`case.example.json` 是合成示例，实际 PDF 由评测平台提供，本目录不附带、不伪造论文。

## 输入
`case.example.json` 定义了示例 `case_id`、`questions` 与 `output_contract`。实际运行时把 `--case` 换成 `/input/case.json`，把 `--pdf` 换成案例实际提供的 PDF。

## 调用（按流程顺序）
```bash
# 1) 先列问题清单（首次 answer.md 可缺，仍会生成 questions_checklist.md）
python scripts/qa_check.py --case examples/case.example.json \
  --task /input/task.md --outdir /app/output

# 2) 解析 PDF，得到 blocks.jsonl 与 document.md
python scripts/pdf_blocks.py --pdf /input/example.pdf \
  --case examples/case.example.json --outdir /app/output

# 3) 逐题作答后，再审计覆盖与引用
python scripts/qa_check.py --case examples/case.example.json \
  --task /input/task.md --outdir /app/output

# 4) 契约自检
python scripts/validate_output.py --outdir /app/output \
  --case examples/case.example.json
```

## 示意输出（示例）
`blocks.jsonl` 的一行应类似：
```json
{"id":"p02-b003","page":2,"bbox":[48.0,120.0,300.0,240.0],"role":"body","text":"..."}
```

`answer.md` 逐题作答，关键结论写为“结论……[p02-b003]”。该 ID 必须能在当次 `blocks.jsonl` 中找到。读不出/未报告/无法判断处写 `missing` 或“无法判断”，不得用示例 ID 充当真实论文证据。

`qa_report.json` 会给出每题/每字段的 `status`（`ok|partial|missing|unable_to_judge`）、`evidence`、`invalid_references` 与 `malformed_block_ids`；`questions_checklist.md` 是供逐题作答的清单。若 `case.json` 没有结构化问题，脚本会提示人工核对（`heuristic_items=true` 或 `unable_to_judge`）。

若环境只有 `pdftotext`，则 `pdf_blocks.py` 输出 `status=partial`，`uncertainty` 明确说明只能页级定位。
