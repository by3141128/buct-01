---
name: method-experiment-writing-audit
description: 面向“方法与实验章节写作”的成稿与审计 Skill，固定闭环“从代码/配置/日志抽取六要素 → 建 method.json → scripts/render_method.py 成稿（methods.md/source_map.md/result.json）→ scripts/method_audit.py 校验 → scripts/repro_checklist.py 复现六要素核对 → 缺项回填/修复”。写作六要素为方法步骤、实验设置、参数、数据集与划分、对照实验、可复现性与限制；复现清单另按“环境/软件版本、随机种子、数据版本与划分、基线对象与版本、评价指标、失败场景”六要素机械核对并输出 repro_checklist.md/repro_report.json。每项带 source 定位，数值带单位与来源，缺来源或缺项标 [需人工确认]/missing，不臆造数值。触发条件为任务要求撰写、改写、校对或结构化方法/实验章节，或要求生成参数表、复现清单、对材料缺口做确认。
---

# 方法与实验章节写作 Skill（六要素成稿 + 参数—来源对齐 + 缺口追问）

## 1. 用途

本 Skill 解决“方法与实验章节写得全、写得准、做得着、说得住”的高频问题：

1. **固定覆盖六要素**：方法步骤、实验设置、参数、数据集与划分、对照实验、可复现性与限制，缺一即显式标 `missing`。
2. **参数—来源对齐**：正文/表格中的参数取值与配置文件、日志、代码、作者确认逐条对齐，避免“为了段落顺畅而补出的数值”。
3. **自动成稿 + 审计 + 复现核对闭环**：从材料抽取要素写入 `method.json`，`render_method.py` 生成可编辑 `methods.md`、来源映射 `source_map.md` 与结构化 `result.json`，`method_audit.py` 校验完整性与来源，`repro_checklist.py` 再按“环境/软件版本、随机种子、数据版本与划分、基线对象与版本、评价指标、失败场景”六要素机械核对 method.json 与 methods.md 是否齐全且带 source；按 findings/checklist 缺项回填后重跑。
4. **缺口追问**：材料缺失、来源不明、取值冲突、需要人工确认的内容显式标出并进入 `uncertainty`；复现核对中 `missing`/`需人工确认` 的项逐条转为可回答的追问。

Skill 不生成预制答案、不补造科学数值。所有抽取结果都带 `source` 定位字段；数值必须有单位与来源；无法确认的内容标记为缺口。

## 2. 适用与触发条件

满足以下任一条件时触发本 Skill：

- 任务要求撰写、改写、补写或结构化“方法 / 实验 / Method / Experiments”章节。
- 任务要求生成参数表、数据集说明、对照实验说明、复现清单或限制条件。
- 任务要求核对参数取值、数据集版本/划分、基线版本与来源。
- 任务要求对材料缺口、冲突或需人工确认项进行标注与追问。

不适用场景：纯理论推导写作、综述性叙述且不涉及可复现实验细节、无任何科研材料的自由创作。此时应如实说明无法抽取来源，不硬套模板。

## 3. 输入与输出

### 输入（平台运行时约定）

- `/input/case.json`：案例标识、任务说明与输出契约（`output_contract`）。
- `task.md`：任务说明（在 `/input` 或随材料提供）。
- 科研材料：论文 PDF、配置文件、日志、代码说明、数据说明等。PDF 需实际解析，不得依据错误标签补造内容。
- 可选 `/app/work/method.json`：已按本 Skill 结构整理好的中间产物；未提供时由 Agent 从材料抽取生成。

### 输出（平台运行时约定）

- 工作目录：`/app/work`（中间产物，如 `method.json`、`audit.json`）。
- 最终结果与可编辑产物：`/app/output`，**必须**包含：
  - `methods.md`：固定覆盖六要素的章节草稿（可编辑）。
  - `source_map.md`：事实/数值 → 来源的逐条映射。
  - `repro_checklist.md`：可复现六要素核对清单（`repro_checklist.py` 生成，面向作者的可读清单）。
  - `repro_report.json`：结构化复现核对结果（`repro_checklist.py` 生成）。
  - `methods_evidence_map.md` / `methods_evidence_report.json`：逐条参数—来源对齐表与缺来源统计（`methods_evidence.py` 生成）。
  - `result.json`：含 `case_id`、`status`、`sources`、`uncertainty`、`change_records`、`render_summary`、`audit_summary`、`repro_summary`，以及 case.json 中 `output_contract` 的全部字段。
