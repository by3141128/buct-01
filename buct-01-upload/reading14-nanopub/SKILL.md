---
name: nanopub-assertion-binding
description: "面向科研论文的 Nanopublication 结构化 Skill，聚焦“断言拆解 + 最小证据绑定 + 来源可追溯 + 机器可读导出”。把论文结论拆成若干条可独立判断真假的断言、为每条断言绑定最小充分证据片段与原文位置、补齐论文/作者/年份/版本/DOI 来源元数据，并走完“拆断言 → 绑定最小证据 → nanopub.json → nano_check.py → nano_export.py”闭环，输出 nanopub.json / validation.json / manifest.json / nanopub.trig / result.json。触发场景包括“把论文段落拆成断言”“给结论找原文证据并给出位置”“构建可机器读取的科研知识单元”“Nanopublication 生成与校验”。"
---

# Nanopublication：断言拆解 + 最小证据绑定 + 来源可追溯 + 机器可读导出

本 Skill 只突破一个明确问题：**把论文关键结论变成一组“可独立判断真假、逐条可回到原文”的机器可读断言**，并附带真实来源与证据位置。不做自动问答、不做关系抽取之外的语义推断、不生成任何科学数据。

## 1. 目标与边界

- 拆得细：一段结论拆成若干条各自可判断真假的断言，不把整段话塞进一个字段。
- 对得上：每条断言绑定真正支撑它的最小充分证据片段，并给出原文位置（页码/段落/图表/字段）。
- 追得回：断言、证据、论文、作者、年份、版本、DOI 之间的链路完整，他人能据此回到原文。
- 读得懂：输出符合字段契约、可被下游程序直接解析的 JSON、TriG 草案与 manifest 统计。

明确不做：不补造缺失数据；不把“未报告/无法判断”写成事实；不用示例内容冒充正式案例结果；不生成假的 DOI、作者或年份；导出脚本只序列化 `nanopub.json` 里已有的内容，不新增断言或证据。

## 2. 触发条件

当任务包含以下任一关键词或意图时，使用本 Skill：

- Nanopublication、断言拆解、证据绑定、来源追溯、知识单元、结构化导出；
- “把论文结论拆成一条条断言”“为每条断言找原文证据并给出位置”“输出机器可读结构”；
- “区分直接证据与间接推论”“检测断言过宽/证据不足/来源缺失”；
- 输入材料是论文 PDF 或文本，需要产出可复核的 assertion/evidence/source 结构。

## 3. 输入与输出

运行时固定路径（评测平台）：

- 输入：`/input/case.json`（含 `case_id`、`output_contract` 与材料/问题说明）、`/input/task.md`、案例实际提供的论文材料（PDF 或文本）。
- 中间工作目录：`/app/work`（在此生成 `nanopub.json`）。
- 最终输出目录：`/app/output`，至少包含：
  - `result.json`：`case_id`、`status`、`sources`、`uncertainty`、`change_records`、`assertions`、`quality_warnings`、`validation`、`manifest`、`artifacts`，以及 `output_contract` 要求的全部字段（未填充字段诚实置 `null` 并记入 `output_contract_missing`）；
  - `validation.json`：`nano_check.py` 的机械校验结果（`status/errors/warnings/assertion_count/evidence_count/source_count`）；
  - `manifest.json`：`nano_export.py` 的统计（断言数、证据数、来源数、字段覆盖率）；
  - `nanopub.trig`：机器可读简化 RDF/TriG 草案；
  - 可选 `nanopub.md`：人类可读复核稿，逐条列出断言、证据、定位与来源。

脚本位于 `/skills/weekly-skill/scripts/`（均纯 Python3 标准库，无第三方依赖）：

- `nano_check.py`：只做字段契约与质量校验，写 `validation.json`；
- `nanopub_semantics.py`：只做断言粒度、最小证据与来源可回查的语义审计，写 `semantics_report.json` 并合并 `result.json`；
- `nano_export.py`：只做导出，读 `nanopub.json`（与可选 `validation.json`），写 `nanopub.trig`、`manifest.json`、`result.json`。

## 4. 字段字典

### 4.1 断言与来源（写入 nanopub.json）

