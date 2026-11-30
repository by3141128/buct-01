#!/usr/bin/env python3
"""List every case question/output field and scaffold answer.md (stdlib only).

This script only formats the supplied case; it never invents questions or answers.
Existing answer.md is preserved unless --force is explicitly supplied.
"""
import argparse
import importlib.util
import json
import os
import sys


def load_audit(path):
    spec = importlib.util.spec_from_file_location("qa_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--force", action="store_true", help="overwrite answer.md skeleton")
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    os.makedirs(outdir, exist_ok=True)
    qa_path = os.path.join(os.path.dirname(__file__), "qa_check.py")
    qa = load_audit(qa_path)
    try:
        case = qa.load_json(os.path.abspath(args.case))
    except Exception as exc:
        print("无法读取 case.json：%s" % exc, file=sys.stderr)
        return 2
    items = qa.collect_items(case)
    cid = qa.case_id_of(case)
    rows = []
    for index, item in enumerate(items, 1):
        iid = item.get("id") or "q%02d" % index
        text = item.get("text") or iid
        rows.append((iid, item.get("kind", "question"), text, item.get("source", "")))
    if not rows:
        rows = [("manual", "question", "未能从 case.json 自动提取；请按 task.md 人工列出全部问题。", "manual")]
    checklist = ["# 问题与输出字段清单", "", "case_id: `%s`" % cid, "",
                 "每一项都必须在 answer.md 中有对应小节；结论引用真实 `[pNN-bNNN]`，无法判断写 `missing`。", ""]
    answer = ["# 逐题作答", "", "case_id: `%s`" % cid, "",
              "> 由 question_list.py 生成骨架；必须依据原文填写，不得把占位说明当作答案。", ""]
    for iid, kind, text, source in rows:
        checklist.append("- [ ] **%s**（%s）：%s" % (iid, kind, text))
        if source:
            checklist.append("  - 来源字段：`%s`" % source)
        answer.extend(["## %s" % iid, "", "**问题/字段**：%s" % text, "",
                       "**回答**：missing（待依据 blocks.jsonl 填写）", "",
                       "**证据**：[pNN-bNNN]（替换为真实块 ID；无证据则写 missing 及原因）", ""])
    with open(os.path.join(outdir, "question_list.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(checklist) + "\n")
    answer_path = os.path.join(outdir, "answer.md")
    if not os.path.exists(answer_path) or args.force:
        with open(answer_path, "w", encoding="utf-8") as f:
            f.write("\n".join(answer) + "\n")
        action = "written"
    else:
        action = "preserved_existing"
    report = {"case_id": cid, "status": "partial" if not items else "ready",
              "item_count": len(rows), "answer_skeleton": action,
              "uncertainty": [] if items else ["case.json 未识别到结构化问题，须人工核对 task.md"],
              "artifacts": {"question_list": "question_list.md", "answer": "answer.md"}}
    with open(os.path.join(outdir, "question_list.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if items else 1


if __name__ == "__main__":
    sys.exit(main())