- 可编辑 Office/slide/diagram 产物需同时提供真实渲染的 PDF/PNG 预览。

### method.json 结构（自定，供三个脚本共用）

顶层为对象，可含 `case_id` 与以下列表；每项均带 `source`（定位格式建议 `文件名#章节或行号`）。六要素对应关系：`steps`（方法步骤）、`experimental_setup`/`setup`（实验设置）、`parameters`（参数）、`datasets`（数据集与划分）、`baselines`（对照实验）、`reproducibility`+`limitations`（可复现性与限制）。

```json
{
  "case_id": "case-001",
  "steps": [
    {"id": "S1", "name": "步骤名", "input": "输入", "operation": "操作", "output": "输出", "condition": "判断条件", "source": "paper.pdf#3.2"}
  ],
  "experimental_setup": [
    {"id": "E1", "aspect": "hardware", "value": "8×A100 80G", "unit": "—", "source": "log/run.log#L1"},
    {"id": "E2", "aspect": "environment", "value": "python3.10", "unit": "—", "source": "requirements.txt#L1"},
    {"id": "E3", "aspect": "random_seed", "value": "42", "unit": "无", "source": "config/train.yaml#L20"},
    {"id": "E4", "aspect": "repetitions", "value": "5", "unit": "次", "source": "log/run.log#L12"},
    {"id": "E5", "aspect": "train_flow", "value": "见步骤 S1–S4", "unit": "—", "source": "paper.pdf#4.1"},
    {"id": "E6", "aspect": "test_flow", "value": "单次全量评测", "unit": "—", "source": "paper.pdf#4.3"}
  ],
  "parameters": [
    {"id": "P1", "name": "learning_rate", "value": "1e-3", "unit": "无量纲", "target": "优化器", "source": "config/train.yaml#L20"}
  ],
  "datasets": [
    {"id": "D1", "name": "数据集名", "version": "v2.0", "scale": "100k", "preprocessing": "去重", "split": "8:1:1", "split_method": "stratified", "random_seed": 42, "usage": "train", "source": "data/README.md#L5"}
  ],
  "baselines": [
    {"id": "B1", "name": "基线名", "version": "bert-base-uncased", "budget": "同预算", "metric": "F1", "statistics": "5 次均值", "source": "baselines/bert.yaml#L1"}
  ],
  "reproducibility": [
    {"id": "R1", "item": "code_version", "value": "commit abc123", "unit": "—", "source": "git log"},
    {"id": "R2", "item": "environment", "value": "python3.10, torch2.1", "unit": "—", "source": "requirements.txt"},
    {"id": "R3", "item": "random_seed", "value": "42", "unit": "无", "source": "config/train.yaml"},
    {"id": "R4", "item": "command", "value": "python train.py --config train.yaml", "unit": "—", "source": "README.md"},
    {"id": "R5", "item": "data_access", "value": "按 data/README.md 下载", "unit": "—", "source": "data/README.md#L1"}
  ],
  "limitations": [
    {"id": "L1", "statement": "仅在该数据集上验证", "failure_scenario": "跨域/分布偏移未验证", "scope": "本数据集同类分布", "source": "paper.pdf#6"}
  ]
}
```

说明：`reproducibility` 与 `experimental_setup` 均兼容“对象列表”或“扁平字典”两种形态；`unit` 为“无/无量纲”时也必须显式填写，不得留空。

## 4. 六要素（必须覆盖）

1. **方法步骤**：零散记录整理为有序、可执行步骤；每步写清输入、操作、输出与判断条件，不把多步压成一句。
2. **实验设置**：训练 / 验证 / 测试流程分开描述；写清硬件、软件版本、运行环境、随机种子与重复次数，避免条件串台。
3. **参数**：带名称、取值、单位、作用对象与来源的参数表；正文数值与表格对齐。
4. **数据集与划分**：名称、版本、规模、预处理、划分比例、随机方式、各子集用途；避免版本含混。
5. **对照实验**：基线对象及版本、对照条件是否同预算、评价指标与统计方式，使比较成为可比结论。
6. **可复现性与限制**：复现清单（代码版本、环境、命令、数据获取方式）；限制条件落到具体失效场景与适用范围。

