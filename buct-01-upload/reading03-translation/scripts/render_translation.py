#!/usr/bin/env python3
"""Render paragraph-aligned bilingual translation artifacts (stdlib only).

Input translation.json should contain segments:[{id,source,translation}] and an
optional glossary:[{source,target}]. Full source/translation strings are accepted
only as a degraded single-block fallback; no text is translated or invented here.
"""
import argparse
import datetime
import json
import os
import sys


def load(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def text(value):
    return value.strip() if isinstance(value, str) else ""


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
        print("translation.json 读取失败：%s" % exc, file=sys.stderr)
        return 2
    raw_segments = data.get("segments")
    aligned = isinstance(raw_segments, list) and bool(raw_segments)
    if aligned:
        segments = raw_segments
    else:
        segments = [{"id": "P1", "source": data.get("source", ""),
                     "translation": data.get("translation", ""),
                     "note": "未提供 segments，无法进行段落级一一对齐"}]
    glossary = data.get("glossary", [])
    if not isinstance(glossary, list):
        glossary = []
    normalized, problems = [], []
    for i, seg in enumerate(segments, 1):
        if not isinstance(seg, dict):
            problems.append("segments[%d] 不是对象" % i)
            seg = {}
        sid = text(seg.get("id")) or "P%d" % i
        source, target = text(seg.get("source")), text(seg.get("translation"))
        if not source or not target:
            problems.append("%s 缺少原文或译文" % sid)
        normalized.append({"id": sid, "source": source, "translation": target,
                           "note": text(seg.get("note"))})
    if not aligned:
        problems.append("缺少 segments 数组，只能输出未对齐的降级对照")
    cid = text(data.get("case_id")) or "unknown"
    contract = data.get("output_contract", {})
    if args.case and os.path.isfile(args.case):
        try:
            case = load(args.case)
            cid = text(case.get("case_id")) or text(case.get("id")) or cid
            contract = case.get("output_contract", contract)
        except Exception:
            problems.append("case.json 无法解析，沿用 translation.json 的契约")
    lines = ["# 文献双语对照", "", "case_id: `%s`" % cid, "",
             "> 每段按段号对应原文；`[待确认]` 与缺失说明须保留，不擅自补译。", ""]
    for seg in normalized:
        lines += ["## %s" % seg["id"], "", "**原文**", "", seg["source"] or "missing", "",
                  "**译文**", "", seg["translation"] or "missing", ""]
        if seg["note"]:
            lines += ["> %s" % seg["note"], ""]
    with open(os.path.join(outdir, "bilingual.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    glines = ["# 术语表", "", "| 原文 | 锁定译名 |", "|---|---|"]
    for entry in glossary:
        if isinstance(entry, dict):
            glines.append("| %s | %s |" % (text(entry.get("source")).replace("|", "\\|"),
                                               text(entry.get("target")).replace("|", "\\|")))
    if len(glines) == 4:
        glines.append("| missing | 未提供术语表，需人工核对术语一致性 |")
    with open(os.path.join(outdir, "glossary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(glines) + "\n")
    with open(os.path.join(outdir, "translation_aligned.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": cid, "segments": normalized, "glossary": glossary}, f,
                  ensure_ascii=False, indent=2)
    result_path = os.path.join(outdir, "result.json")
    result = load(result_path) if os.path.isfile(result_path) else {}
    result.update({"case_id": result.get("case_id") or cid,
                   "status": "partial" if problems else result.get("status", "success")})
    result.setdefault("output_contract", contract)
    result.setdefault("sources", ["translation.json"])
    result.setdefault("uncertainty", []).extend(x for x in problems if x not in result["uncertainty"])
    result.setdefault("change_records", []).append({
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "script": "render_translation.py", "action": "render_bilingual_artifacts"})
    result.setdefault("artifacts", {}).update({"bilingual": "bilingual.md", "glossary": "glossary.md",
                                                "aligned": "translation_aligned.json"})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"case_id": cid, "segments": len(normalized), "problems": problems}, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
