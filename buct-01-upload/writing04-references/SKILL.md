---
name: reference-dedup-consistency-gbt7714
description: >
  中文技能：聚焦参考文献与引用管理，按固定闭环“文献去重归并 → 正文/文末列表一致性检查 →
  GB/T 7714—2015 字段/格式规范 → 编号重排与文末列表同步”产出可继续编辑的成品。
  当任务涉及文献去重、引用编号更新、正文—参考文献一致性检查、GB/T 7714 格式转换、
  编号重排或文献字段缺失/真实性核验时触发本技能。
---

# 参考文献与引用管理 Skill：去重 → 规范 → 重编号 → 一致性

## 1. 用途与聚焦方向

本 Skill 面向“参考文献与引用管理”这一高频科研写作任务，用**固定闭环**稳定产出
“编号连续、列表同步、来源可回溯”的成品：

> `refs_check.py`（去重/一致性，中间产物） → `refs_renumber.py`（重编号，最终产物） → Agent 复核

聚焦四个可稳定复现的核心问题：

1. **收得净（文献去重归并）**：同一文献因中英文题名、预印本与正式版、不同数据库导出字段差异
   而重复出现时，按 DOI 或规范化题名归并成一条，并给出可解释的合并依据，避免误合并同名文献。
2. **编得顺（正文—文末列表一致性 + 编号重排）**：检查正文 `[n]` 编号是否连续、是否与文末列表一一对应；
   去重后把正文 `[n]` 标记按合并后列表重排，并同步更新文末文献列表序号、合并重复条目。
3. **格式与字段（GB/T 7714—2015）**：检查卷/期/页/DOI/文献类型等关键字段是否缺失，用已有字段
   试排 GB/T 7714—2015 顺序编码制样式，缺什么就明确标注什么。
4. **对得上（来源核验）**：不联网、不臆造字段值；对可核验性做诚实分层（DOI 可定位性、字段冲突、
   无法判断的歧义），把需要人工确认或证据不足之处写入 `uncertainty`。

同时辅助：

5. **挂得对（引用插入定位）**：记录每处 `[n]` 的行号与上下文片段，供 Agent 逐句判断引用是否落在
   真正需要来源支撑的论断位置，而不是段落末尾或图表注附近。

## 2. 触发条件

出现下列任一情况时触发本 Skill：

- 需要对参考文献库去重、归并重复条目，或说明合并依据；
- 需要检查/更新正文 `[n]` 编号的连续性、与文末列表的对应关系；
- 需要按合并后的文献表重排正文引用编号并同步文末列表序号；
- 需要把文献格式转换为 GB/T 7714—2015（或核对卷/期/页/DOI/文献类型等字段）；
- 需要核验引用与来源、检查条目真实性或元数据冲突；
- 输入中出现 `refs.json` + `manuscript.md`（或 case.json 内联等价物），任务要求产出
  `references.merged.json` / `references.final.json` / `manuscript.final.md` /
  `renumber_report.json` / `result.json`。

## 3. 适用与限制

- 只处理 UTF-8 文本；不处理 PDF/Office 二进制，PDF 需先用平台 PDF 工具抽取为文本。
- 两个脚本均为纯 Python3 标准库（`json/re/unicodedata/argparse/shutil` 等），**不联网**，
  不调用任何外部服务。
- 去重只基于“已有字段”比较，**不生成、不补造** DOI、卷期页、题名或作者等文献值。
- 重编号**不改动正文正文文字**：只改正文中的 `[n]` 编号标记与文末文献列表的序号/顺序；
  文末条目文本优先保留原稿文字，仅在原稿列表缺失该条目时按已有字段补齐，绝不新增材料外事实。
- 中英文题名“跨语言等价”（如中文题名与其英译题名）无法仅靠字符归一化判定；由 Agent 在
  步骤 1 中显式提供 `dedup_key` 等价键后，脚本按等价键归并，并在 change_records 中记录。
- 结果中的 `formatted_gbt7714` 是“用已有字段试排”，不是权威排版；缺失部分以占位符或
  `format_notes` 标明，需人工复核。
- 文末参考文献节之后如有附录正文或图表注，编号同步需 Agent 在复核步骤单独处理（脚本默认
  参考文献节为文末最后一部分）。

## 4. 输入输出

### 4.1 运行时输入（平台固定）

- `/input/case.json`：案例输入，可能内联 `references` 与 `manuscript`，或指向材料文件路径；
  可能包含 `case_id` 与 `output_contract`。
- `/input/task.md`：任务说明。
- 材料文件：`refs.json`（条目数组）与 `manuscript.md`（正文，用 `[n]` 编号引用），
  或 case.json 中的内联等价物。

### 4.2 refs.json 条目字段

