# 最小调用示例（示例，非正式案例结果）

> 本目录所有内容仅为接口演示的**示例，非正式案例结果**，不构成平台固定案例的答案。

## 1. 准备输入 `translation.json`

本目录附带 `translation.json`（示例数据）：

```json
{
  "case_id": "demo-001",
  "source": "The yield was 85.2% at 25 °C, and the band gap was 1.12 eV.",
  "translation": "在 25 °C 下，产率为 85.2%，带隙为 1.12 eV。",
  "glossary": [
    {"source": "yield", "target": "产率"},
    {"source": "band gap", "target": "带隙"}
  ]
}
```

- `source`：原文全文；`translation`：译文全文；`glossary`：术语表（可省略）；`case_id`：可选。

## 2. 运行自检

```bash
python3 ../scripts/translation_check.py --input translation.json --outdir ./out --case-id demo-001
```

仅依赖 Python 3 标准库，离线运行。退出码：0=检查完成；2=输入错误。

## 3. 输出

`./out/validation.json`：问题明细（示例）：

```json
{
  "case_id": "demo-001",
  "checker": "translation_check.py",
  "summary": {"fail": 0, "warn": 0, "pass": true},
  "issues": []
}
```

`./out/result.json`：结构化结果，含 `case_id` / `status` / `sources` / `uncertainty` / `change_records` / `output_contract` 字段。

## 4. 典型问题演示

将译文改为 `"产率约为 85.2%"`（漏了 `25 °C` 与 `1.12 eV`）后重跑，`validation.json` 会报告 `number_missing` / `unit_missing` 级 FAIL 与漏译 WARN，据此修订译文并在 `result.json` 的 `change_records` 中登记每条修改。
