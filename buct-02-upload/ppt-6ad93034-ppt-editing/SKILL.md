---
name: academic-ppt-editing
description: 按修改要求编辑一份已有的学术演示稿（.pptx）：改标题和正文、替换文字、插入论文图表、增删页面、调整页序，未涉及的页面保持原样；每一步修改和每页的证据定位都有记录，并按页数上限检查、渲染预览和自检。当用户要求"修改这份 PPT / 按审稿意见更新汇报稿 / 在现有幻灯片里加一页结果或图表 / 迭代演示稿"时使用。
---

# 学术 PPT 生成与编辑（在已有演示稿上迭代）

## 用途与触发条件
- 输入是一份已有的学术演示稿（案例提供的起始稿）和一组修改要求，通常还附有论文或研究材料、模板和页数上限。
- 目标是按修改要求迭代演示稿：改内容、插入图表、增删和调整页面，同时保持每页的证据定位和讲稿备注。
- 不负责论文精读结论、科研绘图设计、文字润色和 PPT 软件开发。

## 输入
- `/input/case.json`：修改要求、起始稿路径、模板、页数上限、受众与时长。
- 起始演示稿（`.pptx`）、论文或研究材料、模板（`.pptx`/`.potx`）。
- **以实际文件为准。** 修改要求里涉及的数字、单位、方法名称要到材料里核对，不按领域标签补写。

## 输出（写入 `/app/output/`）
- `deck.pptx`：编辑后的可编辑演示稿。
- `edit_spec.json`：本次执行的操作清单；`edit_log.json`：每个操作是否生效、修改前后的页数和页标题。
- `evidence_map.json`：页级证据映射（页码 → 论文图/表/章节/页码）。
- `deck.pdf` 和逐页 PNG：真实渲染预览（环境有 LibreOffice 时）。
- `result.json`：含 `output_contract` 全部字段和 `case_id`，以及 `status`、`sources`、`uncertainty`、`change_records`。
- `selfcheck.json`：自检报告。

## 工作流

时间预算有限：先把起始稿复制为输出并写好 `result.json`，保证随时有一份可交付的文件，再逐步应用修改。

1. **读要求和起始稿**：逐条列出修改要求；打开起始稿，记下页数、每页标题、已有的图表和备注。要求不清楚或材料里找不到依据的条目，记入 `uncertainty`，不猜。
2. **核对事实**：修改要求中出现的数值、单位、图表编号，到论文材料中找到对应位置；找不到的条目标为无法核实。
3. **写操作清单**：把每条要求写成 `edit_spec.json` 里的一个操作（见下表）。新增页按“一页一主张”写标题、主张、3–5 条要点、证据定位和讲稿备注；备注写过渡和强调点，不复述页面文字。
4. **执行编辑**：
   ```bash
   python /skills/weekly-skill/scripts/edit_deck.py --deck /input/START.pptx \
     --spec /app/work/edit_spec.json --out /app/output/deck.pptx --case /input/case.json \
     --template /input/TEMPLATE.pptx --log /app/output/edit_log.json \
     --evidence /app/output/evidence_map.json --result /app/output/result.json
   ```
   起始稿的页面尺寸与模板不一致时，如果案例要求成品使用该模板，先运行 `apply_template.py`（参数见 `scripts/apply_template.py` 开头的说明）把起始稿搬进模板，再对输出稿执行编辑。
5. **检查操作结果**：读终端输出和 `edit_log.json`。`ops_failed` 里的每一条都要处理：找不到待替换文字时回到第 1 步核对原文；仍无法完成的，在 `result.json` 的 `uncertainty` 中逐条说明。
6. **渲染与自检**：用 `scripts/render.py` 导出预览，然后运行：
   ```bash
   python /skills/weekly-skill/scripts/selfcheck.py --case /input/case.json --output /app/output --family ppt
   ```
   起始稿中未做编辑、案例也未给证据的页面，`selfcheck.py` 会报 `MAPPING_NO_SOURCE`：能从材料找到来源的补上，找不到的写进 `uncertainty`。

## 操作清单 `edit_spec.json`

| 操作 | 字段 | 作用 |
|---|---|---|
| `replace_text` | `slide`、`find`、`replace` | 在该页所有文字（含表格和组合形状）中替换 |
| `set_title` | `slide`、`text` | 改该页标题 |
| `set_body` | `slide`、`lines` | 改该页正文占位符的内容 |
| `insert_figure` | `slide`、`image` | 在该页右侧插入图片，正文收窄到左半部分 |
| `add_slide` | `position`、`title`、`claim`、`bullets`、`evidence`、`notes`、`figures` | 在指定位置之后新增一页（`position` 从 0 计） |
| `delete_slide` | `slide` | 删除该页 |
| `reorder` | `order` | 按给出的页码顺序重排，例如 `[1,3,2,4]` |

页码按操作执行时的状态计算，前面的操作会改变后面操作的页码。`constraints.max_slides` 是整份演示的页数上限，超出时脚本会给出警告，需要删除或合并页面。

## 异常处理
- 起始稿打不开或已加密：`status=partial`，在 `uncertainty` 写明，不伪造页面。
- 待替换的文字不存在：操作记为未生效，保留原文。
- 页数超限：优先删除或合并支撑性页面，保留主结论页，并记入 `change_records`。
- 模板与起始稿尺寸不一致：见第 4 步。
- 字体缺失：渲染预览会显示替代字体，在 `uncertainty` 中记录。

## 依赖
- Python ≥ 3.10、`python-pptx`（`pip install python-pptx`）。
- 可选：LibreOffice（`soffice`）用于渲染预览。

## 最小示例
`examples/` 中的 `deck_spec.example.json` 和 `README.md` 说明页面规格的字段，新增页面使用相同的字段。示例内容是人为编写的，不是正式案例的结果。

## 限制
- 不重排未涉及的页面；起始稿自身的版式问题不在本题范围内。
- 起始稿里的图表对象（chart）和媒体在搬入模板时不会自动带过去，需要改为图片后重新插入。
- 自检只核对结构、文件和记录，不能判断修改后的内容是否正确；这一点靠逐条对照修改要求和材料。
