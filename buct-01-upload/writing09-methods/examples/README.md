# 最小调用示例

> 以下输入与输出均为**示例，非正式案例结果**。正式案例的事实、来源与结果以平台提供的材料为准。

## 1. 准备 method.json（示例）

覆盖六要素：`steps`（方法步骤）、`experimental_setup`（实验设置）、`parameters`（参数）、`datasets`（数据集与划分）、`baselines`（对照实验）、`reproducibility`+`limitations`（可复现性与限制）。每项带 `source`；数值项带 `unit`。

```json
{
  "case_id": "example-001",
  "steps": [
    {"id": "S1", "name": "读取配置", "input": "config/train.yaml", "operation": "解析训练配置", "output": "参数表", "condition": "文件存在", "source": "paper.pdf#3.2"}
  ],
  "experimental_setup": [
    {"id": "E1", "aspect": "hardware", "value": "8×A100 80G", "unit": "—", "source": "log/run.log#L1"},
    {"id": "E2", "aspect": "environment", "value": "python3.10", "unit": "—", "source": "requirements.txt#L1"},
    {"id": "E3", "aspect": "random_seed", "value": "42", "unit": "无", "source": "config/train.yaml#L20"}
  ],
  "parameters": [
    {"id": "P1", "name": "learning_rate", "value": "1e-3", "unit": "无量纲", "target": "优化器", "source": "config/train.yaml#L20"},
    {"id": "P2", "name": "dropout", "value": "待补", "unit": "", "target": "网络层", "source": ""}
  ],
  "datasets": [
    {"id": "D1", "name": "示例数据集", "version": "v2.0", "scale": "100k", "preprocessing": "去重", "split": "8:1:1", "split_method": "stratified", "random_seed": 42, "usage": "train", "source": "data/README.md#L5"}
  ],
  "baselines": [
    {"id": "B1", "name": "BERT", "version": "bert-base-uncased", "budget": "同预算", "metric": "F1", "statistics": "5 次均值", "source": "baselines/bert.yaml#L1"}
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

## 2. 调用脚本（成稿 → 审计 → 复现核对）

```bash
# 成稿：生成 methods.md / source_map.md / result.json
python3 scripts/render_method.py \
  --method method.json \
  --case /input/case.json \
  --out-dir /app/output

# 校验：生成 audit.json，并自动与上一步 result.json 合并（保留 render_summary）
python3 scripts/method_audit.py \
  --method method.json \
  --case /input/case.json \
  --out-dir /app/output

# 复现核对：生成 repro_checklist.md / repro_report.json，
# 并自动与上一步 result.json 合并（追加 repro_summary）
python3 scripts/repro_checklist.py \
  --method method.json \
  --methods-md /app/output/methods.md \
  --case /input/case.json \
  --out-dir /app/output
```

- `render_method.py --method`：待成稿的 method.json；`--case`：可选；`--out-dir`：`methods.md`/`source_map.md`/`result.json`。
- `method_audit.py --method`：待审计的 method.json；`--case`：可选；`--out-dir`：`audit.json` 与更新后的 `result.json`。
- `repro_checklist.py --method`：待核对的 method.json；`--methods-md`：已渲染的 methods.md（缺省取 `--out-dir/methods.md`）；`--case`：可选；`--out-dir`：`repro_checklist.md`/`repro_report.json` 与更新后的 `result.json`。

## 3. 示意输出（示例，非正式案例结果）

### methods.md（节选，示例）

```markdown
## 参数

| 参数 | 取值 | 单位 | 作用对象 | 来源 |
|---|---|---|---|---|
| learning_rate | 1e-3 | 无量纲 | 优化器 | config/train.yaml#L20 |
| dropout | 待补 [需人工确认：占位符未确认] | [需人工确认：单位缺失] | 网络层 | [需人工确认] |

## 可复现性与限制

### 复现清单

| 项目 | 取值 | 单位 | 来源 |
|---|---|---|---|
| code_version | commit abc123 | — | git log |
| random_seed | 42 | 无 | config/train.yaml |
```

### source_map.md（节选，示例）

```markdown
## 事实 / 数值 → 来源 映射

