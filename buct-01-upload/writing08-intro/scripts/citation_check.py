#!/usr/bin/env python3
"""Cross-check [Rn] citations and contribution evidence (stdlib only).

No reference or scientific content is generated. The report is advisory and is
merged into result.json without overwriting existing contract fields.
"""
import argparse
import datetime
import json
import os
import re
import sys

REF_RE = re.compile(r"\[(R[1-9][0-9]*)\]")


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def as_list(value):
    return value if isinstance(value, list) else []


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manuscript", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--evidence-map", required=True)
    ap.add_argument("--case")
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    try:
        manuscript = read_text(args.manuscript)
        evidence = read_text(args.evidence_map)
        draft = load_json(args.draft)
    except Exception as exc:
        print("输入读取失败：%s" % exc, file=sys.stderr)
        return 2
    refs = {str(r.get("id", "")).strip(): r for r in as_list(draft.get("references"))
            if isinstance(r, dict) and str(r.get("id", "")).strip()}
    manuscript_ids = sorted(set(REF_RE.findall(manuscript)), key=lambda x: int(x[1:]))
    evidence_ids = sorted(set(REF_RE.findall(evidence)), key=lambda x: int(x[1:]))
    defined_ids = sorted(refs, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)
    claims = [c for c in as_list(draft.get("claims")) if isinstance(c, dict)]
    declared = set()
    dangling_claim_refs = []
    unsupported_claims = []
    for claim in claims:
        cids = claim.get("citation_ids", [])
        cids = [cids] if isinstance(cids, str) else cids if isinstance(cids, list) else []
        declared.update(str(x) for x in cids)
        bad = [str(x) for x in cids if str(x) not in refs]
        if bad:
            dangling_claim_refs.append({"claim_id": claim.get("id", ""), "reference_ids": bad})
        if cids and not str(claim.get("source_locator", "")).strip():
            unsupported_claims.append(claim.get("id", ""))
    contributions = []
    for i, item in enumerate(as_list(draft.get("contributions")), 1):
        if isinstance(item, dict):
            locator = str(item.get("evidence_locator", "")).strip()
            contributions.append({"index": i, "text": str(item.get("text", "")),
                                  "has_evidence": bool(locator), "evidence_locator": locator})
        else:
            contributions.append({"index": i, "text": str(item), "has_evidence": False,
                                  "evidence_locator": ""})
    problems = []
    dangling_manuscript = [x for x in manuscript_ids if x not in refs]
    if dangling_manuscript:
        problems.append("正文存在未定义引用：" + ", ".join(dangling_manuscript))
    if dangling_claim_refs:
        problems.append("draft.claims 存在无法解析的 citation_ids")
    if unsupported_claims:
        problems.append("有引用但缺 source_locator 的论断：" + ", ".join(unsupported_claims))
    no_evidence = [x["index"] for x in contributions if not x["has_evidence"]]
    if no_evidence:
        problems.append("缺证据定位的贡献序号：" + ", ".join(map(str, no_evidence)))
    unused = [x for x in defined_ids if x not in manuscript_ids]
    missing_from_map = [x for x in manuscript_ids if x in refs and x not in evidence_ids]
    cid = str(draft.get("case_id") or "unknown")
    if args.case and os.path.isfile(args.case):
        try:
            case = load_json(args.case)
            cid = str(case.get("case_id") or case.get("id") or cid)
        except Exception:
            pass
    report = {"case_id": cid, "status": "passed" if not problems else "failed",
              "counts": {"references": len(refs), "manuscript_citations": len(manuscript_ids),
                         "evidence_map_citations": len(evidence_ids), "contributions": len(contributions)},
              "dangling_manuscript_references": dangling_manuscript,
              "dangling_claim_references": dangling_claim_refs,
              "claims_without_source_locator": unsupported_claims,
              "unused_references": unused, "citations_missing_from_evidence_map": missing_from_map,
              "contributions": contributions, "problems": problems}
    with open(os.path.join(outdir, "citation_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load_json(result_path) if os.path.isfile(result_path) else {}
    result["case_id"] = result.get("case_id") or cid
    result["status"] = "partial" if problems else result.get("status", "ok")
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    result.setdefault("change_records", []).append({"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "skill": "evidence-linked-introduction", "script": "citation_check.py",
        "action": "citation_audit", "status": report["status"]})
    result["citation_summary"] = {"status": report["status"], "counts": report["counts"], "problems": problems}
    result.setdefault("artifacts", {})["citation_report"] = "citation_report.json"
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
