#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""notes_audit.py — 结构化论文笔记校验脚本（纯 Python3 标准库）。

读取 notes.json（结构见 SKILL.md）：
  {"question": {...}, "method": {...},
   "results": [...x3], "limitations": [...x2], "extensions": [...x1]}
  每项含 "text" 与 "source" 字段。

检查：
  1. 各要素数量（results==3, limitations==2, extensions==1, question/method 存在）
  2. 每条有非空 text（空串/TODO/占位符视为无结论）与 source 字段
  3. 若提供材料索引（--index，含 "sources" 列表），非 missing 的 source
     必须能在索引中精确命中（否则报 FAIL，不臆造来源）
  4. 无空结论：missing 占位须带 note 说明原因

输出（写入 --outdir）：
  validation.json 逐条检查结果
  result.json      {"case_id","status","sources","uncertainty","change_records"}

用法：
  python3 notes_audit.py --notes notes.json [--index materials_index.json]
                         --outdir . [--case-id CASE_ID]
退出码：0=PASS, 2=FAIL（校验未通过）, 3=输入错误
"""
import argparse
import json
import os
import sys

EXPECTED = {"question": 1, "method": 1, "results": 3,
            "limitations": 2, "extensions": 1}
PLACEHOLDERS = {"", "todo", "tbd", "n/a", "待定", "占位", "xxx"}


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print("ERROR: cannot load %s: %s" % (path, e), file=sys.stderr)
        sys.exit(3)


def norm(s):
    return " ".join(str(s).strip().lower().split())


def check():
    ap = argparse.ArgumentParser()
    ap.add_argument("--notes", required=True, help="notes.json 路径")
    ap.add_argument("--index", default=None, help="材料索引 JSON（可选，含 sources 列表）")
    ap.add_argument("--outdir", default=".", help="输出目录")
    ap.add_argument("--case-id", default="unknown")
    args = ap.parse_args()

    notes = load_json(args.notes)
    if not isinstance(notes, dict):
        print("ERROR: notes.json 顶层必须是对象", file=sys.stderr)
        sys.exit(3)

    index = None
    if args.index:
        idx = load_json(args.index)
        raw = idx.get("sources", []) if isinstance(idx, dict) else []
        index = {norm(s) for s in raw}

    checks = []
    sources_used = []

    def emit(item, name, field, ok, msg):
        checks.append({"item": item, "field": field,
                       "status": "PASS" if ok else "FAIL", "detail": msg})

    for field, want in EXPECTED.items():
        val = notes.get(field)
        if field in ("question", "method"):
            items = [val] if isinstance(val, dict) else []
        else:
            items = val if isinstance(val, list) else []
        emit(field, field, "count", len(items) == want,
             "expected %d, got %d" % (want, len(items)))
        for i, it in enumerate(items):
            tag = "%s[%d]" % (field, i)
            if not isinstance(it, dict):
                emit(tag, field, "shape", False, "条目必须是对象")
                continue
            text = str(it.get("text", "")).strip()
            src = str(it.get("source", "")).strip()
            is_missing = norm(text) == "missing"
            # 非空结论 / missing 需说明
            ok_text = bool(text) and norm(text) not in PLACEHOLDERS
            emit(tag, field, "text", ok_text, "text empty or placeholder" if not ok_text else text[:60])
            if is_missing:
                emit(tag, field, "missing_note", bool(str(it.get("note", "")).strip()),
                     "missing 条目需 note 说明原因")
                continue
            ok_src = bool(src) and norm(src) not in PLACEHOLDERS and norm(src) != "missing"
            emit(tag, field, "source", ok_src, "source empty or placeholder" if not ok_src else src)
            if ok_src:
                sources_used.append({"item": tag, "source": src})
                if index is not None:
                    emit(tag, field, "source_in_index", norm(src) in index,
                         "source not found in materials index" if norm(src) not in index else "found")

    fails = [c for c in checks if c["status"] == "FAIL"]
    status = "success" if not fails else ("partial" if checks and any(
        c["status"] == "PASS" for c in checks) else "unable")

    os.makedirs(args.outdir, exist_ok=True)
    validation = {
        "case_id": args.case_id,
        "overall": "PASS" if not fails else "FAIL",
        "checks": checks,
        "index_checked": index is not None,
        "missing_index_note": ("未提供材料索引，已跳过 source 可回链检查"
                               if index is None else None),
    }
    with open(os.path.join(args.outdir, "validation.json"), "w", encoding="utf-8") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2)

    uncertainty = []
    if index is None:
        uncertainty.append("未提供材料索引，source 可回链性未核验")
    n_missing = sum(1 for c in checks if c["field"] == "missing_note" and c["status"] == "PASS")
    if n_missing:
        uncertainty.append("%d 条要素在原文未报告，已标 missing" % n_missing)

    result = {
        "case_id": args.case_id,
        "status": status,
        "sources": sources_used,
        "uncertainty": uncertainty,
        "change_records": [{
            "action": "notes_audit",
            "script": os.path.basename(__file__),
            "notes": os.path.abspath(args.notes),
            "fails": len(fails),
        }],
    }
    with open(os.path.join(args.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("overall=%s fails=%d" % (validation["overall"], len(fails)))
    sys.exit(0 if not fails else 2)


if __name__ == "__main__":
    check()