字段含 `id / authors / year / title / source / volume / issue / pages / doi / type` 等，
**允许缺失**。脚本兼容常见中英文别名（如 `作者`、`刊名`、`卷`、`期`、`页`、`文献类型`、
`DOI`、`journal`、`booktitle` 等）。可选字段 `dedup_key` 用于 Agent 显式声明两条目等价
（如中英文题名对应、预印本与正式版对应）。

### 4.3 manuscript.md 正文引用

支持 `[1]`、`[1,2]`、`[1-3]`、`[1，2]`、`[1, 2-4]`、`[1 2 3]` 等编号引用；自动跳过
Markdown 链接 `[1](url)`、行内代码与围栏代码块。

### 4.4 脚本与产物

脚本安装路径：`/skills/weekly-skill/scripts/`。

| 脚本 | 职责 | 输出 |
|-|-|-|
| `refs_check.py` | 去重归并 + 正文—文末列表一致性 + GB/T 7714 字段检查（**中间产物**） | `references.merged.json`、`consistency_report.json`、`result.json` |
| `refs_renumber.py` | 按合并列表重排正文 `[n]` 编号并更新文末列表序号（**最终产物**） | `manuscript.final.md`、`references.final.json`、`renumber_report.json`、`result.json` |
| `refs_format.py` | 依据已有字段试排 GB/T 7714 条目并核对未引用/字段缺失（**可编辑成品**） | `references.formatted.md`、`format_report.json`、`result.json` |

`references.merged.json` 每条含 `new_number / id / merged_ids / original_numbers / dedup_basis /
dedup_confidence / fields / missing_fields / formatted_gbt7714 / format_notes`。

`references.final.json` 是与 `manuscript.final.md` 一致的最终文献表，每条含 `final_number`
（1..N）及上述溯源字段。

`result.json` 必须包含 case.json `output_contract` 的**全部字段**、显式 `output_contract` 字段
与 `case_id`，并含 `status / sources / uncertainty / change_records / summary / outputs`。

### 4.5 工作目录与产物目录

- 中间产物目录：`/app/work`（本闭环约定 refs_check 写这里，供 renumber 读取；
  调用时需显式 `--outdir /app/work`，避免与 renumber 的最终 `result.json` 互相覆盖）。
- 最终结果与可编辑产物：`/app/output`（必须含 `result.json`；`manuscript.final.md`、
  `references.final.json`、`renumber_report.json` 及去重/一致性中间证据也放这里）。

## 5. 固定闭环工作流程

### 步骤 0：读取实际文件，不猜测内容

- 读取 `/input/case.json`、`/input/task.md`，定位 `refs.json` 与 `manuscript.md`
  （或从 case.json 内联字段解析）。**以实际文件为准，不依据标签脑补数据。**
- 若材料为 PDF，先用平台 PDF/OCR 工具抽取文本，再整理为 `refs.json` 与 `manuscript.md`。

### 步骤 1：去重与一致性检查（`refs_check.py`，产出中间证据）

运行脚本，把中间产物写到 `/app/work`：

```bash
python /skills/weekly-skill/scripts/refs_check.py \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/work
```

归并判据按优先级：**DOI 一致**（高置信）→ **`dedup_key` 一致**（中置信）→
**规范化题名一致**（第一作者不同则不自动归并；年份不同则置信降为 `uncertain`）。
同时检查编号连续性/越界/未引用条目，输出 `renumbering_suggestion`（原始编号 → 新编号）。

Agent 据此复核：
- 逐句核对引用是否支撑当前论断句（挂得对）；
- 对中英文题名对应、预印本与正式版对应等跨语言等价关系，在 refs 条目上显式写
  `dedup_key` 后重跑，不得虚构文献字段。

### 步骤 2：重编号（`refs_renumber.py`，产出最终成品）

运行脚本，把最终成品写到 `/app/output`：

```bash
python /skills/weekly-skill/scripts/refs_renumber.py \
  --merged /app/work/references.merged.json \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/output
```

脚本完成三件事：正文 `[n]` 标记按合并列表重排；文末文献列表按合并列表重排、合并重复条目并
更新序号（原稿列表缺失的合并条目按已有字段补齐）；输出成品与逐条改动记录。
**正文正文文字一字不改**（脚本自带 `body_text_unchanged_except_markers` 自检）。

### 步骤 3：复核（Agent 终检，闭环收口）

- 用 `renumber_report.json` 逐条核对正文改动与文末列表改动；
- 检查编号连续、上标/引用样式一致、交叉引用与图表注同步；
- 运行格式与编号核对：
  ```bash
  python /skills/weekly-skill/scripts/refs_format.py \
    --refs /app/output/references.final.json \
    --manuscript /app/output/manuscript.final.md \
    --case /input/case.json --outdir /app/output
  ```
  `format_report.json` 列出未引用编号与卷/期/页/DOI 等缺失字段；`references.formatted.md` 是依据已有字段的 GB/T 7714 试排稿，缺字段处显式占位，不得补造；
