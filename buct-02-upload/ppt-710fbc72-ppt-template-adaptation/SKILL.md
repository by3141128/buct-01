---
name: academic-ppt-template-adaptation
description: 把一份已有的学术演示稿（.pptx）适配到指定的演示模板：沿用模板的母版、版式、字体层级、配色和页面尺寸，逐页迁移标题、正文、图片、表格和讲稿备注，记录每页的版式对应关系和未能迁移的对象，并按页数上限检查、渲染预览和自检。当用户要求"把这份 PPT 换成组会/学院/会议模板 / 套用模板并统一版式 / 适配 16:9 或 4:3"时使用。
---

# 学术 PPT 模板与格式适配

## 用途与触发条件
- 输入是一份已有的学术演示稿（案例提供的起始稿）和目标模板，通常附有论文材料、页数上限、受众与时长。
- 目标是让成品在目标模板中打开、放映和编辑：版式来自模板的母版，内容来自起始稿，每页仍能回溯到论文。
- 不负责论文精读结论、科研绘图设计、文字润色和 PPT 软件开发。

## 输入
- `/input/case.json`：起始稿和模板的路径、页数上限、受众与时长。
- 起始演示稿、模板（`.pptx`/`.potx`，含母版和版式）、论文或研究材料。
- **以实际文件为准。**

## 输出（写入 `/app/output/`）
- `deck.pptx`：适配到模板后的可编辑演示稿，页面尺寸与模板一致。
- `layout_map.json`：每页的来源版式、目标版式、带入的文字行数、图片数、表格数，以及未能带入的对象。
- `evidence_map.json`：页级证据映射（页码 → 论文图/表/章节/页码）。
- `deck.pdf` 和逐页 PNG：真实渲染预览（环境有 LibreOffice 时）。
- `result.json`：含 `output_contract` 全部字段和 `case_id`，以及 `status`、`sources`、`uncertainty`、`change_records`。
- `selfcheck.json`：自检报告。

## 工作流

时间预算有限：先完成一次完整适配并保存产物，再处理 `layout_map.json` 里列出的遗留问题。

1. **读起始稿和模板**：记下起始稿的页数、每页标题、图片、表格、备注；记下模板的页面尺寸和可用版式（封面版式、标题加正文版式）。
2. **执行适配**：
   ```bash
   python /skills/weekly-skill/scripts/apply_template.py --deck /input/START.pptx \
     --template /input/TEMPLATE.pptx --out /app/output/deck.pptx --case /input/case.json \
     --map /app/output/layout_map.json --result /app/output/result.json
   ```
   脚本为起始稿的每一页在模板中新建一页：标题进入版式的标题占位符，其他文字进入正文占位符并保留层级，图片按原比例放到页面右半部分，表格原样复制，讲稿备注复制。模板中原有的示例页面不保留。
3. **处理遗留对象**：读 `layout_map.json` 的 `dropped`。起始稿里的图表对象和媒体不会自动带入：能用环境工具导出为图片的，用 `scripts/edit_deck.py` 的 `insert_figure` 操作重新插入；不能的写进 `uncertainty`。
4. **补页和核对内容**：案例要求新增页面时，用 `scripts/deck.py` 的页面规格格式准备新页，再用 `scripts/edit_deck.py` 的 `add_slide` 操作插入。逐页核对迁移后的文字与起始稿一致，没有被截断或合并错位。
5. **证据映射**：写 `evidence_map.json`，每页给出论文中的图、表、章节或页码。起始稿没有提供的页面，到论文材料中定位；找不到的写进 `uncertainty`。
6. **页数、渲染与自检**：页数超过上限时用 `edit_deck.py` 删除或合并支撑性页面。然后用 `scripts/render.py` 导出预览，并运行：
   ```bash
   python /skills/weekly-skill/scripts/selfcheck.py --case /input/case.json \
     --output /app/output --family ppt --template /input/TEMPLATE.pptx
   ```
   它会核对页面尺寸与模板一致、`output_contract` 字段、页数、预览页数和证据映射。出现 `FAIL` 先修复；无法修复的写进 `uncertainty`，并把 `status` 设为 `partial`。

## 异常处理
- 模板损坏或没有“标题+正文”版式：记录原因，改用模板的封面版式承载正文，不退回其他主题。
- 起始稿页面尺寸与模板不同：以模板尺寸为准，内容按版式重新排布，不拉伸图片。
- 正文过长：脚本在文字总量大时自动减小字号；预览中仍溢出的页面，拆成两页或删减要点，并记入 `change_records`。
- 字体缺失：渲染预览显示替代字体，在 `uncertainty` 中记录。

## 依赖
- Python ≥ 3.10、`python-pptx`（`pip install python-pptx`）。
- 可选：LibreOffice（`soffice`）用于渲染预览。

## 最小示例
`examples/` 中的 `deck_spec.example.json` 和 `README.md` 说明新增页面所用的页面规格。示例内容是人为编写的，不是正式案例的结果。

## 限制
- 版式位置由模板决定，不保证与起始稿逐像素一致。
- 形状里的自由图形、艺术字、图表对象和媒体不迁移，只在 `layout_map.json` 中列出。
- 自检只核对结构、尺寸、文件和记录，不能判断版面是否美观、内容是否正确；这两点靠看预览和对照材料。
