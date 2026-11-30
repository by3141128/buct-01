---
name: latex-compile-check
description: LaTeX 编译检查与保守修复 Skill：按 latex_check.py（静态诊断 undefined / multiply-defined / rerun）→ latex_fix.py（只做三类确定性低风险修复：重复 \label 加后缀并同步 \ref/\eqref、align 缺 \\ 的安全补写、未定义 \ref/\cite 只记录）→ latex_build.py（latexmk 优先、否则 pdflatex 多轮编译确认收敛，并对日志做常见错误分类）的闭环运行。输出含 output_contract 回填与 case_id，绝不伪造编译结果。适用于 .tex 编译排错、引用一致性核对与可重复构建任务。
---

# LaTeX 编译检查与保守修复 Skill

本 Skill 只解决一个问题：**让 LaTeX 源码“编译得通、改得对、复现得了”**，并且每一步都留证据。

核心原则：**能确定且低风险的才自动修；不能确定的宁可记录不修改。** 本 Skill 不做模糊匹配、不改写正文措辞、不重排公式、不编造文献条目、不伪造编译结果。

它由三个纯 Python3 标准库脚本组成，固定形成 **检查 → 保守修复 → 编译确认收敛** 的闭环：

| 阶段 | 脚本 | 作用 | 产物 |
|-|-|-|-|
| ① 检查（只读，不改源码） | `scripts/latex_check.py` | 静态扫描 `.tex`/`.bib` + 解析既有 `.log`，只诊断 undefined / multiply-defined / rerun 三类问题 | `issues.json`、`result.json` |
| ② 保守修复（可解释、可回滚） | `scripts/latex_fix.py` | 只做三类确定性修复；每条改动写清 before/after/理由/置信度；也可 `--no-compile` 只修不编 | `corrected/`、`fix_report.json`、`changes.diff`、`result.json` |
| ③ 编译确认收敛 + 错误分类 | `scripts/latex_build.py` | `latexmk` 优先、否则 `pdflatex` 多轮编译；解析 `.log` 给出“文件:行号 → 根因 → 修复建议”，诚实标注 `unavailable` | `compile_report.json`、`result.json`（`build`/`compile`） |

> 判据：**不加载编译器时不产出 PDF、不编造日志**；`compile.status="unavailable"` 是诚实降级，不是失败。
> `latex_fix.py` 内建的编译仍保留，用于“一步到位的快速修复”；需要权威的多轮收敛确认与错误分类时，必须用 `latex_build.py` 跑第 ③ 阶段。

---

## 1. 触发条件

满足任一条件即应加载：

- 任务要求编译 `.tex`、修复编译报错、把稿件迁入期刊/会议/学位论文模板并确认编译通过；
- 任务要求核对或修正 `\label`/`\ref`/`\eqref`/`\cite` 的编号与一致性；
- `/input`、`/app/work` 出现 `.tex`/`.bib`/`.log`，且 `case.json` 的 `output_contract` 要求交付可编译源码、修改记录或可核验证据；
- 需要证明“他人按记录的引擎/宏包版本、编译命令与轮次可复现同一 PDF”。

不适用：纯文本改写且不涉及编译；纯 PDF 抽取且无需核对引用（按普通阅读/改写处理）。

---

## 2. 运行环境与路径约定（平台硬约束）

- Skill 安装目录：`/skills/weekly-skill`
- 输入：`/input/case.json`（含 `case_id`、`output_contract`）与 `/input/task.md`；材料按实际文件读取，不依据标签臆测
- 工作目录：`/app/work`；最终结果与可编辑产物：`/app/output`
- `/app/output/result.json` 必须含 `case_id`、`status`、`sources`、`uncertainty`、`change_records` 与 `output_contract`（原始契约对象），并回填 `output_contract` 声明的全部字段（无内容则置 `null`）
- 资源：≤50 个 UTF-8 文本文件、单个 ≤500KB、总量 ≤2MB、禁止符号链接；不得提交预制答案或伪造编译结果