- 把 `uncertainty` 中所有待人工确认项写明处置（保留、补引、删除或标“待确认”），
  不得把“已核实”结论套在未核验条目上。

### 步骤 4：交付

- `/app/output` 必须含 `result.json`（含 `output_contract` 全部字段 + `case_id`）、
  `manuscript.final.md`、`references.final.json`、`renumber_report.json`，
  以及 `references.merged.json` / `consistency_report.json`（去重与一致性中间证据）。
- 若部分失败，仍输出 `result.json` 并写明 `status`（`ok / partial / error`）、限制与缺口。

## 6. 异常处理

| 异常 | 识别方式 | 处置 |
|-|-|-|
| refs.json 缺失/损坏/不是数组 | `refs_check.py` 返回 `status=error` | 不补造条目；`result.json` 记录 `input_error`，交由上层补料 |
| manuscript.md 缺失 | 同上 | 同上 |
| `references.merged.json` 缺失 | `refs_renumber.py` 返回 `status=error` | 提示先运行 refs_check.py 完成去重 |
| `references.merged.json` 结构无效/顶层非对象/缺 references | `load_merged` 返回错误 | `status=error`，不猜测内容 |
| `new_number` 非法/重复 | `merged_data_warning` | 回退/保留首个映射并记录，继续执行 |
| 字段缺失（卷/期/页/DOI/类型） | `missing_fields` 非空 | 列出缺失字段；不臆造，等待人工补充或归并补齐 |
| DOI 冲突（同 DOI 不同题名/作者） | `field_conflict`、归并记录 | 保留主条目值，记录冲突，标注需人工复核 |
| 条目歧义（同题名不同第一作者） | `possible_distinct_work_same_title` | 不自动归并，进入 uncertainty |
| 年份不同（疑似预印本/正式版） | `title_match_year_conflict` | 归并但置信 `uncertain`，需人工确认 |
| 正文编号缺口/越界/未引用条目 | `gaps / out_of_range / uncited_entries` | refs_check 报告；renumber 按合并列表重排 |
| 正文引用编号无法映射到合并列表 | `unmapped_citation` | 原样保留该标记，进入 uncertainty，人工处理 |
| 未检测到文末参考文献节 | `reference_section_not_detected` | 仅重排正文编号；文末列表不动，进入 uncertainty |
| 文末列表有条目无法映射到合并列表 | `unmapped_list_entry` | 原样保留在列表末尾，进入 uncertainty，人工处理 |
| 原稿列表缺少合并列表中的条目 | `list_entry_added_from_merged` | 按已有字段补齐列表项（不新增事实），进入 uncertainty |
| 去重后同属一条的多个列表条目 | `remove_duplicate_list_entry` | 保留主条目文字，合并为一条并记录被删条目文字 |
| 无法解析的引用标记 | `malformed_citation`（refs_check） | 报告行号与原文片段，人工修正 |
| 无 `[n]` 引用 | `no_citations_found`（refs_check） | 说明无法做一致性检查，仍需人工判断 |
| 中英文题名跨语言等价无法自动判定 | 题名字符不同且无 DOI/dedup_key | 由 Agent 提供 `dedup_key` 或标记为待确认 |
| JSON 损坏/文件编码非 UTF-8 | 读取异常 | `status=error`，提示检查文件，不猜测内容 |

## 7. 最小调用示例

```bash
# 平台运行时：/skills/weekly-skill 已安装本 Skill
# 1) 去重 + 一致性（中间产物写 /app/work）
python /skills/weekly-skill/scripts/refs_check.py \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/work

# 2) 重编号 + 文末列表同步（最终成品写 /app/output）
python /skills/weekly-skill/scripts/refs_renumber.py \
  --merged /app/work/references.merged.json \
  --case /input/case.json \
  --workdir /app/work \
  --outdir /app/output

# 本地最小调用（显式指定输入）
python scripts/refs_check.py \
  --refs examples/refs.json \
  --manuscript examples/manuscript.md \
  --outdir _tmp_check

python scripts/refs_renumber.py \
  --merged _tmp_check/references.merged.json \
  --manuscript examples/manuscript.md \
  --outdir _tmp_final
```

示意输出（步骤 1 三文件 + 步骤 2 四文件）：`references.merged.json`、`consistency_report.json`、
`manuscript.final.md`、`references.final.json`、`renumber_report.json`、`result.json`。
完整可运行示例与示意结果见 `examples/README.md`（已标注“示例，非正式案例结果”）。

## 8. 资源与依赖

- 依赖：Python 3（仅标准库，无第三方包，无网络）。
- 版本：`scripts/refs_check.py` v1.0.0、`scripts/refs_renumber.py` v1.0.0。
- 资源约束：Skill 全部 UTF-8 文本文件 ≤ 50 个，单个 ≤ 500KB，总量 ≤ 2MB，禁止符号链接。
- 本 Skill 不提交预制答案、不伪造文献条目、不虚构 benchmark 分数。
