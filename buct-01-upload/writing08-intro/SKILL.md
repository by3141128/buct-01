---
name: evidence-linked-introduction
description: 基于给定科研材料撰写引言与相关工作，建立“论断—引用—研究空白—贡献证据”闭环。用于写引言、整理相关工作、补引用、推导研究空白和核对贡献；按问题或方法路线分组比较，而非逐篇摘要拼接。
---

# 证据绑定的引言与相关工作写作

## 目标与边界

只聚焦一个问题：**让成稿中的论断、研究空白和贡献都能回到实际材料**。成稿固定包含研究背景、相关工作、研究空白、贡献四部分；脚本只机械排版，不会替作者补写事实。

适用于有事实底稿、论文正文、笔记或文献原文的中英文写作。引用统一为 `[Rn]`；未知期刊样式不得臆造。没有材料支持的字段保持为空或明确降级，不联网“补齐”，不把领域常识写成材料事实。

## 输入与输出

运行安装路径为 `/skills/weekly-skill`，实际输入为 `/input/case.json` 与 `/input/task.md`（若平台将 `task.md` 放在其他已提供路径，以实际文件为准）。先读实际论文和附件，不依据文件名或领域标签猜内容。

最终产物写入 `/app/output`：

- `manuscript.md`：四部分完整、可编辑的引言与相关工作，论断带 `[Rn]`；
- `draft.json`：唯一内容源，保存正文、论断、引用、空白推导和贡献证据；
- `evidence_map.md`：claim→citation/source、gap→derivation、contribution→evidence；
- `audit.json`：独立机械审计结果；
- `result.json`：`case_id/status/sources/uncertainty/change_records`，并始终保留 `output_contract`。

`result.json` 必须保留案例 `output_contract` 的全部原字段。能对应实际产物的字段由脚本填入；无法识别的空字段须由 Agent 按题意补齐或保留为空并将状态降为 `partial`，不得编造值。

## 固定闭环（顺序不可颠倒）

### 1. 先建证据/引用表

在 `/app/work/evidence_table.md` 建表，再开始写稿。每条文献至少记录：

| 字段 | 要求 |
|---|---|
| `id` | `R1`、`R2`……，全稿唯一 |
| `authors/year/title/source` | 从实际文献复制；`source` 为期刊、会议或真实来源 |
| `doi` | 仅在材料明确给出时填写，否则留空 |
| `locator` | 实际文件名 + 页码/章节/段落/表图，可独立打开复核 |
| `group` | 问题设定、方法路线、数据或评价维度；相关工作不能按年份流水账 |
| `supported_fact` | 该文献实际支持的结论、适用条件和局限，不扩大到未报告范围 |
| `status` | 对照原文核实后填 `verified`；否则填 `unverified` 或 `metadata_unverified` |

另建本文证据清单：方法章节、图、表、实验及其材料定位。论断的 `source_locator` 要精确到支持该论断的位置；多篇引用分别写清定位。

### 2. 写 `/app/output/draft.json`

先写结构化论断，再写连接性文字。研究背景从具体问题、技术约束和现有证据切入；相关工作按 `group` 分组，并在同一维度比较取舍。每个空白必须由 `derived_from` 和 `rationale` 推出；每条贡献必须对应本文真实方法、图表或实验，不使用无证据的“首次/颠覆/全面优于”。

`sections` 用于连接性正文；事实性内容优先放入 `claims`，否则无法逐条进入证据表。默认 `auto` 模式下结构化条目优先，若同时需要 `sections` 文本，渲染时显式加 `--section-source both`。

最小结构如下（字段值仅为接口说明，不可照抄为科学内容）：

```json
{
  "case_id": "实际案例ID",
  "language": "zh",
  "sections": {"background": "", "related_work": "", "research_gap": "", "contributions": ""},
  "references": [{
    "id": "R1", "authors": "实际作者", "year": "实际年份", "title": "实际题名",
    "source": "实际来源", "doi": "", "locator": "实际文件/页码",
    "group": "实际方法路线", "status": "verified"
  }],
  "claims": [
    {"id": "C1", "section": "background", "text": "有来源的背景论断",
     "citation_ids": ["R1"], "source_locator": "R1: 实际文件 p.2", "status": "supported"},
    {"id": "C2", "section": "related_work", "group": "实际方法路线", "text": "同维度比较论断",
     "citation_ids": ["R1"], "source_locator": "R1: 实际文件 §3", "status": "supported"}
  ],
  "gaps": [{"text": "由上述限制推出的空白", "derived_from": ["R1"],
            "rationale": "共同限制、未覆盖场景或冲突结论及其与本文的关系"}],
  "contributions": [{"text": "可核对的贡献", "evidence_locator": "本文实际章节/图/表/实验"}]
}
```

