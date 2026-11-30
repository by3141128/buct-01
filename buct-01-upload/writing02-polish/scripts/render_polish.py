#!/usr/bin/env python3
"""Render a polished manuscript and auditable change comparison (stdlib only).

The script formats polish.json; it never rewrites text or supplies terminology.
"""
import argparse
import datetime
import json
import os
import sys


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def cell(value):
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--case")
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        data = load(args.input)
    except Exception as exc:
        print("polish.json 读取失败：%s" % exc, file=sys.stderr)
        return 2
    before, after = data.get("before", ""), data.get("after", "")
    if not isinstance(before, str) or not before.strip() or not isinstance(after, str) or not after.strip():
        print("before/after 必须是非空字符串", file=sys.stderr)
        return 2
    changes = data.get("changes", [])
    changes = changes if isinstance(changes, list) else []
    cid = str(data.get("case_id") or "unknown")
    contract = data.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            pass
    with open(os.path.join(outdir, "polished.md"), "w", encoding="utf-8") as f:
        f.write(after.rstrip() + "\n")
    comparison = ["# 原文—润色稿对照", "", "## 原文", "", before, "", "## 润色稿", "", after, ""]
    with open(os.path.join(outdir, "comparison.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(comparison))
    lines = ["# 逐条修改说明", "", "| 序号 | 类型 | 原文 | 改文 | 理由 |", "|---|---|---|---|---|"]
    for i, ch in enumerate(changes, 1):
        if isinstance(ch, dict):
            lines.append("| %d | %s | %s | %s | %s |" % (i, cell(ch.get("type")), cell(ch.get("before")),
                         cell(ch.get("after")), cell(ch.get("reason"))))
    if not changes:
        lines.append("| — | — | — | — | 未提供逐条修改记录，需人工核对 |")
    with open(os.path.join(outdir, "changes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    glossary = data.get("glossary", [])
    glines = ["# 术语与缩写表", "", "| 原文/缩写 | 统一写法 | 说明 |", "|---|---|---|"]
    if isinstance(glossary, list):
        for entry in glossary:
            if isinstance(entry, dict):
                glines.append("| %s | %s | %s |" % (cell(entry.get("source")), cell(entry.get("target")), cell(entry.get("note"))))
    if len(glines) == 4:
        glines.append("| missing | missing | 未提供术语表，不能声称已完成术语核验 |")
    with open(os.path.join(outdir, "terminology.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(glines) + "\n")
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result.setdefault("status", "partial" if not changes else "ok")
    result.setdefault("output_contract", contract)
    result.setdefault("sources", ["polish.json"])
    result.setdefault("uncertainty", [])
    if not changes and "缺少逐条修改记录" not in result["uncertainty"]:
        result["uncertainty"].append("缺少逐条修改记录")
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "render_polish.py", "action": "render_polished_manuscript_and_comparison"})
    result.setdefault("artifacts", {}).update({"polished": "polished.md", "comparison": "comparison.md",
                                                "changes": "changes.md", "terminology": "terminology.md"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"case_id": cid, "changes": len(changes), "artifacts": 4}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
