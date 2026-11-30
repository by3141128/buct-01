#!/usr/bin/env python3
"""Render section-aligned paper summaries and a source coverage matrix.

Reads optional notes.json sections:[{title,purpose,method,result,conclusion,source}]
and materials_index.json. Missing content is marked missing, never inferred.
"""
import argparse
import datetime
import json
import os
import sys

FIELDS = ("purpose", "method", "result", "conclusion", "source")
LABELS = {"purpose": "目的", "method": "方法", "result": "结果", "conclusion": "结论", "source": "来源"}


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--index")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--case")
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        notes = load(args.notes)
    except Exception as exc:
        print("notes.json 读取失败：%s" % exc, file=sys.stderr)
        return 2
    sections = notes.get("sections", [])
    if not isinstance(sections, list):
        sections = []
    valid_sources = set()
    if args.index and os.path.isfile(args.index):
        try:
            index = load(args.index)
            valid_sources = {str(x) for x in index.get("sources", [])}
        except Exception:
            pass
    rows, problems = [], []
    if not sections:
        problems.append("notes.json 未提供 sections，不能声称已按原论文章节总结")
    for i, sec in enumerate(sections, 1):
        if not isinstance(sec, dict):
            sec = {}
            problems.append("sections[%d] 不是对象" % i)
        title = str(sec.get("title", "")).strip() or "Section %d" % i
        row = {"section": title}
        for field in FIELDS:
            value = str(sec.get(field, "")).strip()
            row[field] = value or "missing"
            if not value:
                problems.append("%s 缺少 %s" % (title, field))
        if row["source"] != "missing" and valid_sources and row["source"] not in valid_sources:
            problems.append("%s 的 source 未在 materials_index.json 中登记" % title)
            row["source_index_match"] = False
        else:
            row["source_index_match"] = row["source"] in valid_sources if valid_sources else None
        rows.append(row)
    cid = str(notes.get("case_id") or "unknown")
    contract = notes.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            problems.append("case.json 无法解析")
    lines = ["# 按原论文章节对齐的阅读笔记", "", "case_id: `%s`" % cid, ""]
    for row in rows:
        lines += ["## %s" % row["section"], ""]
        for field in FIELDS:
            lines.append("- **%s**：%s" % (LABELS[field], row[field]))
        lines.append("")
    with open(os.path.join(outdir, "section_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    matrix = {"case_id": cid, "status": "passed" if not problems else "partial",
              "section_count": len(rows), "problems": problems, "sections": rows}
    with open(os.path.join(outdir, "coverage_matrix.json"), "w", encoding="utf-8") as f:
        json.dump(matrix, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "partial" if problems else result.get("status", "success")
    result.setdefault("output_contract", contract)
    result.setdefault("sources", [])
    result.setdefault("uncertainty", []).extend(x for x in problems if x not in result["uncertainty"])
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "render_sections.py", "action": "render_section_aligned_notes"})
    result["section_coverage"] = {"status": matrix["status"], "section_count": len(rows), "problem_count": len(problems)}
    result.setdefault("artifacts", {}).update({"section_notes": "section_notes.md", "coverage_matrix": "coverage_matrix.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(matrix, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
