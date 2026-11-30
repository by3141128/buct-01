#!/usr/bin/env python3
"""Format GB/T 7714 entries from existing metadata and audit citation numbering.

Reads references.final.json (or references.merged.json) and manuscript.final.md
(or manuscript.md). Never fills missing metadata: gaps are marked and reported.
"""
import argparse
import datetime
import json
import os
import re
import sys

CITE_RE = re.compile(r"\[(\d{1,3})(?:\s*[,\-]\s*\d{1,3})*\]")


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def authors_label(a):
    if isinstance(a, list):
        names = [str(x).strip() for x in a if str(x).strip()]
    elif isinstance(a, str) and a.strip():
        names = [a.strip()]
    else:
        names = []
    if not names:
        return "[作者缺失]"
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return "%s, %s" % (names[0], names[1])
    if len(names) == 3:
        return "%s, %s, %s" % (names[0], names[1], names[2])
    return "%s, 等" % names[0]


def fmt_gbt(ref, i):
    year = ref.get("year") or ref.get("date") or "[年份缺失]"
    title = ref.get("title") or "[题名缺失]"
    source = ref.get("source") or ref.get("journal") or ref.get("booktitle") or "[来源缺失]"
    parts = ["[%d] %s %s. %s. %s." % (i, authors_label(ref.get("authors")), year, title, source)]
    vol = ref.get("volume")
    issue = ref.get("issue")
    pages = ref.get("pages")
    if vol:
        parts.append(" %s%s:" % (vol, "(%s)" % issue if issue else ""))
    if pages:
        parts.append(" %s." % pages)
    if ref.get("doi"):
        parts.append(" DOI:%s." % ref.get("doi"))
    return "".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--manuscript", required=True)
    ap.add_argument("--case")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        data = load(args.refs)
    except Exception as exc:
        print("refs 读取失败：%s" % exc, file=sys.stderr)
        return 2
    refs = data.get("references", data) if isinstance(data, dict) else data
    if not isinstance(refs, list):
        refs = []
    try:
        with open(args.manuscript, "r", encoding="utf-8", errors="replace") as f:
            manuscript = f.read()
    except Exception as exc:
        print("manuscript 读取失败：%s" % exc, file=sys.stderr)
        manuscript = ""
    cited = set()
    for m in CITE_RE.finditer(manuscript):
        inner = m.group(1)
        cited.add(int(inner))
        for part in re.split(r"[\s,]+", m.group(0)[1:-1]):
            part = part.strip()
            if part.isdigit():
                cited.add(int(part))
            elif "-" in part:
                a, b = part.split("-", 1)
                if a.isdigit() and b.isdigit():
                    cited.update(range(int(a), int(b) + 1))
    problems, lines = [], ["# 参考文献（GB/T 7714 顺序编码制，依据已有字段试排）", ""]
    missing_fields = {}
    for i, ref in enumerate(refs, 1):
        num = ref.get("final_number") or ref.get("new_number") or i
        if isinstance(num, str) and num.isdigit():
            num = int(num)
        for key in ("authors", "year", "title", "source"):
            if not ref.get(key):
                missing_fields.setdefault(key, []).append(num)
        lines.append(fmt_gbt(ref, num))
    lines.append("")
    with open(os.path.join(outdir, "references.formatted.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    gaps = sorted(set(range(1, len(refs) + 1)) - cited) if refs else []
    if gaps:
        problems.append("正文未引用的文献编号：%s" % gaps)
    if missing_fields:
        problems.append("缺失字段：%s" % json.dumps(missing_fields, ensure_ascii=False))
    cid = str(data.get("case_id") or "unknown")
    contract = data.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            pass
    report = {"case_id": cid, "status": "passed" if not problems else "partial",
              "entry_count": len(refs), "uncited_numbers": gaps, "missing_fields": missing_fields,
              "problems": problems}
    with open(os.path.join(outdir, "format_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "partial" if problems else result.get("status", "ok")
    result.setdefault("output_contract", contract)
    result.setdefault("sources", [])
    result.setdefault("uncertainty", []).extend(x for x in problems if x not in result["uncertainty"])
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "refs_format.py", "action": "format_and_numbering_audit"})
    result["format_summary"] = report
    result.setdefault("artifacts", {}).update({"formatted_refs": "references.formatted.md", "format_report": "format_report.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