缺顶层字段、四部分键、引用元数据、论断引用/定位、空白推导或贡献证据时，渲染器默认报错且不写文件。引用 ID 必须是 `R1/R2/...`；正文手写 `[Rn]` 也必须出现在该论断的 `citation_ids` 中。

### 3. 用渲染器成稿

```bash
python /skills/weekly-skill/scripts/render_intro.py \
  --draft /app/output/draft.json \
  --case /input/case.json \
  --outdir /app/output
```

不要在渲染后直接手改正文来“修复”内容；应修改 `draft.json` 后重跑，避免正文与证据表漂移。确需展示贡献证据时加 `--inline-evidence`。

### 4. 引用交叉检查与独立审计

```bash
python /skills/weekly-skill/scripts/citation_check.py \
  --manuscript /app/output/manuscript.md --draft /app/output/draft.json \
  --evidence-map /app/output/evidence_map.md --case /input/case.json \
  --outdir /app/output
python /skills/weekly-skill/scripts/audit_intro.py \
  --draft /app/output/draft.json \
  --case /input/case.json \
  --outdir /app/output
```

`citation_check.py` 交叉检查正文 `[Rn]`、draft 引用表、evidence_map 与贡献证据，输出 `citation_report.json`；`audit_intro.py` 检查四部分、引用元数据、空白推导、贡献证据、正文标题和 `result.json/output_contract`。任一失败都把 `result.json` 降为 `partial` 并留下修改记录；结构通过不代表科学质量已经证明。

### 5. 修复并重复

读取 `citation_report.json` 与 `audit.json` 的失败项，回到证据表和 `draft.json` 修复，再依次运行渲染器、引用检查与审计器，直至通过。若材料本身无法支持修复，保留 `partial`，在 `uncertainty` 写明缺口、影响范围和人工确认项；不得为追求 `passed/ok` 删除必要免责声明或编造证据。

## 异常处理

- **文献不足/文献库为空**：缩小背景与相关工作范围，标“覆盖不完整”；默认严格渲染会报错。确需保留草稿时用 `--allow-partial`，状态为 `partial`，不能用无引用段落伪装完整综述。
- **引用缺失或悬空**：补入真实 `references` 与原文 `locator`，或删除该引用及由它支撑的事实；不得保留 `[R?]`。查不到原文的条目标 `unverified`，不得作为关键研究空白的依据。
- **贡献无证据**：优先补本文方法/图表/实验的真实定位；没有证据就删除该条。若全部贡献均无证据，用 `--allow-partial` 输出明确占位和 `partial`，不得虚构提升数字或适用范围。
- **材料冲突**：并列呈现各方结论与定位，相关论断标 `conflicting`，不擅自裁决。
- **作者推论**：标 `inference` 或 `author_judgment`，正文显示“作者判断”，并写入 `uncertainty`。
- **目标格式或语言不明**：保持 `[Rn]` 和完整元数据，在 `uncertainty` 记录未套用特定期刊样式；语言只支持 `zh/en`。
- **运行失败**：区分输入缺失、JSON/UTF-8 解析失败、字段校验失败与材料不足。保存已有诚实产物，说明失败步骤，不声称审计已通过。

## 退出码与自查

`render_intro.py`：`0=ok`，`1=已写出 partial`，`2=输入无效且未写出新稿件`。`audit_intro.py`：`0=passed`，`1=failed`，`2=输入读取失败`。非零退出不能只凭终端摘要判断，应打开 `result.json` 与 `audit.json`。

最终人工自查：逐条打开引用定位核对转述；检查每组是否采用同一比较维度；检查空白是否由已核文献推出且贡献确实回应空白；检查数字、图表、作者、年份、题名、来源和 DOI 是否原样可查。

## 依赖与示例

仅 Python 3 标准库，无网络、第三方包或个人文件依赖。`examples/` 展示完整调用及示意输出；其中所有文献、事实和定位均为**合成接口示例**，不是正式案例答案，也不代表真实运行分数。
