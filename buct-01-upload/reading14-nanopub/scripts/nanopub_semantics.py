#!/usr/bin/env python3
"""Semantic audit for nanopublication assertions (stdlib only).

Checks assertion granularity (one proposition, subject/relation/object present and
distinct), minimal evidence binding, and resolvable provenance locators. No
scientific content is generated or altered.
"""
import argparse
import datetime
import json
import os
import re
import sys

CONJ_RE = re.compile(r"并且|而且|此外|一方面|另一方面|以及|同时|furthermore|moreover|in addition|；|;")


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--nanopub", required=True)
    ap.add_argument("--case")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        data = load(args.nanopub)
    except Exception as exc:
        print("nanopub.json 读取失败：%s" % exc, file=sys.stderr)
        return 2
    assertions = data.get("assertions", [])
    if not isinstance(assertions, list):
        assertions = []
    warnings, errors = [], []
    for i, a in enumerate(assertions, 1):
        if not isinstance(a, dict):
            errors.append("assertions[%d] 不是对象" % i)
            continue
        text = str(a.get("text", "")).strip()
        subj = str(a.get("subject", "")).strip()
        rel = str(a.get("relation", "")).strip()
        obj = str(a.get("object", "")).strip()
        for key, val in (("text", text), ("subject", subj), ("relation", rel), ("object", obj)):
            if not val:
                errors.append("断言 %s 缺少 %s" % (a.get("id") or i, key))
        if subj and obj and subj == obj:
            errors.append("断言 %s 的 subject 与 object 相同，疑似无效命题" % (a.get("id") or i))
        if len(CONJ_RE.findall(text)) >= 2:
            warnings.append("断言 %s 含多个并列标记，疑似复合命题，建议拆分" % (a.get("id") or i))
        if len(text) > 400:
            warnings.append("断言 %s 的 text 超过 400 字，疑似未拆分" % (a.get("id") or i))
        evidence = a.get("evidence", [])
        evidence = evidence if isinstance(evidence, list) else []
        if not evidence:
            errors.append("断言 %s 缺少证据" % (a.get("id") or i))
        else:
            for j, ev in enumerate(evidence, 1):
                quote = str(ev.get("quote", "")).strip() if isinstance(ev, dict) else ""
                locator = str(ev.get("locator", "")).strip() if isinstance(ev, dict) else ""
                if not quote or not locator:
                    errors.append("断言 %s 证据[%d] 缺少 quote 或 locator" % (a.get("id") or i, j))
                elif len(quote) > 500:
                    warnings.append("断言 %s 证据[%d] 的 quote 超过 500 字，证据不够最小" % (a.get("id") or i, j))
                if len(locator) < 3:
                    warnings.append("断言 %s 证据[%d] 的 locator 过短，无法回到原文" % (a.get("id") or i, j))
        src = a.get("source", {})
        if isinstance(src, dict) and not src.get("doi"):
            warnings.append("断言 %s 的 source 缺 DOI（影响去重与回溯）" % (a.get("id") or i))
    cid = str(data.get("case_id") or "unknown")
    contract = data.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
            contract = case.get("output_contract", contract)
        except Exception:
            pass
    status = "failed" if errors else ("partial" if warnings else "ok")
    report = {"case_id": cid, "status": status, "assertion_count": len(assertions),
              "errors": errors, "warnings": warnings}
    with open(os.path.join(outdir, "semantics_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "failed" if errors else ("partial" if warnings else result.get("status", "ok"))
    result.setdefault("output_contract", contract)
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    for x in errors + warnings:
        if x not in result["uncertainty"]:
            result["uncertainty"].append(x)
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "nanopub_semantics.py", "action": "assertion_semantic_audit"})
    result["semantic_summary"] = report
    result.setdefault("artifacts", {}).update({"semantics_report": "semantics_report.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