| 字段 | 类型 | 必需 | 含义与约束 |
|---|---|---|---|
| `id` | string | 是 | 断言标识符，全文唯一、非空，形如 `np-<paper>-<序号>` |
| `text` | string | 是 | 断言的自然语言表述；**一条 text 只表达一个可独立判断真假的命题**，保留条件与限定范围 |
| `subject` | string | 是 | 主体：被陈述的对象（化合物/方法/现象/系统等），非空 |
| `relation` | string | 是 | 关系：主体到客体的受控关系，非空；优先用受控词表（见 §6） |
| `object` | string | 是 | 客体/属性值：关系指向的值或实体，非空 |
| `condition` | string | 否 | 条件与限定范围（温度、浓度、样本、前提等），未写则视为无额外条件 |
| `confidence` | string | 是 | 置信度，受控取值：`high` / `medium` / `low` / `unknown` |
| `confidence_basis` | string | 是 | 置信度依据，推荐：`direct_quote` / `figure_data` / `table_data` / `author_statement` / `statistical_result` / `reported_value` / `inferred` / `expert_judgment` / `other` |
| `evidence` | array | 是 | 证据数组，非空；**每条证据是最小充分片段**，不是整段摘录 |
| `evidence[].quote` | string | 是 | 证据片段：支撑该断言的原文最小引用，非空 |
| `evidence[].locator` | string | 是 | 证据位置：页码/段落/图表/字段/公式定位，非空，可回到原文 |
| `evidence[].kind` | string | 否 | `direct`（直接证据）或 `inferred`（间接推论），缺省按 `direct` |
| `source` | object | 是 | 来源元数据 |
| `source.paper` | string | 是 | 论文标题/标识，非空 |
| `source.authors` | array | 是 | 作者列表，非空字符串数组 |
| `source.year` | number/string | 是 | 发表年份 |
| `source.version` | string | 否 | 版本（arXiv 版本、预印本版本等），缺失会告警 |
| `source.doi` | string | 否 | DOI，缺失会告警（影响去重与回溯） |
| `uncertainty` | array | 否 | 不确定项/未报告项说明，字符串数组 |
| `change_records` | array | 否 | 变更记录：`{at, by, action, detail}` |
| `additional_sources` | array | 否 | 补充来源（补充材料/数据源等），元素结构同 `source` |

核心原则：

- **每条断言可独立判断真假**：`text` 只含一个可验证命题；出现“并且/而且/此外/一方面/另一方面/furthermore/moreover/in addition”等并列或递进标记时，通常应继续拆分。
- **证据为最小充分片段**：`quote` 只保留足以支撑该断言的原文最小引用，不整段粘贴；`locator` 必须能回到原文。
- 案例要求的具体答案字段（如 `answer`、`summary`、`translation`）作为 `nanopub.json` 的**额外顶层字段**写入，`nano_export.py` 会透传到 `result.json` 顶层，用于满足 `output_contract`。

### 4.2 导出产物（nano_export.py 生成）

`manifest.json`（字段覆盖率统计，诚实计数，不补造）：

| 字段 | 含义 |
|---|---|
| `generated_at` | 生成时间（UTC ISO8601） |
| `case_id` | 案例标识 |
| `assertion_count` | 断言数 |
| `evidence_count` | 证据条目数（所有断言下 evidence 内的对象总数） |
| `source_count` | 来源数（`source` + `additional_sources`） |
| `field_coverage.assertion` | 断言字段 `id/text/subject/relation/object/condition/confidence/confidence_basis/evidence` 的填充率 |
| `field_coverage.evidence` | 证据字段 `quote/locator/kind` 的填充率 |
| `field_coverage.source` | 来源字段 `paper/authors/year/version/doi` 的填充率 |
| `field_coverage.overall_ratio` | 全部字段槽位的整体填充率 |

每条字段覆盖率项为 `{filled, total, ratio}`；`total=0` 时 `ratio=0.0`（无数据）。

`result.json` 顶层契约：

| 字段 | 含义 |
|---|---|
| `case_id` | 案例标识，非空 |
| `status` | `ok` / `partial` / `failed`（定义见 §8 与 §9） |
| `sources` | 扁平来源数组（`source` + `additional_sources`） |
| `assertions` | 断言数组（原样透传） |
| `uncertainty` | 科学不确定项/未报告项（原样透传） |
| `change_records` | 变更记录 + 导出记录 |
| `quality_warnings` | 质量告警（`nano_check.py` 的 warnings + 导出告警合并） |
| `validation` | `validation.json` 内容（存在时内联） |
| `manifest` | `manifest.json` 内容内联 |
| `artifacts` | 产物路径映射 |
| `output_contract_missing` | 未填充的 `output_contract` 字段列表 |
| `<output_contract 字段>` | 按要求透传或 `null`（未填充） |

## 5. 工作流程（固定闭环）

```
读输入 → 读原文 → 拆断言 → 绑定最小证据 → 写 nanopub.json
        → nano_check.py（校验 + 质量告警）→ nano_export.py（导出 + 交付）
```

