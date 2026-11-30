# 最小示例（合成接口示例，非正式案例）

`case.example.json` 与 `draft.example.json` 演示输入字段；`output/` 是由此得到的**示意输出**。其中文献、论断、贡献和定位全部为合成内容，不是正式案例答案，也不能作为真实来源引用。

从 Skill 根目录依次运行完整闭环：

```bash
python scripts/render_intro.py \
  --draft examples/draft.example.json \
  --case examples/case.example.json \
  --outdir examples/output

python scripts/audit_intro.py \
  --draft examples/draft.example.json \
  --case examples/case.example.json \
  --outdir examples/output
```

预期生成 `manuscript.md`、`evidence_map.md`、`result.json` 和 `audit.json`。仓库内的示意 `result.json` 统一使用 `/app/output` 路径；本地重跑时脚本会写入实际绝对路径，正式运行使用 `/app/output/draft.json`、`/input/case.json` 与 `/app/output`。

`render_intro.py` 返回 `0=ok / 1=partial / 2=无效输入`，`audit_intro.py` 返回 `0=passed / 1=failed / 2=输入读取失败`。材料确实不足时可给渲染器加 `--allow-partial` 保存降级产物，但仍须如实记录不确定性；不能为让示例通过而补造字段。

审计通过只表示结构完整、引用可解析、映射和合同字段齐全，不代表转述准确性、分组合理性或科学质量已获认可。
