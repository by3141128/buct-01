# 最小示例（示意，非正式案例结果）

`deck_spec.example.json` 是一份 3 页的最小输入规格，用于演示接口与调用流程。**其中的论文内容为示例，不是任何正式测试案例的答案。**

## 调用
```bash
python scripts/deck.py \
  --spec examples/deck_spec.example.json \
  --out  /app/output/deck.pptx \
  --case /app/work/example_case.json \
  --evidence /app/output/evidence_map.json \
  --result   /app/output/result.json

（`example_case.json` 只需含 `{"case_id": "EXAMPLE-001"}`；有模板时再加 `--template`。）
```

## 示意输出（示例）
- `deck.pptx`：标题页 + 3 张内容页；每页含标题、claim、要点、底部"证据：…"行、备注。
- `evidence_map.json`：3 页各自的 evidence 定位（§1 p.1 / §2 p.2 / Table 1 p.4）。
- `result.json`：`case_id=EXAMPLE-001`、`status=ok`、`slides=4`、`template_used`、`change_records`。

> 正式运行时，页面规格由 Agent 依据真实论文生成；本示例仅说明"输入 → 输出"的接口，不冒充正式案例结果。
