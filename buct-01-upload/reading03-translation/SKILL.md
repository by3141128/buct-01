---
name: literature-translation-check
description: 科研文献翻译 Skill，聚焦「术语一致 + 数字/单位保真 + 回译自检」。术语表驱动全篇锁定译名，逐段翻译并保留段号对照，翻译后用 translation_check.py 自动核验数字、百分比、单位、术语统一性与漏译/新增，输出双语对照、证据定位与人工确认清单。适用于将英文（或中文）科研论文忠实翻译为双语对照稿的场景。
---

# 文献翻译 Skill：术语一致 + 数字/单位保真 + 回译自检

## 用途

将科研文献（论文、摘要、报告节选）忠实翻译为目标语言，产出**段落级双语对照**结果，保证：

1. **术语稳**：同一术语在标题、摘要、正文、图注、结论中使用同一译名，术语表被强制执行，而非仅写在提示里。
2. **数字/单位保真**：数值、百分比、单位、公式编号、文献引用标记逐字保留，不回填、不改写。
3. **可核验（回译自检）**：翻译完成后运行 `scripts/translation_check.py` 自动核验，生成问题清单与结构化结果，可指回原文段落。

核心原则：**忠实原文、不增删信息、术语表驱动**。不确定的译法明确标注 `[待确认]`，绝不臆造。

## 触发条件

满足以下任一条件时调用本 Skill：

- 用户要求翻译科研文献（论文全文、摘要、章节、图表题注等）。
- 用户要求对已有译文做术语一致性 / 数字单位 / 漏译核验。
- 用户提供了术语表并要求按术语表翻译。
- 平台案例 `task.md` 要求文献翻译、双语对照或译文核验。

## 输入

- `source_text`：原文全文（可为纯文本；PDF 需先自行提取文字层，提取失败按异常处理）。
- `target_lang`：目标语言（默认：中文；源为中文时默认为英文）。
- `glossary`（可选）：术语表，`[{source, target}]` 列表。未提供时先在翻译前从原文抽取高频领域术语并建立术语表（见流程第 1 步）。
- 运行环境（平台约定）：输入为 `/input/case.json` + `task.md`，工作目录 `/app/work`，最终结果写入 `/app/output/result.json`（含 `output_contract` 全部字段与 `case_id`）。

## 输出

1. **双语对照稿 `bilingual.md`**：由 `render_translation.py` 按 `segments` 逐段生成，每段含段号、原文、译文和必要的译法说明。
2. **术语表 `glossary.md`**：实际使用的 `{source, target}` 清单（含翻译过程中新增并锁定的条目）。
3. **可编辑对齐数据 `translation_aligned.json`**：保存段号、原文、译文与术语表，供逐段修订后重新渲染。
4. **`translation.json`**：自检输入文件（`segments` / `source` / `translation` / `glossary`），存于工作目录。
5. **自检结果**：`validation.json`（问题明细）与 `result.json`（含原 `output_contract`、`case_id` / `status` / `sources` / `uncertainty` / `change_records`），写入 `/app/output`。
6. **人工确认清单**：自检标记的数字不一致、术语不统一、疑似漏译、疑似新增等条目。

## 流程

1. **建术语表**：通读原文，抽取领域术语（含缩写首次出现处的全称），确定唯一译名；合并用户提供的术语表（用户条目优先）。术语表一旦确定，全篇锁定。
2. **分段**：按语义边界（章节、段落、图注、表头、公式块）切分，赋段号 `P1, P2, ...`，跨页/跨栏段落合并为同一段号，保证段号与原文一一对应。
3. **逐段翻译**：携带术语表与前后文逐段翻译。硬规则：
   - 数字、百分比、单位、上下标、公式、文献编号（如 `[12]`、`(Eq. 3)`、Fig. 2）**逐字保留**；
   - 术语严格按术语表译，不得同义替换；
   - 不增删信息；原文无的内容不得补充，原文有的不得省略；
   - 无法确定的译法保留原文并加 `[待确认: 原因]`。
4. **生成段落级交付物**：`translation.json` 必须优先使用 `segments: [{"id":"P1","source":"原文","translation":"译文","note":"译法依据或待确认原因"}]`，再运行：
   ```bash
   python3 /skills/weekly-skill/scripts/render_translation.py \
     --input /app/work/translation.json --case /input/case.json --outdir /app/output
   ```
   只有全文 `source/translation` 而没有 `segments` 时只能生成降级对照，结果保持 `partial`，不得声称已逐段对齐。
5. **回译自检**：运行 `translation_check.py`：
   `python3 /skills/weekly-skill/scripts/translation_check.py --input /app/work/translation.json --outdir /app/output --case-id <case_id>`
   脚本输出 `validation.json` 与更新后的 `result.json`。若校验器覆盖了渲染器写入的产物索引，须重跑渲染器并在最终 `result.json` 中合并两类结果。
6. **修订与回填**：按 `validation.json` 的问题清单逐条修订译文（每条修订记入 `change_records`），复检直至无 FAIL 级问题或明确说明保留原因。
7. **汇总交付**：`bilingual.md` + `glossary.md` + `translation_aligned.json` + `result.json`（`status` 取 `success / partial / failed`，`uncertainty` 列出所有 `[待确认]` 与 WARN 项）。

## 异常处理

- **文字层缺失 / 扫描件 / 公式表格为图片**：不臆造内容。该段标记 `[无法翻译: 原因为…]`，`status` 记 `partial`，并在 `uncertainty` 中说明可人工接管位置（段号）。
- **原文残缺或语言混杂**：按可识别语言翻译，混杂段保留原文并标注。
- **术语冲突**（用户提供术语表与上下文明显不符）：优先用户术语表，但在 `change_records` 记录冲突并提示人工确认。
- **自检 FAIL 无法在预算内修复**：保留最优译文，`status` 记 `partial`，`result.json` 中如实列出未解决 FAIL 项。
- **输入缺失/格式错误**：脚本以非零退出并打印错误；Skill 不继续翻译，`status` 记 `failed` 并给出原因。

## 最小调用示例

```bash
# 工作目录中准备 translation.json：
# {"source": "The yield was 85.2% at 25 °C.", "translation": "在 25 °C 下，产率为 85.2%。",
#  "glossary": [{"source": "yield", "target": "产率"}]}
python3 scripts/translation_check.py --input translation.json --outdir ./out --case-id demo-001
# 产出 ./out/validation.json（问题明细）与 ./out/result.json（结构化结果）
```

`examples/README.md` 中有完整示例（标注为示例，非正式案例结果）。

## 资源与限制

- 仅依赖 Python 3 标准库，离线运行；全部文件为 UTF-8 文本。
- 自检为启发式规则（数字/单位/术语/句数比对），能发现明显错误，**不能替代人工终审**；WARN 项需人工确认。
- 不联网、不调用外部翻译服务、不提交预制答案。