## 5. 工作流程（固定闭环）

```
从代码/配置/日志/数据说明抽取六要素
        ↓
建 /app/work/method.json（每项带 source）
        ↓
python3 scripts/render_method.py 成稿 → methods.md + source_map.md + result.json
        ↓
python3 scripts/method_audit.py 校验 → audit.json + 更新 result.json
        ↓
python3 scripts/repro_checklist.py 复现六要素核对 → repro_checklist.md + repro_report.json + 更新 result.json
        ↓
读 findings/checklist/uncertainty → 缺项回填 method.json 或标注缺口 → 重新成稿、审计与核对
```

1. **读输入**：读取 `/input/case.json` 与 `task.md`，记录 `case_id`、体裁、受众、格式约束与 `output_contract`。
2. **读材料**：实际解析 PDF/配置/日志/代码说明，按“文件路径 + 章节或行号”建立来源定位。
3. **抽取六要素**：逐条抽取步骤、实验设置、参数、数据集、基线、复现清单与限制，写入 `/app/work/method.json`。只写材料中有的内容；缺失字段留空并在 `source` 处标注来源不可得。
4. **成稿**：`python3 scripts/render_method.py --method /app/work/method.json --case /input/case.json --out-dir /app/output`，生成固定覆盖六要素的 `methods.md`、来源映射 `source_map.md` 与 `result.json`。
5. **校验**：`python3 scripts/method_audit.py --method /app/work/method.json --case /input/case.json --out-dir /app/output`，生成 `audit.json` 并把 error/warning 合并进 `result.json`（脚本间 `result.json` 会自动合并，互不覆盖）。
6. **复现核对**：`python3 scripts/repro_checklist.py --method /app/work/method.json --methods-md /app/output/methods.md --case /input/case.json --out-dir /app/output`，按“环境/软件版本、随机种子、数据版本与划分、基线对象与版本、评价指标、失败场景”六要素机械核对 `method.json` 与 `methods.md`，生成 `repro_checklist.md` + `repro_report.json` 并把 `repro_summary` 合并进 `result.json`。缺项标 `missing`，存在但缺来源/占位符/成稿未对齐标 `需人工确认`。
7. **参数—来源对齐**：`python3 scripts/methods_evidence.py --method /app/work/method.json --case /input/case.json --out-dir /app/output`，逐条把 `parameters/experimental_setup/setup/datasets/baselines/reproducibility/limitations/steps` 的 `value` 映射到 `source`，生成 `methods_evidence_map.md` 与 `methods_evidence_report.json` 并合并 `result.json`；缺来源或含占位符的项标 `待确认`，不得静默补齐。
8. **缺项回填 / 修复**：把 `audit.json` 的 error/warning、`repro_checklist.md` 的 `missing`/`需人工确认`、`methods_evidence_report.json` 的 `problems`、`result.json` 的 `uncertainty` 转为正文修改动作；能回填的来源、版本、种子、指标、失效场景补全到 `method.json`，无法确认的显式保留缺口并追问；更新后重跑第 4–7 步。
9. **写章节草稿**：以 `methods.md` 为可编辑底稿，参数用表格，每条数字、术语、引用保留来源；未确认项显式标注“待确认”。
10. **自查**：确认写作六要素齐全、每个数字可回溯、缺口已标出、复现六要素均已核对；未完成部分保留为部分结果并说明限制。

## 6. 参数—来源对齐规则

- 每个参数必须有 `name`、`value`、`unit`、`target`、`source`；无量纲参数把 `unit` 写为“无”或“无量纲”，不得留空。
- 正文出现的数值必须能对应参数表中的某一行；来源用“配置文件/日志/代码/作者确认”注明，定位到文件与行号或章节。
- 材料中无来源的数值不得补造；原文含糊时按“待确认”处理并进入追问。
- 同一参数在正文与表格取值冲突时，保留两者并标记冲突，不擅自统一。

## 7. 可复现清单规则

清单至少覆盖：`code_version`、`environment`、`random_seed`、`command`、`data_access`。缺任一关键项即视为缺口。命令要可直接执行，数据获取方式要说明许可/下载来源，不能只写“按论文”。

`repro_checklist.py` 另按“环境/软件版本、随机种子、数据版本与划分、基线对象与版本、评价指标、失败场景”六要素机械核对：整体缺失标 `missing`，存在但取值/来源缺失、含占位符或未写进 `methods.md` 标 `需人工确认`；核对只依据 `method.json` 与 `methods.md`，不补造数值。

