# 最小调用示例

> **示例，非正式案例结果。** 以下输入与输出仅为说明接口与流程，不代表平台正式案例或其评分结果。

## 输入

向 Agent 提供一段待润色文本，并说明文体要求：

```
请润色下面这段英文摘要（期刊论文文体），保持数据、单位和引用不变，逐条给出修改理由：

"The results shows that the catalyst have a high activity. The conversion
reached 92.3% at 300 °C, which is very good [12]. This proves that our
method is the best (Smith, 2020)."
```

## 处理流程

1. Agent 按 `SKILL.md` 提取不可变集合：数字 `92.3%`、`300`；单位 `°C`、`%`；引用 `[12]`、`(Smith, 2020)`；限定词 `proves`（过强，但改与不改须记录理由）。
2. 做最小编辑，产出 `polish.json`：

```json
{
  "case_id": "demo-001",
  "before": "The results shows that the catalyst have a high activity. The conversion reached 92.3% at 300 °C, which is very good [12]. This proves that our method is the best (Smith, 2020).",
  "after": "The results show that the catalyst has a high activity. The conversion reached 92.3% at 300 °C [12], indicating a high catalytic performance (Smith, 2020).",
  "changes": [
    {"before": "The results shows", "after": "The results show", "type": "语法", "reason": "主谓一致：复数主语 results 应配 show。"},
    {"before": "the catalyst have", "after": "the catalyst has", "type": "语法", "reason": "主谓一致：单数主语 catalyst 应配 has。"},
    {"before": "which is very good [12]", "after": "[12]", "type": "语气", "reason": "删除口语化评价 very good，保留引用编号与数据本身。"},
    {"before": "This proves that our method is the best", "after": "indicating a high catalytic performance", "type": "语气", "reason": "消除绝对化表述 proves / the best，改为与数据相称的谨慎表述；注意：此改动削弱了原句强度，已在 uncertainty 中标注，建议作者确认。"}
  ],
  "uncertainty": ["原句 'proves ... the best' 为绝对化结论，改写削弱了限定强度，需作者确认是否接受。示例，非正式案例结果。"],
  "notes": "期刊论文文体；数字 92.3%、300 °C 与引用 [12]、(Smith, 2020) 原样保留。"
}
```

3. 运行校验脚本：

```bash
cd /app/work   # polish.json 所在目录
python3 /skills/weekly-skill/scripts/polish_check.py . /app/output
```

4. 检查输出：若 `validation.json` 全部通过，`result.json` 中 `status` 为 `ok` 或 `partial`（本例因有 uncertainty 条目而为 `partial`）；若 `fail`，按 `validation.json` 逐条返修后重跑。

## 输出文件

- `polish.json`：润色主产物（前后对照 + 逐条理由）。
- `validation.json`：机器校验逐项结果。
- `result.json`：含 `case_id / status / sources / uncertainty / change_records` 的结构化结果。
