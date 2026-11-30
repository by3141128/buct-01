---
name: paper-structured-notes
description: 将真实科研文献整理为可核验的一页纸结构化笔记：研究问题、方法、三条主要结果、两条局限和一条可延伸方向，每条强制保留原文锚点；用 render_notes.py 生成 notes.md、source_map.md 和 result.json，再用 notes_audit.py 校验并修复。适用于论文阅读、文献总结、论文卡片与结构化笔记，缺失或不可读内容如实标 missing，不臆造结论或来源。
---

# paper-structured-notes：一页纸结构化笔记

## 用途与边界

把一篇真实论文整理成**字段完整、来源可回链、缺口明确**的笔记，而不是通读式压缩摘要。笔记骨架应跟随论文自身论证顺序；方法保留数据、样本、实验/模型条件，结果保留关键数值及适用范围，局限不得从领域常识补造。

只在有实际论文材料时执行。无材料、材料无权限或无法解析时，仍按格式交付部分/失败结果，说明人工接管点，不根据文件名或领域标签猜内容。

## 输入与路径

| 输入 | 要求 |
|---|---|
| `/input/case.json` | 读取 `case_id` 和原 `output_contract`；不得改写原契约 |
| `/input/task.md` | 确认题目边界及额外输出字段 |
| 论文材料 | 读取 `/input` 或案例明确指定的 PDF/正文；不得假设已有抽取答案层 |

平台将本 Skill 安装到 `/skills/weekly-skill`。在 `/app/work` 处理中间文件，把 `notes.md`、`source_map.md`、`notes.json`、`validation.json`、`result.json` 放入 `/app/output`。脚本只依赖 Python 3 标准库。

## notes.json 字段契约

```json
{
  "case_id": "从 case.json 读取",
  "output_contract": {"优先保留 case.json 中的原对象，勿照抄此示意键值"},
  "question": {"text": "研究问题", "source": "Introduction, ¶2, p.1"},
  "method": {"text": "数据、方法与关键条件", "source": "Methods, ¶1, p.2"},
  "results": [
    {"text": "主要结果1", "source": "Results, ¶3, p.4 / Fig.2"},
    {"text": "主要结果2", "source": "Results, ¶4, p.4"},
    {"text": "主要结果3", "source": "Results, ¶5, p.5"}
  ],
  "limitations": [
    {"text": "原文明确报告或可由原文直接支持的局限1", "source": "Discussion, ¶4, p.6"},
    {"text": "局限2", "source": "Discussion, ¶5, p.6"}
  ],
  "extensions": [
    {"text": "延伸方向1", "source": "Conclusion, ¶1, p.7", "note": "若非作者原话，注明推断依据"}
  ],
  "sections": [
    {"title": "与原论文一致的章节名", "purpose": "本章节目的", "method": "本章节方法",
     "result": "本章节结果", "conclusion": "本章节结论", "source": "实际章节/段落/页码"}
  ],
  "uncertainty": ["材料解析或判断的不确定性"],
  "change_records": [{"action": "人工/Agent 实际修复记录", "detail": "实际改动"}]
}
```

- 共 **8 条**：问题 1、方法 1、结果恰好 3、局限恰好 2、延伸恰好 1。每条必须是含 `text`、`source` 的对象；可选 `note`。
- `source` 使用能实际定位的最细锚点：章节标题 + 段落号 + 页码/图表/字段。锚点字符串必须与自建 `materials_index.json` 中对应项完全一致。
- 缺项、空串、`TODO` 或不可读条目使用 `{"text":"missing","source":"missing","note":"具体原因及人工接管位置"}`；数量不足也补这样的占位，**不硬凑**。
- 有结论但缺来源时保留结论，将 `source` 设为 `missing` 并写 `note`；它仍是 partial，不能伪装成已核验事实。
- 两处材料冲突时并列两说及各自锚点，在 `note` 标 `conflict`；延伸方向若含推断，必须标明推断依据。
- `uncertainty` 和 `change_records` 必须是数组。渲染器会保留它们，并追加自身生成记录。

## 固定闭环

严格按 **读取材料 → 建章节索引 → 建 notes.json（含 sections）→ 一页纸成稿与章节成稿 → 校验 → 修复** 执行。修复后从成稿步骤重跑；只有最新校验 `PASS` 且必需字段无缺口时才最终标 `success`。

### 1. 读取材料并建索引

1. 读取 `case.json`、`task.md`，确认 `case_id`、原 `output_contract` 和任务附加要求。
2. 从实际 PDF/文本提取正文，保留页码；按论文原有标题切章节并顺序编号段落。
3. 建 `/app/work/materials_index.json`：`{"sources":["Introduction, ¶2, p.1", "..."]}`，只列实际存在且核对过的锚点。
4. 扫描件、加密/权限受限、双栏错序、图表公式缺失、截断等均写入 `uncertainty`；无法支撑的条目标 `missing`。

### 2. 建 notes.json 并首次成稿

按字段契约写 `/app/work/notes.json`，逐条回原文核对数值、变量、条件和来源，然后运行：

```bash
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json \
  --case /input/case.json \
  --outdir /app/output
```