## 8. 缺口追问规则

- 材料缺失、版本不明、参数无来源、配置冲突、权限不足 → 逐条进入 `uncertainty`，措辞为可回答的问题，如“请确认参数 P1 的单位与来源”。
- 占位符（`TODO`、`待补`、`？`、`TBD` 等）检出后不当作真实数值，标记并追问。
- 限制条件必须指向具体失效场景（如“仅验证了该数据集，跨域未验证”），避免“本文存在一定局限”这类套话。

## 9. 异常处理

| 情况 | 处置 |
|-|-|
| 材料为空或无法解析 | 输出 `status=failed` 或 `partial`，`uncertainty` 说明缺什么，不伪造内容 |
| method.json 不存在 | 由 Agent 先生成再成稿/审计/核对；若仍不可得，脚本写 `status=failed` 的 result.json 并返回非零退出码 |
| JSON 非法 | 脚本捕获解析错误，写 `status=failed`，`change_records` 记录错误 |
| 参数无来源 / 单位缺失 | 成稿标 `[需人工确认]`、审计记 warning，进入追问，不静默补齐 |
| 正文与配置冲突 | 记 error 级冲突项，正文保留“待确认”标注 |
| methods.md 不存在 | `repro_checklist.py` 仍可核对 method.json，但跳过成稿对齐检查并把成稿对齐项标为“无成稿”，在 `change_records` 记录 `methods_md_missing` |
| 复现六要素缺项 | `repro_checklist.py` 标 `missing`；存在但缺来源/占位符/成稿未对齐标 `需人工确认`，进入 `uncertainty`，不补造数值 |
| 权限不足 / 文件不可读 | 明确报出路径与原因，不重试越权操作 |
| 平台超时/预算不足 | 尽早保存 `methods.md`/`repro_checklist.md`/`result.json` 等部分产物，result.json 标 `partial` 并说明已完成范围 |
| 成稿、审计与核对先后运行 | 三个脚本均会读取已存在的 result.json 并合并，保留 `render_summary`/`audit_summary`/`repro_summary` 与全部 `change_records`，不互相覆盖 |

## 10. 最小调用示例

完整闭环（示意，非正式案例结果）：

```bash
# 1) 由 Agent 从材料抽取六要素，写入 /app/work/method.json（结构见第 3 节）
# 2) 成稿
python3 scripts/render_method.py \
  --method /app/work/method.json \
  --case /input/case.json \
  --out-dir /app/output
# 3) 校验（自动与上一步的 result.json 合并）
python3 scripts/method_audit.py \
  --method /app/work/method.json \
  --case /input/case.json \
  --out-dir /app/output
# 4) 复现六要素核对（自动与上一步的 result.json 合并，追加 repro_summary）
python3 scripts/repro_checklist.py \
  --method /app/work/method.json \
  --methods-md /app/output/methods.md \
  --case /input/case.json \
  --out-dir /app/output
# 5) 读 /app/output/audit.json、repro_checklist.md 与 result.json 的 uncertainty，
#    缺项回填 method.json 后重跑 2)–4)
```

参数说明：

- `render_method.py --method`：待成稿的 method.json；`--case`：可选，读取 `case_id` 与 `output_contract`；`--out-dir`：`methods.md`/`source_map.md`/`result.json` 输出目录。
- `method_audit.py --method`：待审计的 method.json；`--case`：可选；`--out-dir`：`audit.json` 与更新后的 `result.json` 输出目录。
- `repro_checklist.py --method`：待核对的 method.json；`--methods-md`：已渲染的 methods.md（缺省取 `--out-dir/methods.md`）；`--case`：可选；`--out-dir`：`repro_checklist.md`/`repro_report.json` 与更新后的 `result.json` 输出目录。
- 退出码：`0` 表示正常完成（`ok` 或 `partial`）；`1` 表示 method.json 不存在 / JSON 非法 / 顶层不是对象，此时 `result.json` 的 `status` 为 `failed`。

示意输入与输出详见 `examples/README.md`，均标注“示例，非正式案例结果”。

本 Skill 的脚本只做结构化成稿、审计与复现核对，不生成科学数值；正式案例的事实、来源与结果以平台提供的材料为准。
