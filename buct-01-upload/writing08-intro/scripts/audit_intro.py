#!/usr/bin/env python3
"""Independently audit rendered evidence-linked writing (Python stdlib only).

Exit codes: 0=passed, 1=failed, 2=input could not be read. A failed audit
never gets hidden: result.json is degraded to partial when that file is usable.
"""
import argparse
import json
import os
import re
import sys

SECTIONS = ("background", "related_work", "research_gap", "contributions")
DECLARED = {"author_judgment", "inference", "material_insufficient", "conflicting"}
UNVERIFIED = {"unverified", "metadata_unverified", "unchecked"}
REF_ID = re.compile(r"R[1-9][0-9]*$")


def text(value):
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def load(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("top-level JSON value must be an object")
    return value


def list_value(container, key):
    value = container.get(key, [])
    return value if isinstance(value, list) else []


def ref_ids(item, key):
    value = item.get(key, [])
    if isinstance(value, str):
        value = [value]
    return [text(entry) for entry in value if text(entry)] if isinstance(value, list) else []


def write_json(path, value):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def main():
    parser = argparse.ArgumentParser(description="Audit draft.json and rendered introduction artifacts")
    parser.add_argument("--draft", required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    audit_path = os.path.join(args.outdir, "audit.json")
    result_path = os.path.join(args.outdir, "result.json")

    try:
        draft = load(args.draft)
        case = load(args.case)
    except (OSError, ValueError, UnicodeError) as exc:
        audit = {"status": "failed", "case_id": "unknown", "checks": [],
                 "error": "input read/parse failed: %s" % exc,
                 "note": "输入读取失败，不能声称完成审计。"}
        write_json(audit_path, audit)
        try:
            prior = load(result_path)
            prior["status"] = "failed"
            prior_uncertainty = prior.get("uncertainty")
            if isinstance(prior_uncertainty, list):
                prior_uncertainty.append("审计输入读取或解析失败：%s" % exc)
            prior_changes = prior.get("change_records")
            if isinstance(prior_changes, list):
                prior_changes.append({"seq": len(prior_changes) + 1, "action": "audit",
                                      "target": "audit.json", "tool": "audit_intro.py",
                                      "detail": "audit=failed；输入读取或解析失败"})
            prior_contract = prior.get("output_contract")
            if isinstance(prior_contract, dict):
                for key, value in prior_contract.items():
                    if key.lower() in ("status", "状态") and isinstance(value, str):
                        prior_contract[key] = "failed"
            write_json(result_path, prior)
        except (OSError, ValueError, UnicodeError):
            pass
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
        return 2

    expected = text(case.get("case_id") or case.get("id") or case.get("caseId") or "unknown")
    checks = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    check("case_id matches", text(draft.get("case_id")) == expected)
    sections = draft.get("sections") if isinstance(draft.get("sections"), dict) else {}
    check("sections is an object", isinstance(draft.get("sections"), dict))
    for key in SECTIONS:
        check("draft has sections." + key, key in sections)

    raw_claims = list_value(draft, "claims")
    claims = [item for item in raw_claims if isinstance(item, dict)]
    check("claims is an array of objects", isinstance(draft.get("claims"), list) and len(claims) == len(raw_claims))
    gaps_raw = list_value(draft, "gaps")
    gaps = [item for item in gaps_raw if isinstance(item, dict)]
    check("gaps is an array of objects", isinstance(draft.get("gaps"), list) and len(gaps) == len(gaps_raw))
    contributions_raw = list_value(draft, "contributions")
    contributions = [item for item in contributions_raw if isinstance(item, dict)]
    check("contributions is an array of objects", isinstance(draft.get("contributions"), list) and
          len(contributions) == len(contributions_raw))

    by_section = {key: [] for key in SECTIONS}
    for claim in claims:
        if text(claim.get("section")) in by_section:
            by_section[text(claim.get("section"))].append(claim)

    def part_present(key):
        if text(sections.get(key)):
            return True
        if key == "research_gap":
            return bool(gaps or by_section[key])
        if key == "contributions":
            return bool(contributions or by_section[key])
        return bool(by_section[key])

    for key in SECTIONS:
        check("section present: " + key, part_present(key))
    check("related work has structured claims", bool(by_section["related_work"]))
    check("at least one derived gap", bool(gaps))
    check("at least one evidence-linked contribution", bool(contributions))

    refs_raw = list_value(draft, "references")
    refs = [item for item in refs_raw if isinstance(item, dict)]
    check("references is a nonempty array of objects", isinstance(draft.get("references"), list) and
          bool(refs) and len(refs) == len(refs_raw))
    reference_ids = [text(ref.get("id")) for ref in refs]
    check("reference IDs unique/nonempty", bool(reference_ids) and
          len(reference_ids) == len(set(reference_ids)) and all(reference_ids))
    reference_set = set(reference_ids)
    for ref in refs:
        rid = text(ref.get("id")) or "?"
        check("reference %s uses [Rn] ID" % rid, bool(REF_ID.fullmatch(rid)))
        for key in ("authors", "year", "source", "locator", "group"):
            check("reference %s has %s" % (rid, key), bool(text(ref.get(key))))
        status = text(ref.get("status")).lower() or "unchecked"
        check("reference %s not marked fabricated" % rid,
              status not in ("fabricated", "invented", "fake"))

    for index, claim in enumerate(claims, 1):
        cid = text(claim.get("id")) or str(index)
        citations = ref_ids(claim, "citation_ids")
        check("claim %s has id/text/valid section" % cid,
              bool(text(claim.get("id")) and text(claim.get("text")) and text(claim.get("section")) in SECTIONS))
        check("claim %s citations resolve" % cid, all(rid in reference_set for rid in citations))
        status = text(claim.get("status"))
        supported = bool(citations) and bool(text(claim.get("source_locator")))
        check("claim %s supported or explicitly declared" % cid, supported or status in DECLARED)
        for rid in re.findall(r"\[(R[1-9][0-9]*)\]", text(claim.get("text"))):
            check("claim %s inline citation %s declared" % (cid, rid), rid in citations)

    for index, gap in enumerate(gaps, 1):
        derived = ref_ids(gap, "derived_from")
        check("gap %d has text/rationale/resolved derivation" % index,
              bool(text(gap.get("text")) and text(gap.get("rationale")) and derived) and
              all(rid in reference_set for rid in derived))
        for rid in derived:
            ref = next((item for item in refs if text(item.get("id")) == rid), {})
            status = text(ref.get("status")).lower() or "unchecked"
            check("gap %d basis %s verified" % (index, rid), status not in UNVERIFIED)

    for index, contribution in enumerate(contributions, 1):
        check("contribution %d has text/evidence" % index,
              bool(text(contribution.get("text")) and text(contribution.get("evidence_locator"))))
        check("contribution %d avoids unsupported superlatives" % index,
              not any(word in text(contribution.get("text"))
                      for word in ("首次", "颠覆", "革命性", "全面优于", "国际领先", "填补空白")))

    manuscript_path = os.path.join(args.outdir, "manuscript.md")
    check("manuscript.md exists", os.path.isfile(manuscript_path))
    manuscript = ""
    if os.path.isfile(manuscript_path):
        try:
            with open(manuscript_path, "r", encoding="utf-8-sig") as handle:
                manuscript = handle.read()
        except (OSError, UnicodeError):
            manuscript = ""
        check("manuscript is readable UTF-8", bool(manuscript))
        check("no unresolved TODO placeholders",
              not any(word in manuscript for word in ("TODO", "待补充", "作者名待查", "[?]")))
        check("manuscript citations resolve",
              all(rid in reference_set for rid in re.findall(r"\[(R[1-9][0-9]*)\]", manuscript)))
        headings = {
            "background": ("研究背景", "background"), "related_work": ("相关工作", "related work"),
            "research_gap": ("研究空白", "research gap"),
            "contributions": ("本文贡献", "贡献", "contribution"),
        }
        lowered = manuscript.lower()
        for key, words in headings.items():
            check("manuscript heading present: " + key, any(word.lower() in lowered for word in words))
        for index, gap in enumerate(gaps, 1):
            check("manuscript contains gap %d" % index, text(gap.get("text")) in manuscript)
        for index, contribution in enumerate(contributions, 1):
            check("manuscript contains contribution %d" % index, text(contribution.get("text")) in manuscript)

    evidence_path = os.path.join(args.outdir, "evidence_map.md")
    check("evidence_map.md exists", os.path.isfile(evidence_path))
    if os.path.isfile(evidence_path):
        try:
            with open(evidence_path, "r", encoding="utf-8-sig") as handle:
                evidence = handle.read()
        except (OSError, UnicodeError):
            evidence = ""
        for claim in claims:
            cid = text(claim.get("id"))
            check("evidence map contains claim " + cid, bool(cid) and cid in evidence)
        for rid in reference_ids:
            check("evidence map contains reference " + rid, bool(rid) and rid in evidence)
        for index, contribution in enumerate(contributions, 1):
            check("evidence map contains contribution %d evidence" % index,
                  bool(text(contribution.get("evidence_locator"))) and
                  text(contribution.get("evidence_locator")) in evidence)

    result = None
    check("result.json exists", os.path.isfile(result_path))
    if os.path.isfile(result_path):
        try:
            result = load(result_path)
        except (OSError, ValueError, UnicodeError):
            result = None
        check("result.json is readable object", isinstance(result, dict))
    if isinstance(result, dict):
        # The audit itself is a real output; make its path available to the contract.
        result.setdefault("outputs", {})
        if isinstance(result["outputs"], dict):
            result["outputs"]["audit.json"] = os.path.abspath(audit_path)
        contract = result.get("output_contract")
        if isinstance(contract, dict):
            for key, value in list(contract.items()):
                if isinstance(value, str) and not value.strip() and ("audit" in key.lower() or "审计" in key):
                    contract[key] = os.path.abspath(audit_path)
        check("result.json case_id matches", text(result.get("case_id")) == expected)
        check("result.json has honest status", text(result.get("status")).lower() in ("ok", "partial", "failed"))
        for key in ("sources", "uncertainty", "change_records"):
            check("result.json has " + key, isinstance(result.get(key), list))
        check("result.json has output_contract", "output_contract" in result)
        case_contract = case.get("output_contract")
        if isinstance(case_contract, dict):
            check("result output_contract preserves case fields", isinstance(contract, dict) and
                  all(key in contract for key in case_contract))
            if isinstance(contract, dict):
                for key in case_contract:
                    check("output_contract field nonempty: " + str(key),
                          contract.get(key) is not None and
                          (not isinstance(contract.get(key), str) or bool(contract.get(key).strip())))
        source_ids = {text(item.get("id")) for item in result.get("sources", []) if isinstance(item, dict)}
        check("result sources cover references", all(rid in source_ids for rid in reference_ids))

    status = "passed" if all(item["ok"] for item in checks) else "failed"
    failed = [item["name"] for item in checks if not item["ok"]]
    audit = {"status": status, "case_id": expected, "checks": checks,
             "note": "机械审计不证明科学质量；未通过项须修复或如实降级。"}
    write_json(audit_path, audit)

    if isinstance(result, dict):
        uncertainty = result.get("uncertainty")
        if isinstance(uncertainty, list):
            uncertainty[:] = [item for item in uncertainty if not text(item).startswith("机械审计失败：")]
            if failed:
                uncertainty.append("机械审计失败：" + "；".join(failed))
        if failed:
            result["status"] = "partial"
        changes = result.get("change_records")
        if isinstance(changes, list):
            changes.append({"seq": len(changes) + 1, "action": "audit", "target": "audit.json",
                            "tool": "audit_intro.py",
                            "detail": "audit=%s；failed=%d；result.status=%s" % (status, len(failed), result.get("status"))})
        contract = result.get("output_contract")
        if isinstance(contract, dict):
            for key, value in list(contract.items()):
                lowered = key.lower()
                if lowered in ("status", "状态") and isinstance(value, str):
                    contract[key] = result.get("status")
                elif ("change" in lowered or "修改" in key) and isinstance(value, list):
                    contract[key] = result.get("change_records")
                elif ("uncertain" in lowered or "不确定" in key) and isinstance(value, list):
                    contract[key] = result.get("uncertainty")
        try:
            write_json(result_path, result)
        except OSError as exc:
            print("WARN: cannot update result.json: %s" % exc, file=sys.stderr)

    print(json.dumps({"status": status, "failed": failed}, ensure_ascii=False))
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
