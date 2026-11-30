#!/usr/bin/env python3
"""Map every method numeric/parameter to its source and flag unsourced values.

Reads method.json; never supplies values. Missing source or placeholder values
are marked for human confirmation.
"""
import argparse
import datetime
import json
import os
import re
import sys

PLACEHOLDER = re.compile(r"TODO|TBD|待补|待填|占位|missing|n/?a", re.IGNORECASE)
LISTS = ("parameters", "experimental_setup", "setup", "datasets", "baselines", "reproducibility", "limitations", "steps")


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--method", required=True)
    ap.add_argument("--case")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        method = load(args.method)
    except Exception as exc:
        print("method.json 读取失败：%s" % exc, file=sys.stderr)
        return 2
    records, problems = [], []
    for key in LISTS:
        raw = method.get(key, [])
        if isinstance(raw, dict):
            raw = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "value": v} for k, v in raw.items()]
        if not isinstance(raw, list):
            raw = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            rid = str(item.get("id", "")).strip()
            value = item.get("value", item.get("name", ""))
            value = str(value).strip() if value is not None else ""
            source = str(item.get("source", "")).strip()
            placeholder = bool(PLACEHOLDER.search(value)) or bool(PLACEHOLDER.search(source))
            record = {"list": key, "id": rid, "value": value, "source": source,
                      "has_source": bool(source) and not placeholder,
                      "needs_confirmation": placeholder}
            records.append(record)
            if placeholder or not source:
                problems.append("%s.%s 缺来源或含占位符" % (key, rid or "?"))
    with open(os.path.join(outdir, "methods_evidence_map.json"), "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    lines = ["# 参数—来源对齐表", "", "| 要素 | ID | 取值 | 来源 | 状态 |", "|---|---|---|---|---|"]
    for r in records:
        state = "待确认" if r["needs_confirmation"] else ("有来源" if r["has_source"] else "缺来源")
        lines.append("| %s | %s | %s | %s | %s |" % (r["list"], r["id"] or "—", r["value"].replace("|", "\\|"),
                     r["source"].replace("|", "\\|") or "missing", state))
    with open(os.path.join(outdir, "methods_evidence_map.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    cid = str(method.get("case_id") or "unknown")
    contract = method.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            pass
    report = {"case_id": cid, "status": "passed" if not problems else "partial",
              "item_count": len(records), "unsourced_count": len(problems), "problems": problems}
    with open(os.path.join(outdir, "methods_evidence_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "partial" if problems else result.get("status", "ok")
    result.setdefault("output_contract", contract)
    result.setdefault("sources", [])
    result.setdefault("uncertainty", []).extend(x for x in problems if x not in result["uncertainty"])
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "methods_evidence.py", "action": "parameter_source_alignment"})
    result["evidence_summary"] = report
    result.setdefault("artifacts", {}).update({"evidence_map": "methods_evidence_map.md", "evidence_report": "methods_evidence_report.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