脚本路径：

- `/skills/weekly-skill/scripts/latex_check.py`
- `/skills/weekly-skill/scripts/latex_fix.py`（与本文件同目录的 `latex_check.py` 会被自动调用来复核）
- `/skills/weekly-skill/scripts/latex_build.py`（多轮编译确认收敛 + 常见错误分类；不修改源码）

---

## 3. 输入

| 输入 | 必需 | 说明 |
|-|-|-|
| `/input/case.json` | 是 | `case_id`、`output_contract`、任务约束 |
| `/input/task.md` | 是 | 题面、体裁/受众/格式要求 |
| `.tex`（主文件 + `\input`/`\include` 子文件） | 是 | 主文件含 `\documentclass` 与 `\begin{document}` |
| `.bib` / `\bibitem` | 否 | 用于判断 `\cite` 是否已定义 |
| 已有 `.log` | 否 | 有则作为权威证据优先于静态分析 |
| `.cls`/`.sty`/图片 | 否 | 一并复制到 `corrected/`，保证交付物可独立编译 |

---

## 4. 标准流程（必须按序执行：check → 保守 fix → build 多轮确认收敛）

### 第 1 步：确认工程与案例元信息

```bash
ls /input; ls /app/work
python - <<'PY'
import json; d=json.load(open('/input/case.json',encoding='utf-8'))
print(d.get('case_id')); print(json.dumps(d.get('output_contract'),ensure_ascii=False,indent=2))
PY
```

把材料复制到 `/app/work`（保留目录结构：`.tex`/`.bib`/`.log`/`.cls`/`.sty`/图片），**不要改动原文件**。

### 第 2 步：检查（只读，不改源码）

```bash
python /skills/weekly-skill/scripts/latex_check.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

- `latex_check.py` **只做静态诊断**：undefined / multiply-defined / rerun，不启动编译器、不做模糊匹配。
- 读 `/app/output/issues.json`：`detector="log"`（权威）优先于 `detector="tex_static"`（启发式，`confidence="heuristic"`）。

### 第 3 步：保守修复（只修能确定的）

```bash
python /skills/weekly-skill/scripts/latex_fix.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

脚本动作（全部写入 `fix_report.json`）：

1. 复制完整工程到 `/app/output/corrected/`（跳过 `.aux/.log/.bbl` 等中间产物，保留 `.bib/.cls/.sty/图片`）；
2. 按第 6 节的三类规则修复 `.tex`，每条改动记录 `rule / line / before / after / reason / confidence / review_required`；
3. 生成 `changes.diff`（unified diff，可 `git apply` 复核）；
4. 若存在 `latexmk/pdflatex`（或 xelatex/lualatex）：在 `corrected/` 中多轮编译（必要时插入 bibtex/biber），记录每轮命令、返回码、收敛状态、错误、PDF 路径与日志摘要；没有编译器则标 `compile.status="unavailable"`，绝不伪造编译结果；
5. 调用 `latex_check.py` 对 `corrected/` 做静态复核，把剩余问题写入 `post_check`；
6. 写出 `fix_report.json` 与 `result.json`。

只做静态修复、不编译（例如环境无 TeX、时间紧张，或准备交给第 4 步统一编译）时用 `--no-compile`：

```bash
python /skills/weekly-skill/scripts/latex_fix.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output --no-compile
```

> 推荐：需要**权威的多轮收敛确认与错误分类**时，第 3 步加 `--no-compile`，把编译统一交给第 4 步的 `latex_build.py`，避免两份构建记录不一致。

### 第 4 步：复核与编译确认（可选，环境有 TeX 时执行）

> `latex_build.py` 只是本地/评审端可用的补充证据入口，**不是必须步骤**。环境无 `latexmk/pdflatex` 时，直接记录 `compile.status="unavailable"` 并交付静态修复结果，不得为了跑 build 额外消耗预算或伪造编译记录；更不能让 build 失败覆盖已经可交付的 `corrected/` 源码。