1. **读输入**：先读 `/input/case.json` 的 `case_id` 与 `output_contract`，再读 `task.md` 和案例材料实际路径。不根据文件名或领域标签猜内容。
2. **读原文**：用可用的 PDF/文本工具读取论文真实文本；扫描件无文本层时用 OCR，仍不可得则标 `missing_text_layer`，不得编造。
3. **拆解断言**：按 §6 规则把关键结论拆成断言；每条填 `id/text/subject/relation/object/confidence/confidence_basis`，并为每条绑定 `evidence[{quote,locator,kind}]` 与 `source` 元数据。
4. **写入中间产物**：在 `/app/work` 写 `nanopub.json`（schema 见 §4.1）。案例要求的具体答案字段作为额外顶层字段一并写入。
5. **机械校验**（质量告警，不导出）：
   ```bash
   python /skills/weekly-skill/scripts/nano_check.py \
     --nanopub /app/work/nanopub.json \
     --case /input/case.json \
     --outdir /app/output
   ```
   读 `validation.json`：有 `errors` 先修复再重跑；只有 `warnings` 时继续导出，但交付时说明限制。
6. **语义审计**（导出前追加）：
   ```bash
   python /skills/weekly-skill/scripts/nanopub_semantics.py \
     --nanopub /app/work/nanopub.json \
     --case /input/case.json \
     --outdir /app/output
   ```
   读 `semantics_report.json`：有 `errors`（主谓宾缺失、证据无 quote/locator、subject==object）先修复再重跑；只有 `warnings`（复合命题、证据过长、locator 过短、缺 DOI）时继续导出，但交付时说明限制。
7. **机器可读导出**（生成交付物）：
   ```bash
   python /skills/weekly-skill/scripts/nano_export.py \
     --nanopub /app/work/nanopub.json \
     --case /input/case.json \
     --outdir /app/output
   ```
   产出 `nanopub.trig`、`manifest.json`、`result.json`。
8. **自查交付**：确认 `result.json` 含 `case_id` 与 `output_contract` 全部字段；`output_contract_missing` 应为空（否则补字段后重跑）。如 `status=partial`，在 `uncertainty`/`quality_warnings` 中说明限制。如需人工复核，另写 `nanopub.md`。

## 6. 拆解与绑定规则

- **一条断言一个命题**：复合句中的并列（A 且 B）、因果（因为…所以…）、对比（A 优于 B，其中又含 C）分别拆为多条。
- **保留条件**：剂量、温度、样本量、时间窗、前提假设等写入 `condition`，不并入主句。
- **主体与方向**：`subject` 与 `object` 不得颠倒；否定关系（“不支持/不改善”）用 `relation` 表达清楚，必要时在 `text` 保留否定词。
- **关系受控词表（推荐）**：`claims/finds/shows/demonstrates/improves/outperforms/correlates/associates/causes/increases/decreases/reduces/enhances/inhibits/activates/binds/expresses/predicts/compares/equals/is_a/has_part/derived_from/located_in/measured_in/uses/evaluates/consists_of/other`。不在词表内会告警，建议映射到标准关系。
- **最小充分证据**：优先直接证据（原文原句、数据、图表值），标注 `kind=direct`；推断性支撑标 `kind=inferred` 并在 `confidence_basis` 说明。
- **来源去重**：同一 `source.doi` 或多来源合并时保留唯一来源；无 DOI 时用 `paper+year+version` 作回退标识。
- **不臆造**：原文未报告、无法判断、材料冲突时，写入 `uncertainty`，`confidence=unknown`，不在断言中写事实。

## 7. 机械校验规则（nano_check.py）

只写 `validation.json`，不导出。校验失败（`errors`，status=`failed`，退出码 1）：

- `nanopub.json` 不存在、非法 JSON、顶层非对象；
- `assertions` 缺失/为空/非数组；`source` 缺失或非对象；
- `source.paper/authors/year` 缺失；
- 任一条断言 `subject/relation/object/text/id/confidence/confidence_basis` 缺失或为空；
- `confidence` 不在 `high/medium/low/unknown` 内；
- `evidence` 缺失/为空/非数组，或没有至少一条同时含非空 `quote` 与 `locator` 的证据；
- 断言 `id` 重复。

启发式告警（`warnings`，status=`partial`）：

