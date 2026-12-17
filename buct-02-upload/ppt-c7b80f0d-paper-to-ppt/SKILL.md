---
name: paper-to-academic-ppt
description: 把一篇科研论文（PDF/文本）转成可编辑的学术汇报 PPT（.pptx）：在案例给定模板的母版和版式内排版，每页一个主张，可插入论文原图并标注出处，页级证据映射回论文的图/表/章节/页码，讲稿备注不重复页面文字，按页数上限裁剪，并产出真实渲染预览（PDF/PNG）和自检报告。当用户要求"把论文做成汇报 PPT / 组会 slides / 答辩 deck"或"按模板生成学术演示"时使用。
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
- `validation.json`、`selfcheck.json`：两道自检的报告。
- `/app/output/` 里不要放模板文件；模板是输入，留在 `/app/work/`。

## 工作流（6 步）

时间预算有限：先按下面流程完整走一遍并保存可交付的 `deck.pptx`、`evidence_map.json`、`result.json`，再回头改进内容；不要等到最后才写产物。

0. **找模板**：在 `case.json` 的约束字段和 `/input` 目录中找 `.pptx`/`.potx` 模板。找到就必须在模板内生成；确实没有才用默认主题，并在 `change_records` 写明。模板自带的已有页面不保留。
1. **读取**：解析 `case.json` 与论文；记录模板、页数上限、受众与时长约束；标注无法读取的部分（不猜）。
2. **提取主线**：识别研究问题、核心方法、关键证据（图/表/数据）、主要结论、局限。区分主结论与支撑细节。
3. **设计页结构**：按"一页一主张"编排；每页给出 `title`、`claim`、3–5 条 `bullets`、`evidence`（类型+定位，如 `Fig. 2a, p.4`）与 `notes`（讲稿，解释过渡与强调点，**不复述页面文字**）。支撑性页面标 `"optional": true`，超页数时会先被裁掉。页数上限按整份演示计算，标题页算一页。
4. **截取论文插图**：结果页尽量放论文原图。用环境里的 PDF 渲染工具把对应区域存到 `/app/work/`，在该页加 `figures`，写明 `caption`（含图号）和 `source`（如“原文 Fig. 2a”）。示意图要注明是示意图，不能当作实验数据。数值、单位、方法名称照抄原文。
5. **生成 PPT**：把页面规格写成 `deck_spec.json`，调用 `scripts/deck.py`（加 `--case` 与 `--template`）生成 `deck.pptx` 与 `evidence_map.json`。脚本会合并已有的 `result.json`，不会覆盖其中已填写的 `output_contract` 字段。
6. **渲染与自检**：调用 `scripts/render.py` 导出 `deck.pdf`/PNG；再依次运行下面两段自检。

## 输出契约与自检（完整性要求）
- 必须先读取 `case.json` 的 `output_contract`、`constraints`（模板 master/layout、受众、时长、页数上限）和固定案例材料；在 `deck_spec.json.constraints` 中明确记录 `template/audience/minutes/max_slides`，不得缺省。
- 每页必须同时含 `title/claim/bullets/evidence/notes`；`notes` 只写过渡、强调点与被问补充，不复述页面文字。
- 生成 `.pptx` 与 `evidence_map.json` 后必须运行：
  ```bash
  python /skills/weekly-skill/scripts/validate_deck.py \
    --outdir /app/output --case /input/case.json
  python /skills/weekly-skill/scripts/selfcheck.py \
    --case /input/case.json --output /app/output --family ppt --template /app/work/template.pptx
  ```
  `selfcheck.py` 核对 `output_contract` 字段、`case_id`、页数、预览页数、证据映射是否覆盖每一页并带来源。出现 `FAIL` 先修复；无法修复则 `status=partial` 并在 `uncertainty` 写明。
- `result.json` 必须包含 `case_id/status/sources/uncertainty/change_records` 及 `output_contract` 要求的全部字段；若未渲染预览，记录 `render=skipped` 及原因。

## 依赖
- Python ≥ 3.10
- `python-pptx ≥ 0.6.21`（`pip install python-pptx`）
- 可选：LibreOffice（`soffice`）用于 PDF/PNG 渲染；无则跳过渲染并在 `result.json` 标注。

## 调用方式
```bash
# 1) 生成页面规格后：
python /skills/weekly-skill/scripts/deck.py --spec /app/work/deck_spec.json \
  --out /app/output/deck.pptx --case /input/case.json --template /app/work/template.pptx \
  --evidence /app/output/evidence_map.json --result /app/output/result.json

# 2) 渲染预览（有 soffice 时）：
python /skills/weekly-skill/scripts/render.py --pptx /app/output/deck.pptx --outdir /app/output
```

## deck_spec.json 结构
```json
{
  "title": "论文标题",
  "subtitle": "汇报人 / 单位 / 日期",
  "constraints": {"max_slides": 16, "audience": "课题组", "minutes": 15, "template": "template.pptx"},
  "slides": [
    {
      "title": "研究问题",
      "claim": "一句话主张",
      "bullets": ["要点1", "要点2"],
      "evidence": [{"type": "section", "locator": "§1, p.1", "note": "问题定义"}],
      "notes": "讲稿：先交代背景，再引出缺口……（不复述要点文字）",
      "optional": false,
      "figures": [{"image": "/app/work/fig2a.png", "caption": "Fig. 2a 误差随样本量的变化（示例）", "source": "原文 Fig. 2a"}]
    }
  ]
}
```

## 异常处理
- PDF 加密/无法解析：`status=partial`，在 `uncertainty` 说明，跳过不可读页，不虚构。
- 图表无法定位：该项 `evidence` 标 `"locator":"unresolved"`，`uncertainty` 记录，不编造图号。
- 模板占位符不足：降级为通用版式，并在 `change_records` 记录。
- 字体缺失：改用常见字体（如思源黑体/DejaVu），记录替换。
- 页数超限：`deck.py` 先裁掉标为 `optional` 的页面，再从末尾裁剪，并把裁掉的页记入 `change_records`。
- 模板损坏或没有“标题+正文”版式：改用模板主题下的空白版式或默认主题，记录原因。
- 插图文件不存在：该页不插图，记录原因；不影响其他页。

## 最小示例（示例，非正式案例结果）
见 `examples/`：`deck_spec.example.json` 为一份 3 页的最小输入，`examples/README.md` 说明调用与示意输出（示意输出已标注"示例"）。

## 限制
- 不保证对任意模板像素级还原；以"在给定模板内生成、能打开、可编辑、证据可回溯、页数合规"为完成标准。
- 自检只能核对结构和文件，不能判断页面内容是否忠于论文；这一点靠逐页对照原文。
- 渲染预览依赖 LibreOffice；无该环境时只交 `.pptx` 与 `evidence_map.json`，并在 `result.json` 标注 `render=skipped`。