**4.1 重新静态检查修复后的工程**（推荐用干净目录，避免读到旧 `.log`）：

```bash
python /skills/weekly-skill/scripts/latex_check.py \
  --input-dir /app/output/corrected --work-dir /app/output/corrected \
  --project-dir /app/output/corrected --output-dir /app/work/recheck
```

**4.2 编译确认 + 错误分类**（`latexmk` 优先，否则 `pdflatex` 多轮；只编译不改源码）：

```bash
python /skills/weekly-skill/scripts/latex_build.py \
  --project-dir /app/output/corrected \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

- 无 TeX 时 `compile.status="unavailable"`（诚实降级，绝不伪造 PDF/日志）。
- 读 `/app/output/compile_report.json` 的 `errors[]`：每条含 `location`（文件:行号）、`category`、`root_cause`、`suggestion`；`error_lines[]` 是可直接给 Agent 看的“文件:行号 → 根因 → 修复建议”。

收敛判据（有编译器时，四条同时满足才算 `ok`）：

1. `latex_check` 的 `issues` 中无 `severity="error"` 项；
2. `compile_report.build.error_count == 0`（无 `!` / `file.tex:NN:` 报错）；
3. `compile_report.undef_refs` 与 `undef_cites` 均为空、`rerun_required` 为 `false`；
4. `compile_report.build.pdf` 非空（`Output written on ...pdf` 已出现）。

未收敛时：读 `compile_report.errors` → 回到第 3 步只修一类问题 → 重跑第 3、4 步。**不要**在旧日志上推测后续错误，也**不要**为“让日志闭嘴”做不能确定的修改。

### 第 5 步：交付

- 可编辑源码：`/app/output/corrected/**.tex`（含必要 `.bib`/`.cls`/`.sty`）；
- 问题清单：`/app/output/fix_report.json`（改动 + 未解决项）与 `issues.json`；
- 构建记录：`/app/output/compile_report.json`（引擎/版本、命令、轮次、返回码、收敛、PDF、日志路径、错误分类）与 `result.json.build`；
- 若任务还要求写作/改稿结果：把正文交付物放 `/app/output`，并在 `result.json` 中补 `sources`（事实→来源映射）与 `change_records`（人工改动），**保留脚本生成的证据字段**。

---

## 5. `result.json` 契约

`latex_fix.py` 与 `latex_build.py` 写出下列字段；`latex_check.py` 的 `result.json` 用 `summary`/`compile`/`issues` 表达同一套证据，三者都保留 `case_id`、`sources`、`uncertainty`、`change_records`：

| 字段 | 含义 |
|-|-|
| `case_id` | 来自 `case.json`；缺失为 `null` |
| `status` | `latex_fix.py`：`fixed` / `fixed_with_unresolved` / `compile_failed` / `no_change` / `no_input` / `error`；`latex_check.py`：`ok` / `issues_found` / `no_input` / `error`；`latex_build.py`：`ok` / `compile_failed` / `unavailable` / `no_input` / `error` |
| `summary` | 文件数、改动数、按规则计数、未解决数、主文件、构建/复核状态 |
| `corrected_dir`、`corrected_files` | 修复后工程目录与改动的 `.tex` 列表（仅 `latex_fix.py`） |
| `deliverables` | 交付物清单（`corrected_tex` / `fix_report` / `diff` / `pdf_preview` / `build_log` / `compile_report`），均为绝对路径 |
| `build` | `status`（`ok`/`partial`/`failed`/`unavailable`/`skipped`）、`engine`、`engine_version`、`engine_chain`、`main_tex`、`workdir`、`build_dir`、`pdf`、`log`、`rounds_attempted`、`converged`、`bib_tool`、`log_summary`/`log_tail`、`records[]`、`errors[]`、`warnings[]`；同一对象同时以 `compile` 别名输出，便于按 `compile.status` 读取 |
| `compile_report` | `latex_build.py` 的详细报告文件名（`compile_report.json`）：`errors[]`、`error_lines[]`、`warnings[]`、`undef_refs`、`undef_cites`、`rerun_required` |
| `post_check` | 修复后复核：`status`、`issues_total`、`issues_by_category`、`issues[]`（仅 `latex_fix.py`） |
| `issues` | 未解决项（未定义引用/文献、歧义引用；`latex_build.py` 中为编译错误分类），每条含 `file`/`line`/`key`/`kind`/`message` |
| `sources` | 每个输入文件的 `role` + 绝对路径 + `sha256` |
| `uncertainty` | 材料不足、无法判定的引用、编译器缺失等逐条说明（字符串数组） |
| `change_records` | 逐条改动：`path`/`action`/`rule`/`line`/`before`/`after`/`reason`/`confidence`/`review_required`（`latex_build.py` 不改源码，恒为空数组） |
| `output_contract` | 来自 `case.json` 的原始契约对象；其声明的全部字段同时回填进 `result.json`（真实产物优先，缺失置 `null`） |
| `output_contract` 各字段 | 已真实产出的按契约填写；无法诚实填写的置 `null`，**不得伪造** |

`status` 语义：`fixed_with_unresolved` 表示“已修的部分已修好，剩余项需人工确认”，不是失败；
`compile_failed` 表示修复后仍编不过，`build.errors` / `compile_report.errors` 给出文件/行号/根因；
`unavailable` 表示环境无 TeX，未编译也未臆造编译结果。

---

## 6. 修复规则（只三类，可解释、有边界）

| rule | 触发 | 做法 | 置信度 | 风险控制 |
|-|-|-|-|-|
| `duplicate_label` | 同一 `\label{key}` 出现 ≥2 次 | 按路径+行号+偏移保留第一个，其余改为 `key-2`、`key-3`…（生成前检查不与现有标签冲突） | high | 只改 `\label` 的 key，不动正文 |
| `ref_sync` | `\ref`/`\eqref` 指向重复标签，且同文件内存在位于它之前、被重命名的定义 | 把该引用同步为“同文件内最近的前置定义”的新 key，与 LaTeX 解析顺序一致 | high | 跨文件、或引用之前没有定义时**不改**，记入 `manual_review`/`issues` |
| `align_rowbreak` | `align` 等多行公式环境中缺行分隔 `\\` | **仅当**当前行与下一行相邻非空、各恰好一个 `&`、当前行不以 `\\` 结尾、当前行不以 `& { ( + - =` 等续行符结尾时，在当前行行尾补 `\\` | high | 多列（多个 `&`）、行间有空行、行尾为续行符时**不补**；不改写公式内容 |
| `undefined_ref_cite_keep` | `\ref` 系列 / `\cite` 系列的 key 未定义 | **只记录不修改**，写入 `unresolved_references` / `unresolved_citations` | — | 不做模糊匹配、不猜作者意图、不编造文献条目 |

明确不做：不做模糊匹配、不改写正文措辞、不重排公式、不替换宏包、不自动补 `.bib` 条目、不删除作者内容、不“为了让日志闭嘴”而注释掉代码。

---

## 7. 构建与可复现（留证据）

`latex_build.py` 是权威构建入口：**`latexmk` 优先**（`latexmk -pdf -interaction=nonstopmode -file-line-error -halt-on-error`，一次调用内部多遍），**否则 `pdflatex` 多轮编译**（必要时在第 1 轮后插入 bibtex/biber；后备 xelatex/lualatex）。它把工程复制到 `/app/output/build_work/` 的可写副本编译，避免污染/只读问题，并把结果写入 `compile_report.json` 与 `result.json.build`/`compile`。

`result.json.build` 记录：

- `engine` + `engine_version`（`<engine> --version` 首行）、`engine_chain`、`main_tex`、`workdir`、`build_dir`；
- `records[]`：每轮 `step`/`command`/`returncode`/`exit_ok`/`converged`/`error_count`/`undef_refs`/`undef_cites`/`stderr_tail`；
- `bib_tool`（`bibtex`/`biber`/`null`）与是否运行：仅当 `.aux` 中出现 `\citation` / `\abx@aux@cite` 才运行，避免空引用时 bibtex 报错；
- `pdf`、`log` 绝对路径；`converged`、`rounds_attempted`；
- `errors[]`：每条 `location`（文件:行号）/`category`/`root_cause`/`suggestion`/`context`/`evidence`；`error_lines[]` 为“文件:行号 → 根因 → 修复建议”的易读汇总；
- `warnings[]`、`undef_refs[]`、`undef_cites[]`、`rerun_required`、`log_tail`。

建议在导言区加 `\listfiles`，并把最终 `.log` 与 PDF 一起留档，以便精确固定宏包/字体版本。

### 7.1 编译错误分类表（`latex_build.py`）

| 日志关键词（含英文原文） | category | 根因 | 修复建议 |
|-|-|-|-|
| `Undefined control sequence`（未定义控制序列） | `undefined_control_sequence` | 命令拼写错误、宏包未加载或宏定义缺失 | 检查 `l.N` 上下文命令拼写；补 `\usepackage`；自定义宏先定义后使用 |
| `Missing $ inserted` / `Display math should end with $$`（缺 `$`） | `missing_math_dollar` | 数学命令在数学模式外，或 `$`/`$$` 不配对 | 数学内容两侧补 `$...$` 或改用 `equation`/`align`；检查 `\frac`/`\sum`/上下标 |
| `Misplaced alignment tab character &` / `Extra alignment tab has been changed to \cr`（`&` 对齐） | `alignment_tab` | 表格/对齐环境中 `&` 或 `\\` 位置/数量错误 | 每行 `&` 数与列数一致；正文字面 `&` 写 `\&`；补/删 `\\` |
| `Missing \endcsname inserted` / `\begin{X} ... ended by \end{Y}`（缺 `\end`） | `missing_end` | `\begin`/`\end` 不配对，或命令参数缺 `}` | 核对环境开闭数量与顺序；补上漏写的 `}` |
| `File 'x.sty' not found` / File \`x.sty' not found（文件找不到） | `file_not_found` | 类/宏包/图片/文件缺失 | 确认路径与文件存在；把 `.cls/.sty/.bib` 放进工程目录或 TEXINPUTS |
| `Font ... not found`（字体缺失） | `font_not_found` | 字体缺失 | 安装字体或改用已安装字体设置 |
| `Runaway argument?` / `Paragraph ended before ... was complete` | `runaway_argument` | 参数扫描未在预期处结束（缺 `}` 或环境未闭合） | 检查前一命令参数是否漏 `}`；`\verb`/`\url` 分隔符成对 |
| `Environment ... undefined` | `environment_undefined` | 环境未定义 | 加载定义该环境的宏包/类；检查环境名拼写 |
| `Extra }, or forgotten` / `Missing } inserted` / `Too many }'s` | `brace_mismatch` | `{}` 不配对 | 逐对平衡检查 `{}` |
| `Double superscript` / `Double subscript` | `double_super_sub` | 上下标重复或缺花括号 | `x^a^b` 写 `x^{ab}` 或 `x^{a}{}^{b}` |
| `Illegal unit of measure` / `Missing number, treated as zero` | `illegal_unit` | 长度/数字参数格式错误 | 参数补合法数字与单位（pt/em/cm/`\linewidth`） |
| `There's no line here to end` | `no_line_to_end` | `\\` 用在不能断行处 | 删除多余 `\\` 或改 `\newline`/空行 |
| `Text line contains an invalid character` | `invalid_character` | 文本含 TeX 无法识别的字符（编码/非法 Unicode） | 确认源文件为 UTF-8；特殊字符替换为 LaTeX 命令或 `\inputenc` |
| `TeX capacity exceeded` | `capacity_exceeded` | 递归展开/参数过多/超长宏 | 检查宏递归；拆分超长表格或调整内存配置 |
| `Package ... Error:` / `Class ... Error:` | `package_class_error` | 宏包/类选项、参数或加载顺序不合法 | 按对应文档修正选项、参数或顺序 |
| 其他未命中 | `unknown_error` | 无法自动分类 | 结合紧邻行与 `l.N` 上下文人工判断；先修已分类错误再重编译 |

> 该表只用于“分类与给建议”，**不驱动自动改代码**；自动修复仍只限第 6 节的三类规则。

---

## 8. 异常处理

| 情况 | 表现 | 处置 |
|-|-|-|
| 无 TeX 引擎 | `build.status="unavailable"`（`latex_build` 与 `latex_fix` 一致） | 只交付静态修复 + 未解决问题清单；在 `uncertainty` 说明“未编译、未伪造 PDF/日志” |
| `latex_build` 找不到主文件 | `status="compile_failed"`，`build.reason` 说明 | 检查 `.tex` 是否含 `\documentclass`；把主文件与 `\input`/`\include` 子文件一并放入工程目录 |
| `latex_build` 目录只读/不可写 | 自动复制到 `/app/output/build_work/` 编译 | 源码目录保持原样；`build.workdir`/`build_dir` 指向可写副本，`sources` 仍指向原始文件 |
| 缺宏包/字体/类文件 | 日志 `File ... not found`、`Font ... not found` → `file_not_found`/`font_not_found` | 记录缺失项到 `uncertainty`；环境允许则安装，否则标注“需人工确认”，不得伪装成功 |
| 报错级联 | 第一条错误后大量 `!` | 只修 `compile_report.errors[0]` 对应的根因，重编译再看；`-halt-on-error` 已保证不在错误态继续 |
| 编译超时（>300s/轮） | `returncode=-999` | 降低 `--max-rounds`，或先交付静态修复并说明 |
| 工程文件 >25MB 或二进制图 | 复制被跳过 | `build.copied_files` 少于 `sources` 数或 `fix_report.summary.files_copied` 可见；`uncertainty` 说明可能缺图 |
| 编码异常 | 非 UTF-8 `.tex` | `read_text` 依次尝试 utf-8-sig/utf-8/latin-1；写回统一 UTF-8（保留原换行符） |
| 只读输入目录 | 写入失败 | 所有写操作只发生在 `/app/output`；输入目录只读不影响流程 |
| 脚本自身异常 | `status="error"` | `result.json` 仍写出 `case_id`/`uncertainty`/`change_records`，并打印 stderr；`compile_report.json` 也写 `status="error"` |
| 静态分析误报 | `detector="tex_static"`, `confidence="heuristic"` | 以 `detector="log"` 为准；无 `.log` 时只作线索写入 `uncertainty` |
| 日志无 `-file-line-error` 行号 | 错误只有 `! ...` + `l.N` | `latex_build` 用 `l.N` 作为行号、回溯最近打开的 `.tex` 作为文件；`file` 未知时标 `unknown` 并保留 `evidence` |

---

## 9. 最小调用示例

平台内（`/input` → `/app/output`）：

```bash
python /skills/weekly-skill/scripts/latex_check.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output

python /skills/weekly-skill/scripts/latex_fix.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output --no-compile

python /skills/weekly-skill/scripts/latex_build.py \
  --project-dir /app/output/corrected \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

指定工程目录 + 不编译（本地复现示例，无 TeX 时 `latex_build` 诚实输出 `unavailable`）：

```bash
python scripts/latex_check.py --project-dir examples/sample \
  --input-dir examples/sample --work-dir examples/sample \
  --output-dir /tmp/out_check

python scripts/latex_fix.py --project-dir examples/sample_fix \
  --input-dir examples/sample_fix --work-dir examples/sample_fix \
  --output-dir /tmp/out_fix --no-compile

python scripts/latex_build.py --project-dir /tmp/out_fix/corrected \
  --input-dir examples/sample_fix --work-dir examples/sample_fix \
  --output-dir /tmp/out_build
```

示意输出（**示例，非正式案例结果**）：

```json
{"status": "fixed_with_unresolved", "changes": 3,
 "unresolved_refs": 2, "unresolved_cites": 1, "build": "skipped"}
```

`latex_build.py` 示意输出（**示例，非正式案例结果**）：

```json
{"status": "compile_failed", "build": "failed", "error_count": 1,
 "converged": false}
```

示意 `compile_report.error_lines`（**示例**）：

```json
["main.tex:12 → 命令未定义：拼写错误、所需宏包未加载或宏定义缺失 → 检查 l.N 上下文中的命令拼写；确认已 \\usepackage 定义该命令的宏包"]
```

完整示意输入/输出与逐条改动见 `examples/README.md`；可运行样例见 `examples/sample/`（检查）与 `examples/sample_fix/`（检查+修复）。本地自检可运行：

```bash
python scripts/selftest.py
```

---

## 10. 自查清单（交付前逐项打勾）

- [ ] `result.json` 含 `case_id` 与 `output_contract` 全部字段（无内容则 `null`，不是编造）
- [ ] `corrected/` 下 `.tex` 可直接编译，且 `changes.diff` 与 `fix_report.json` 一致
- [ ] `issues` 为空，或每条都有 `file`/`line`/`key`/原因
- [ ] `build.records` 有引擎版本、命令、轮次、返回码；`build.status` 与实际一致（无编译器时是 `unavailable`）
- [ ] `compile_report.json` 的 `errors[]` 每条都有 `location`/`category`/`root_cause`/`suggestion`；`error_lines` 可逐条复核
- [ ] `uncertainty` 覆盖：无法判定的引用、未解决引用、缺依赖、材料缺口
- [ ] 没有把 PDF/截图/片段当源码交，也没有伪造编译成功
- [ ] 没有做模糊匹配式的“可能修复”；不能确定的项都在 `issues`/`unresolved` 中如实记录

---

## 11. 资源、限制与维护

- `scripts/latex_check.py`：静态诊断器（undefined / multiply-defined / rerun，不编译、不模糊匹配）；`scripts/latex_fix.py`：保守修复器（三类确定性修复 + 内建多轮构建）；`scripts/latex_build.py`：多轮编译确认收敛 + 常见错误分类（`latexmk` 优先，否则 `pdflatex`，不修改源码）。均为纯 Python3 标准库，`--help` 查看参数。
- `scripts/selftest.py`：离线自检，验证 `latex_check.py` 与 `latex_fix.py` 在示例工程上跑通（`latex_build.py` 在无 TeX 环境下应诚实输出 `unavailable`，可在有 TeX 环境另行跑通）。
- `examples/sample/`：故意植入问题的演示工程（只检查）；`examples/sample_fix/`：含重复标签、未定义引用、未定义文献、align 缺 `\\`，用于验证“只修可确定项、保留不可判定项”的闭环。**均为示例，非正式案例结果。**
- 已知限制：静态分析不展开宏、不解析 `\input` 的外部绝对路径、不处理 `verbatim` 内文本；跨文件重复标签的 `\ref` 语义不做猜测；未定义 `\ref`/`\cite` 一律只记录不修改。`latex_build.py` 的错误分类是启发式分类（不驱动自动改码），复杂/级联错误仍需人工核对 `evidence`。
- 版本：`latex_fix.py 2.0.0` / `latex_check.py 2.0.0` / `latex_build.py 1.0.0`；修改脚本后请同步更新本节版本号与 `examples/README.md` 的示意输出。
