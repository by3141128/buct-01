---
name: academic-polish-fidelity
description: 学术语言润色 Skill，聚焦"保真改写 + 修改理由可追溯 + 事实不变"。对论文/摘要/基金申请等学术文本做最小编辑式润色，严格保留原意、限定强度、数据、单位与引用标记，逐条输出"原文-改文-修改类型-理由"的对照记录，并用脚本自动校验数字/单位/引用未变。当用户要求润色、改写、校对学术文本且要求不改变事实与结论时触发。
---

# 学术语言润色（保真改写版）

## 用途
对学术文本（论文段落、摘要、引言、方法、基金申请书、审稿回复等）进行语言润色：
修正语法、搭配、标点、术语一致性与中式英语，但**只做最小编辑**，绝不改变作者主张。

三条铁律：
1. **保真**：限定词强度（may/suggests/significantly 等）、因果与相关的区分、否定范围、数据、单位、引用编号、图表指向一律保持原样。
2. **可追溯**：每一处修改都记录 `before / after / type / reason`，第三方可据此判断"这处该不该改"。
3. **不臆造**：不新增材料外的事实、数据、引用；不确定的地方标注为"待人工确认"，不替作者下结论。

## 触发条件
应触发：
- 用户给出学术文本并要求"润色 / 校对 / 改写 / 修改语言 / polish / proofread"。
- 用户要求润色同时保留原意、数据、引用。

不应触发（避免误用）：
- 纯内容问答、文献解读、写作建议咨询（不实际给文本时不应擅自改写）。
- 用户明确要求"重写 / 大幅改写 / 改变结论或语气定位"——此时先确认保真约束是否仍然适用。

## 输入
- 待润色文本：纯文本、Markdown 或 LaTeX 片段（公式与环境原样保留，不改动其内容）。
- 可选：目标文体（期刊论文/学位论文/基金/审稿回复/英文摘要）、目标语言、术语表、风格要求。

## 输出
一个 `polish.json`（UTF-8），结构如下：
```json
{
  "case_id": "案例标识（来自输入）",
  "before": "原文全文",
  "after": "润色后全文（与 before 结构对齐，仅做最小编辑）",
  "changes": [
    {"before": "原句或片段", "after": "改后句或片段", "type": "语法|搭配|标点|术语一致性|语气|句式|中式英语", "reason": "为什么改、依据什么规则或惯例"}
  ],
  "uncertainty": ["无法判断或需人工确认之处"],
  "notes": "文体/术语表等执行依据"
}
```
- `changes` 至少覆盖所有实质改动；改动极少时可少于 5 条，但每条必须有 `reason`。
- 同时在正文回复中给出**前后对照**（逐段或逐句）和改动理由汇总。

## 流程
1. **读取输入**：读 `/input/case.json` 与 `task.md`，提取原文、文体与格式约束、case_id；以实际文件内容为准，不凭标签猜测。
2. **建立事实清单**：从原文提取所有数字、单位、引用标记（[1]、(Author, 2020)、Fig. 2、式(3) 等）、术语与限定词，作为"不可变集合"。
3. **分句最小编辑**：逐句只修正硬错误与明显不当表达；保留句式承载的信息结构；术语全篇统一（首次出现给全称+缩写）。
4. **回读校验**：改写后通读，确认无限定强度漂移、无结论加强/削弱、引用指向仍对得上。
5. **机器校验**：把 `polish.json` 交给 `scripts/polish_check.py` 检查（见下），不通过则修正后复检。
6. **写出可直接使用的交付物**：先运行渲染器，再运行校验器：
   ```bash
   python3 /skills/weekly-skill/scripts/render_polish.py \
     --input /app/work/polish.json --case /input/case.json --outdir /app/output
   cd /app/work && python3 /skills/weekly-skill/scripts/polish_check.py . /app/output
   ```
   `/app/output` 必须包含：
   - `polished.md`：润色后的完整文本，可直接使用；
   - `comparison.md`：原文—润色稿对照；
   - `changes.md`：逐句修改类型、前后文本和理由；
   - `terminology.md`：术语与缩写表，未提供时如实标 missing；
   - `polish.json`（主产物）、`validation.json`、`result.json`；`result.json` 保留原 `output_contract`，并含 `case_id/status/sources/uncertainty/change_records`。

## 校验脚本
`scripts/polish_check.py`（纯 Python3 标准库）在工作目录读取 `polish.json`，检查：
- after 中的数字、单位、引用标记集合与 before 一致（不增不减）；
- `changes` 每条都有非空 `reason`，且每条 before 能在原文中找到（防止臆造改动）；
- after 不含 TODO / 占位符（如 `XXX`、`[待补]`、`???`）；
- after 与 before 长度差异在可解释范围内（默认 ±40%，且与 changes 数量粗略相称）。

用法：
```bash
cd /app/work && python3 /skills/weekly-skill/scripts/polish_check.py
# 或本地：python3 scripts/polish_check.py [polish.json 所在目录] [输出目录]
```
生成 `validation.json`（逐条检查结果）与 `result.json`（`case_id/status/sources/uncertainty/change_records`）。`status` 取值：`ok`（全部通过）、`partial`（有警告或待确认项）、`fail`（硬性校验失败，需返修）。

## 异常处理
- **输入缺失/无法解析**：`status=fail`，`uncertainty` 说明缺什么，不编造内容。
- **材料不足或事实冲突**：保留原文不改，在 `uncertainty` 中标注冲突点，列为待人工确认。
- **术语表内部冲突 / 目标文体不明**：按期刊论文默认文体执行，并在 `notes`/`uncertainty` 中说明所作假设。
- **超长输入**：分章节处理，各章独立生成 changes，最后合并校验；不中途丢弃内容。
- **校验失败**：根据 `validation.json` 逐条返修，直至 `ok` 或说明为何只能 `partial`。
- **公式、代码、LaTeX 环境**：不改动其内部；仅润色 surrounding prose。

## 最小调用示例
见 `examples/README.md`（示例，非正式案例结果）。