渲染器固定生成：
- `notes.md`：一页纸五个固定板块，八条均显式带 `source`，缺口带 `note`。
- `source_map.md`：每条结论到来源段落的逐项映射。
- `result.json`：含 `case_id/status/sources/uncertainty/change_records/output_contract`，并记录 notes 哈希和校验状态。

再生成按原章节对齐的笔记和覆盖矩阵：

```bash
python3 /skills/weekly-skill/scripts/render_sections.py \
  --notes /app/work/notes.json --index /app/work/materials_index.json \
  --case /input/case.json --outdir /app/output
```

`sections` 必须跟随原论文实际章节顺序，每章记录 `title/purpose/method/result/conclusion/source`；未报告的字段写 `missing`，不能用整篇摘要替代章节总结。产物为 `section_notes.md` 与 `coverage_matrix.json`，缺章节、缺字段或来源未登记时结果保持 `partial`。

未传 `--validation` 时状态至多为 `partial`，避免把未校验草稿当成最终成功结果。原 `output_contract` 的读取优先级为 `case.json` → `notes.json` → 明示的 Skill 默认契约。

### 3. 校验

```bash
python3 /skills/weekly-skill/scripts/notes_audit.py \
  --notes /app/work/notes.json \
  --index /app/work/materials_index.json \
  --outdir /app/work/audit \
  --case-id <case_id>
```

退出码：`0=PASS`、`2=FAIL`、`3=输入错误`。读取 `/app/work/audit/validation.json`，逐项修复数量、空文本、占位符、missing 说明及来源索引不匹配；不得以忽略退出码代替修复。未提供 `--index` 时只能检查格式，结果必须保留“来源可回链性未核验”的不确定性。

### 4. 修复、重跑并定稿

每次修改 `notes.json` 后，重新执行首次成稿和校验，避免使用过期 `validation.json`。最新校验 `PASS` 后，将校验结果合并进最终结果：

```bash
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json \
  --case /input/case.json \
  --validation /app/work/audit/validation.json \
  --outdir /app/output
cp /app/work/notes.json /app/output/notes.json
cp /app/work/audit/validation.json /app/output/validation.json
```

若原 `output_contract` 还要求其他结果字段，必须依据实际材料补齐，不能删除上述固定字段；无法完成的字段说明原因并保持 `partial`。渲染器会对缺文件、坏 JSON、字段缺失继续产出可检查的 partial/unable 产物；写目录失败则返回非零并报告错误。

## 最小调用示例

以下仅演示接口，不是正式案例结果。完整示意输入见 `examples/README.md`。

```bash
# 已读取真实论文并写好 /app/work/notes.json 与 materials_index.json
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json --case /input/case.json --outdir /app/output
python3 /skills/weekly-skill/scripts/notes_audit.py \
  --notes /app/work/notes.json --index /app/work/materials_index.json \
  --outdir /app/work/audit --case-id demo-001
# 若退出 2：按 validation.json 修复 notes.json，再从 render_notes.py 开始重跑。
# 最新 PASS 后合并校验：
python3 /skills/weekly-skill/scripts/render_notes.py \
  --notes /app/work/notes.json --case /input/case.json \
  --validation /app/work/audit/validation.json --outdir /app/output
```

## 异常处理

| 情况 | 必须动作 |
|---|---|
| notes.json 不存在、非 UTF-8、坏 JSON | 渲染八条 `missing` 及原因，`status=unable`；修复输入后重跑闭环 |
| 扫描件、加密或权限受限 PDF | 能识别多少写多少；其余 `missing`，说明需人工 OCR/授权的位置；完全不可读为 `unable` |
| 双栏错序、页码缺失 | 先核对阅读顺序；锚点降级到章节+段落并记录不确定性，不编页码 |
| 图表/公式提取失败 | 依赖该内容的条目标 `missing`，注明实际图表位置及解析失败原因 |
| 原文未报告或无法判断 | `text/source=missing` + 具体 `note`，不用常识补齐 |
| 材料冲突 | 并列冲突表述及各自来源，在 `note` 标 `conflict`，结果保持 `partial` |
| 非中文论文 | 笔记用中文，术语可附原文，锚点保留原章节名；数字和单位不回译改写 |
| 超长文/预算不足 | 先保存 partial；按原章节顺序覆盖，明确未读范围，不能声称读完全文 |
| 校验 FAIL 或索引不命中 | 按 `validation.json` 修复；重跑成稿与校验，直到 PASS 或如实保留 partial |
| 输出目录不可写 | 检查 `/app/output` 路径和权限；不能伪称已生成文件 |

## 最终自查

- [ ] 研究问题、方法、3 结果、2 局限、1 延伸共 8 条，顺序对齐原论文论证。
- [ ] 每条都有真实细粒度来源；所有 `missing` 均有原因明确的 `note`。
- [ ] 数值、变量、条件和局限性表述与原文一致，没有臆造内容、来源或 benchmark。
- [ ] 最新 `validation.json` 为 `PASS`；未通过时结果诚实标 `partial`/`unable` 并说明剩余问题。
- [ ] `result.json` 含真实 `case_id`、`status`、`sources`、`uncertainty`、`change_records`、原 `output_contract` 及题目附加字段。
- [ ] `/app/output` 同时包含可编辑 `notes.json`、成稿 `notes.md`、映射 `source_map.md` 和校验记录。
