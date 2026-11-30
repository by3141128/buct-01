# 最小调用示例（示例，非正式案例结果）

本目录内容仅演示接口与输出形态，**不是正式案例结果**，也不对应任何真实论文结论。
`nanopub.example.json` 是合成示意输入，其中 `note` 字段已声明“合成示例”。

## 输入

- `nanopub.example.json`：合成断言结构，schema 见 `SKILL.md` §4.1。正式运行时由 Agent 在 `/app/work` 生成 `nanopub.json`。
- 案例元数据：正式运行时为 `/input/case.json`；本示例直接在 JSON 内声明 `case_id` 与 `output_contract`，故本地自测可同时当作 `--nanopub` 与 `--case`。

## 调用（正式运行时的固定路径）

第一步校验（只写 `validation.json`）：

```bash
python /skills/weekly-skill/scripts/nano_check.py \
  --nanopub /app/work/nanopub.json \
  --case /input/case.json \
  --outdir /app/output
```

第二步导出（写 `nanopub.trig` / `manifest.json` / `result.json`）：

```bash
python /skills/weekly-skill/scripts/nano_export.py \
  --nanopub /app/work/nanopub.json \
  --case /input/case.json \
  --outdir /app/output
```

本地自测可用相对路径：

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

## 示意输出（示例）

`validation.json` 应类似：

```json
{
  "status": "ok",
  "case_id": "EXAMPLE-NANOPUB-001",
  "errors": [],
  "warnings": [],
  "assertion_count": 2,
  "evidence_count": 2,
  "source_count": 1
}
```

`manifest.json` 应类似（字段覆盖率按实际填写统计）：

```json
{
  "case_id": "EXAMPLE-NANOPUB-001",
  "assertion_count": 2,
  "evidence_count": 2,
  "source_count": 1,
  "field_coverage": {
    "assertion": { "id": {"filled": 2, "total": 2, "ratio": 1.0}, "text": {"filled": 2, "total": 2, "ratio": 1.0}, "condition": {"filled": 2, "total": 2, "ratio": 1.0} },
    "evidence": { "quote": {"filled": 2, "total": 2, "ratio": 1.0}, "locator": {"filled": 2, "total": 2, "ratio": 1.0}, "kind": {"filled": 2, "total": 2, "ratio": 1.0} },
    "source": { "paper": {"filled": 1, "total": 1, "ratio": 1.0}, "doi": {"filled": 1, "total": 1, "ratio": 1.0} },
    "overall_ratio": 1.0
  }
}
```

`result.json` 应包含 `case_id/status/sources/uncertainty/change_records/assertions/quality_warnings/validation/manifest/artifacts`，且含 `output_contract` 要求的全部字段（未填充字段为 `null` 并记入 `output_contract_missing`）。`nanopub.trig` 为机器可读简化 RDF/TriG 草案（非官方 Nanopublication 规范实现）。

## 触发告警的对照说明（说明，不放入正式结果）

若把整段话写成一条 `text`（例如长度 > 400 字符，或含多个“并且/此外/一方面”），`nano_check.py` 会给出 `warnings`，`status=partial`，提示继续拆分；若某条断言没有任何同时含 `quote` 与 `locator` 的证据，则进入 `errors`，`status=failed`。修复后重跑 `nano_check.py`，再运行 `nano_export.py` 交付。
