#!/usr/bin/env python3
"""Mechanical self-check for evidence-first PDF parsing outputs."""
import argparse, json, os, re, sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--case", required=True)
    a = ap.parse_args()
    checks = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    result_path = os.path.join(a.outdir, "result.json")
    check("result.json exists", os.path.exists(result_path))
    if not os.path.exists(result_path):
        dump = {"status": "failed", "checks": checks}
        print(json.dumps(dump, ensure_ascii=False)); return 1
    with open(result_path, "r", encoding="utf-8") as f:
        result = json.load(f)
    with open(a.case, "r", encoding="utf-8") as f:
        case = json.load(f)
    expected_id = str(case.get("case_id") or case.get("id") or case.get("caseId") or "unknown")
    check("case_id matches", result.get("case_id") == expected_id)
    for key in ("status", "sources", "uncertainty", "change_records", "artifacts"):
        check("base field: " + key, key in result)
    check("honest status", result.get("status") in ("ok", "partial", "failed", "unable_to_judge"))

    contract = case.get("output_contract", {})
    fields = list(contract) if isinstance(contract, dict) else (contract or [])
    missing = [k for k in fields if isinstance(k, str) and k not in result]
    check("output_contract fields populated", not missing, ", ".join(missing))

    ids = set()
    blocks_path = os.path.join(a.outdir, "blocks.jsonl")
    check("blocks.jsonl exists", os.path.exists(blocks_path))
    if os.path.exists(blocks_path):
        seen, duplicate, malformed = set(), [], []
        with open(blocks_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                b = json.loads(line)
                bid = b.get("id", "")
                if not re.match(r"^p\d{2}-b\d{3}$", bid):
                    malformed.append(bid)
                if bid in seen:
                    duplicate.append(bid)
                seen.add(bid)
                if not b.get("text"):
                    malformed.append(bid + ":empty")
        ids = seen
        check("block IDs unique", not duplicate, ", ".join(duplicate))
        check("block IDs/text valid", not malformed, ", ".join(malformed[:10]))
    check("document.md exists", os.path.exists(os.path.join(a.outdir, "document.md")))

    answer_path = os.path.join(a.outdir, "answer.md")
    if os.path.exists(answer_path):
        with open(answer_path, "r", encoding="utf-8") as f:
            answer = f.read()
        refs = set(re.findall(r"p\d{2}-b\d{3}", answer))
        bad = sorted(refs - ids)
        check("answer evidence IDs resolve", not bad, ", ".join(bad))
        check("answer contains evidence or explicit limitation",
              bool(refs) or any(x in answer for x in ("missing", "无法判断", "未报告")))

    status = "passed" if all(c["ok"] for c in checks) else "failed"
    with open(os.path.join(a.outdir, "validation.json"), "w", encoding="utf-8") as f:
        json.dump({"status": status, "checks": checks}, f, ensure_ascii=False, indent=2)
    print(json.dumps({"status": status, "failed": [c["name"] for c in checks if not c["ok"]]}, ensure_ascii=False))
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