- `text` 超过 400 字符，或含并列/递进标记（并且/而且/此外/一方面/另一方面/以及/同时/furthermore/moreover/in addition/分号 等）≥2 个，疑似“整段塞进一条断言”；
- `quote` 超过 500 字符，证据片段疑似不够最小；
- `relation` / `confidence_basis` 不在推荐词表；`evidence[].kind` 不是 `direct/inferred`；
- 证据缺 `quote` 或 `locator`；`locator` 过短（<3 字符）；
- `source.version` / `source.doi` 缺失。

## 8. 导出与字段契约（nano_export.py）

`nano_export.py` 只序列化与统计，不新增任何断言或证据；写 `nanopub.trig`、`manifest.json`、`result.json`。

- `nanopub.trig`：简化 RDF/TriG 草案（本地 `ex:` 词汇表，非官方 Nanopublication 本体实现）。每条断言一个命名图，来源放入溯源图；断言/证据内容逐字取自 `nanopub.json`。
- `manifest.json`：字段契约见 §4.2；覆盖率只统计实际存在的数据，空槽如实计为未填充。
- `result.json`：优先采用 `validation.json` 的 `status`；`output_contract` 未填充字段置 `null` 并记入 `output_contract_missing`。
- 退出码：`status=failed` 时退出码 1（提示先修复再交付）；`ok`/`partial` 退出码 0。

## 9. 异常处理

| 情况 | 处置 |
|---|---|
| PDF 扫描件无文本层 | 标 `missing_text_layer`，`status=partial`，不编造 OCR；OCR 可用则用 OCR 并注明工具 |
| 材料无法访问/损坏 | `status=failed` 或 `unable_to_judge`，写清原因与可人工接管位置 |
| 断言找不到支撑片段 | 该条 `evidence=[]` 会触发校验失败；应降级为 `confidence=unknown` 并写入 `uncertainty`，或删除该断言 |
| 证据跨图表/跨页 | 每条证据分别给出 `locator`（如 `Fig.2a`、`p7¶2`），不合并成一个模糊位置 |
| 断言与证据冲突 | 不强行绑定；写入 `uncertainty`，`status=partial` |
| 字段缺失 | `nano_check.py` 在 `validation.json.errors/warnings` 中列出，逐条修复后重跑 |
| 无可信 DOI/版本 | 保留空值并告警，用 `paper+year` 做回退标识，不编造 |
| `validation.json` 缺失 | `nano_export.py` 做最小结构判断：无断言或读取失败则 `failed`，否则 `ok`；并把原因写入 `quality_warnings` |
| `nanopub.trig` 导出失败 | `nano_export.py` 捕获写入异常，写入 `quality_warnings`，仍交付 `manifest.json` 与 `result.json` |

`status` 取值：`ok`（无错误无告警）、`partial`（无错误但有告警或未填充字段，可交付但需说明限制）、`failed`（存在错误，需修复）、`unable_to_judge`（材料不可用，仅用于最终人工降级说明）。

## 10. 依赖与运行

- Python ≥ 3.8，仅标准库（`argparse/json/os/re/sys/datetime`）。
- 无网络、无第三方包也可运行；不得声称依赖已安装。
- 两个脚本均默认读取平台固定路径，也可显式传参（本地自测见 §11）。

## 11. 最小调用示例

正式运行（平台固定路径）：

```bash
python /skills/weekly-skill/scripts/nano_check.py \
  --nanopub /app/work/nanopub.json \
  --case /input/case.json \
  --outdir /app/output

python /skills/weekly-skill/scripts/nano_export.py \
  --nanopub /app/work/nanopub.json \
  --case /input/case.json \
  --outdir /app/output
```

本地自测（`examples/nanopub.example.json` 同时充当 `--nanopub` 与 `--case`，为合成示例）：

```bash
python scripts/nano_check.py \
  --nanopub examples/nanopub.example.json \
  --case examples/nanopub.example.json \
  --outdir /tmp/nanopub-demo

python scripts/nano_export.py \
  --nanopub examples/nanopub.example.json \
  --case examples/nanopub.example.json \
  --outdir /tmp/nanopub-demo
```

示意输出见 `examples/README.md`，均标注“示例，非正式案例结果”。

## 12. 限制与自查

- 关系词表为推荐映射，不强制改写原文语义；未命中仅告警。
- TriG 导出是轻量机器可读草案，不是 Nanopublication 官方本体的完整实现。
- 校验与字段覆盖率是机械规则，不能替代人工核对断言是否忠实于原文；交付前应逐条回原文复核。
- 重复运行应得到一致的结构与校验结果；如结果变化，应在 `change_records` 记录原因。
- `manifest.json` 的覆盖率只反映“字段是否填写”，不反映“填写是否正确”；正确性仍以 `validation.json` 与人工复核为准。
