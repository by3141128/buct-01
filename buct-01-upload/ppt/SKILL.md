---
name: paper-to-academic-ppt
description: 把一篇科研论文（PDF/文本）转成可编辑的学术汇报 PPT（.pptx）：每页一个主张、页级证据映射回论文的图/表/章节、讲稿备注不重复页面文字、并产出真实渲染预览（PDF/PNG）。当用户要求"把论文做成汇报 PPT / 组会 slides / 答辩 deck"时使用。
---

# 论文转学术 PPT（Paper → Academic Slides）

## 用途与触发条件
- 输入是一篇论文（PDF 或已抽取的文本/章节）。
- 用户要求生成"学术汇报 / 组会 / 答辩 / 会议 talk"用的幻灯片，且要求可编辑、证据可追溯。
- 不负责：论文精读结论生成、科研绘图美化、语言润色（只负责"论文内容 → 可讲、可核验、可编辑的 PPT"）。

## 输入
- `/input/case.json`：案例元信息（case_id、题目、模板、页数上限、受众/时长等约束）。
- 论文原文（PDF 或文本）。**以实际文件为准，不按领域标签臆造内容。**

## 输出（写入 `/app/output/`）
- `deck.pptx`：可编辑演示文件（标题页 + 内容页，每页含主张、要点、证据行、备注）。
- `evidence_map.json`：页级证据映射（slide → 论文图/表/章节/页码）。
- `deck.pdf` / `slide-*.png`：真实渲染预览（若环境有 LibreOffice）。
- `result.json`：含 output_contract 全部字段 + `case_id`，以及 `status`、`sources`、`uncertainty`、`change_records`。
- `deck_spec.json`：中间产物（页面规格），便于复核与复跑。

## 工作流（5 步）
1. **读取**：解析 `case.json` 与论文；记录模板、页数上限、受众与时长约束；标注无法读取的部分（不猜）。
2. **提取主线**：识别研究问题、核心方法、关键证据（图/表/数据）、主要结论、局限。区分主结论与支撑细节。
3. **设计页结构**：按"一页一主张"编排；每页给出 `title`、`claim`、3–5 条 `bullets`、`evidence`（类型+定位，如 `Fig. 2a, p.4`）与 `notes`（讲稿，解释过渡与强调点，**不复述页面文字**）。
4. **生成 PPT**：把页面规格写成 `deck_spec.json`，调用 `scripts/deck.py` 生成 `deck.pptx` 与 `evidence_map.json`。
5. **渲染与自检**：调用 `scripts/render.py` 导出 `deck.pdf`/PNG；核对页数≤上限、每页有证据、无溢出；写 `result.json`。

## 输出契约与自检（完整性要求）
- 必须先读取 `case.json` 的 `output_contract`、`constraints`（模板 master/layout、受众、时长、页数上限）和固定案例材料；在 `deck_spec.json.constraints` 中明确记录 `template/audience/minutes/max_slides`，不得缺省。
- 每页必须同时含 `title/claim/bullets/evidence/notes`；`notes` 只写过渡、强调点与被问补充，不复述页面文字。
- 生成 `.pptx` 与 `evidence_map.json` 后必须运行：
  ```bash
  python /skills/weekly-skill/scripts/validate_deck.py \
    --outdir /app/output --case /input/case.json
  ```
  失败项先修复；无法修复则 `status=partial` 并写明限制。
- `result.json` 必须包含 `case_id/status/sources/uncertainty/change_records` 及 `output_contract` 要求的全部字段；若未渲染预览，记录 `render=skipped` 及原因。

## 依赖
- Python ≥ 3.10
- `python-pptx ≥ 0.6.21`（`pip install python-pptx`）
- 可选：LibreOffice（`soffice`）用于 PDF/PNG 渲染；无则跳过渲染并在 `result.json` 标注。

## 调用方式
```bash
# 1) 生成页面规格后：
python scripts/deck.py --spec deck_spec.json --out /app/output/deck.pptx \
  --evidence /app/output/evidence_map.json --result /app/output/result.json --case-id "$CASE_ID"

# 2) 渲染预览（有 soffice 时）：
python scripts/render.py --pptx /app/output/deck.pptx --outdir /app/output
```

## deck_spec.json 结构
```json
{
  "title": "论文标题",
  "subtitle": "汇报人 / 单位 / 日期",
  "constraints": {"max_slides": 16, "audience": "课题组", "minutes": 15},
  "slides": [
    {
      "title": "研究问题",
      "claim": "一句话主张",
      "bullets": ["要点1", "要点2"],
      "evidence": [{"type": "section", "locator": "§1, p.1", "note": "问题定义"}],
      "notes": "讲稿：先交代背景，再引出缺口……（不复述要点文字）"
    }
  ]
}
```

## 异常处理
- PDF 加密/无法解析：`status=partial`，在 `uncertainty` 说明，跳过不可读页，不虚构。
- 图表无法定位：该项 `evidence` 标 `"locator":"unresolved"`，`uncertainty` 记录，不编造图号。
- 模板占位符不足：降级为通用版式，并在 `change_records` 记录。
- 字体缺失：改用常见字体（如思源黑体/DejaVu），记录替换。
- 页数超限：按"主结论优先"裁剪支撑页，记录裁剪。

## 最小示例（示例，非正式案例结果）
见 `examples/`：`deck_spec.example.json` 为一份 3 页的最小输入，`examples/README.md` 说明调用与示意输出（示意输出已标注"示例"）。

## 限制
- 不保证对任意模板像素级还原；以"能打开、可编辑、证据可回溯、页数合规"为完成标准。
- 渲染预览依赖 LibreOffice；无该环境时只交 `.pptx` 与 `evidence_map.json`，并在 `result.json` 标注 `render=skipped`。