### 参数
- P1｜learning_rate=1e-3 → config/train.yaml#L20
- P2｜dropout=待补 → [需人工确认]

## 缺来源 / 需人工确认项
- [需人工确认] 参数 P2（dropout）含占位符/疑问标记，请作者确认：待补
- [需人工确认] 参数 P2（dropout）为数值但单位缺失，请作者确认单位
- [需人工确认] 参数 P2（dropout）缺少 source 定位，请作者确认来源
```

### result.json（节选，示例：成稿与审计合并后）

```json
{
  "case_id": "example-001",
  "status": "partial",
  "sources": ["paper.pdf#3.2", "log/run.log#L1", "requirements.txt#L1", "config/train.yaml#L20", "data/README.md#L5", "baselines/bert.yaml#L1", "git log", "README.md", "data/README.md#L1", "paper.pdf#6"],
  "uncertainty": [
    "参数 P2（dropout）含占位符/疑问标记，请作者确认：待补",
    "参数 P2（dropout）为数值但单位缺失，请作者确认单位",
    "参数 P2（dropout）缺少 source 定位，请作者确认来源"
  ],
  "change_records": [
    {"action": "read_method", "file": "method.json"},
    {"action": "read_case", "file": "/input/case.json", "has_output_contract": true},
    {"action": "render_methods", "status": "partial", "missing_sources": 1, "missing_units": 1, "placeholder_hits": 1},
    {"action": "audit", "errors": 2, "warnings": 2, "info": 0}
  ],
  "render_summary": {
    "missing_sections": [],
    "missing_sources": 1,
    "missing_units": 1,
    "placeholder_hits": 1
  },
  "audit_summary": {"errors": 2, "warnings": 2, "info": 0, "total_findings": 4}
}
```

### repro_checklist.md（节选，示例）

```markdown
# 可复现六要素核对清单（repro checklist）

| # | 要素 | 状态 | 取值 | 来源 | methods.md 对齐 | 说明 |
|---|---|---|---|---|---|---|
| 1 | 环境/软件版本 | ok | commit abc123；python3.10, torch2.1 | git log；requirements.txt | ✓ | — |
| 2 | 随机种子 | ok | 42 | config/train.yaml | ✓ | — |
| 3 | 数据版本与划分 | ok | 示例数据集 v2.0 split=8:1:1 | data/README.md#L5 | ✓ | — |
| 4 | 基线对象与版本 | ok | BERT bert-base-uncased | baselines/bert.yaml#L1 | ✓ | — |
| 5 | 评价指标 | ok | F1 | baselines/bert.yaml#L1 | ✓ | — |
| 6 | 失败场景 | ok | L1: 跨域/分布偏移未验证 | paper.pdf#6 | ✓ | — |
```

- 若某要素整个小节不存在 → 状态列标 `missing`；若存在但缺来源、含占位符、或未写进 methods.md → 标 `需人工确认`（只标缺口，不补造数值）。

### repro_report.json（节选，示例）

```json
{
  "case_id": "example-001",
  "status": "ok",
  "summary": {"elements_total": 6, "ok": 6, "missing": 0, "need_confirm": 0},
  "checklist": [
    {"id": "repro.environment", "element": "环境/软件版本", "status": "ok",
     "value": "commit abc123；python3.10, torch2.1", "source": "git log；requirements.txt",
     "source_present": true, "md_match": "ok", "issues": []}
  ]
}
```

> 上例中 `repro_report.json` 的 `status` 仅为复现六要素核对结果（`ok`）；合并进 `result.json` 后，整体 `status` 仍会因参数 P2 的占位符/缺来源保持 `partial`（取更严重状态）。

## 4. 退出码

- `0`：成稿/审计/复现核对正常完成（`ok` 或 `partial`）。
- `1`：method.json 不存在 / JSON 非法 / 顶层不是对象；此时 `result.json` 的 `status` 为 `failed`。

以上仅为演示接口与字段，均标注“示例，非正式案例结果”；实际运行时请以平台提供的正式材料生成 method.json。
