#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""将 notes.json 渲染为一页纸笔记、来源映射和结构化结果。

仅使用 Python 3 标准库。即使 notes.json 缺失、损坏或字段不全，也会尽量
生成三个产物；缺失内容写为 missing 并附 note，不推测论文内容或来源。
"""
import argparse
import hashlib
import json
import os
import sys

EXPECTED = (
    ("question", "研究问题", 1),
    ("method", "方法", 1),
    ("results", "三条主要结果", 3),
    ("limitations", "两条局限", 2),
    ("extensions", "一条可延伸方向", 1),
)
PLACEHOLDERS = {"", "todo", "tbd", "n/a", "待定", "占位", "xxx"}
DEFAULT_CONTRACT = {
    "artifacts": ["notes.md", "source_map.md", "result.json"],
    "required_note_fields": [
        "question", "method", "results[3]", "limitations[2]", "extensions[1]"
    ],
    "contract_source": "skill_default",
}


def norm(value):
    return " ".join(str(value).strip().lower().split())


def scalar_text(value):
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value).strip()
    return ""


def read_json(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    return json.loads(raw.decode("utf-8")), raw


def md(value):
    """防止表格/列表被输入中的换行或竖线破坏。"""
    return str(value).replace("\r\n", " ").replace("\r", " ").replace(
        "\n", " ").replace("|", "\\|").strip()


def add_issue(issues, message):
    if message not in issues:
        issues.append(message)


def add_note(item, message):
    old = scalar_text(item.get("note"))
    if old:
        if message not in old:
            item["note"] = old + "；" + message
    else:
        item["note"] = message


def missing_item(reason, original=None):
    item = dict(original) if isinstance(original, dict) else {}
    item["text"] = "missing"
    source = scalar_text(item.get("source"))
    if norm(source) in PLACEHOLDERS or norm(source) == "missing":
        item["source"] = "missing"
    add_note(item, reason)
    return item


def normalize_notes(notes, read_error, issues):
    """返回固定八条；保留原文字段，不补写论文事实。"""
    rows = []
    counts = {}
    usable = 0
    source_rows = []

    for field, _title, wanted in EXPECTED:
        if read_error is not None:
            raw_items = []
            shape_error = None
        elif field in ("question", "method"):
            value = notes.get(field)
            raw_items = [value] if isinstance(value, dict) else []
            shape_error = None if isinstance(value, dict) else (
                "%s 缺失或不是对象" % field
            )
        else:
            value = notes.get(field)
            raw_items = value if isinstance(value, list) else []
            shape_error = None if isinstance(value, list) else (
                "%s 缺失或不是数组" % field
            )

        counts[field] = len(raw_items)
        if shape_error:
            add_issue(issues, shape_error + "，对应条目已标 missing")
        if len(raw_items) != wanted:
            add_issue(
                issues,
                "%s 应有 %d 条，实际 %d 条" % (field, wanted, len(raw_items)),
            )
        if len(raw_items) > wanted:
            add_issue(issues, "%s 的超出条目未渲染，请在 notes.json 中归并" % field)

        for index in range(wanted):
            tag = "%s[%d]" % (field, index)
            if read_error is not None:
                item = missing_item("无法读取 notes.json：" + read_error)
            elif index >= len(raw_items):
                reason = shape_error or "notes.json 未提供该条"
                item = missing_item(reason + "；无法从现有输入确认")
            elif not isinstance(raw_items[index], dict):
                item = missing_item("该条不是 JSON 对象，无法读取")
            else:
                item = dict(raw_items[index])
                text = scalar_text(item.get("text"))
                source = scalar_text(item.get("source"))
                if norm(text) in PLACEHOLDERS or norm(text) == "missing":
                    item = missing_item(
                        "text 为空、为占位符或标为 missing；请回原文核查", item
                    )
                else:
                    item["text"] = text
                    usable += 1
                    if not source or norm(source) in PLACEHOLDERS or norm(source) == "missing":
                        item["source"] = "missing"
                        add_note(item, "source 缺失或不可读；该结论尚不可核验")
                        add_issue(issues, tag + " 缺少有效 source")
                    else:
                        item["source"] = source

            item["text"] = scalar_text(item.get("text")) or "missing"
            item["source"] = scalar_text(item.get("source")) or "missing"
            if norm(item["text"]) == "missing":
                if not scalar_text(item.get("note")):
                    add_note(item, "内容缺失，原因未说明")
                add_issue(issues, tag + " 为 missing：" + scalar_text(item.get("note")))

            rows.append((field, tag, item))
            if norm(item["source"]) != "missing" and norm(item["source"]) not in PLACEHOLDERS:
                source_rows.append({"item": tag, "source": item["source"]})

    return rows, counts, usable, source_rows


def render_markdown(rows):
    lines = [
        "# 论文结构化笔记（一页纸）",
        "",
        "> `missing` 表示输入缺失或不可读；原因见对应 `note`，不作推测补全。",
        "",
    ]
    for field, title, _wanted in EXPECTED:
        lines.extend(["## " + title, ""])
        for row_field, _tag, item in rows:
            if row_field != field:
                continue
            lines.append("- " + md(item["text"]))
            lines.append("  - source: " + md(item["source"]))
            if scalar_text(item.get("note")):
                lines.append("  - note: " + md(item["note"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_source_map(rows):
    lines = [
        "# 结论—来源映射",
        "",
        "| 条目 | 结论 | 来源段落 | note |",
        "|---|---|---|---|",
    ]
    for _field, tag, item in rows:
        lines.append("| %s | %s | %s | %s |" % (
            md(tag), md(item["text"]), md(item["source"]),
            md(scalar_text(item.get("note"))),
        ))
    lines.extend([
        "",
        "> 来源锚点必须指向实际材料中的章节、段落、页码、图表或字段；`missing` 不可当作来源。",
        "",
    ])
    return "\n".join(lines)


def optional_metadata(value, field, issues):
    raw = value.get(field, []) if isinstance(value, dict) else []
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        add_issue(issues, "notes.json 的 %s 不是数组，未并入 result.json" % field)
        return []
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notes", required=True, help="输入 notes.json")
    parser.add_argument("--outdir", default="/app/output", help="产物目录")
    parser.add_argument("--case", default=None, help="可选 case.json，用于 case_id 和原 output_contract")
    parser.add_argument("--case-id", default=None, help="显式 case_id；优先于 case/notes")
    parser.add_argument("--validation", default=None, help="可选 notes_audit.py 生成的最新 validation.json")
    args = parser.parse_args()

    issues = []
    notes = {}
    notes_raw = b""
    read_error = None
    try:
        loaded, notes_raw = read_json(args.notes)
        if not isinstance(loaded, dict):
            read_error = "顶层不是 JSON 对象"
        else:
            notes = loaded
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        read_error = str(exc)

    case = {}
    if args.case:
        try:
            case, _ = read_json(args.case)
            if not isinstance(case, dict):
                add_issue(issues, "case.json 顶层不是对象，无法读取案例元数据")
                case = {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            add_issue(issues, "无法读取 case.json：" + str(exc))

    validation = None
    validation_overall = "missing"
    if args.validation:
        try:
            validation, _ = read_json(args.validation)
            if not isinstance(validation, dict):
                add_issue(issues, "validation.json 顶层不是对象")
                validation = None
            else:
                validation_overall = scalar_text(validation.get("overall")) or "missing"
                if validation_overall != "PASS":
                    add_issue(issues, "notes_audit.py 尚未 PASS，请按 validation.json 修复")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            add_issue(issues, "无法读取 validation.json：" + str(exc))
    else:
        add_issue(issues, "尚未合并 notes_audit.py 校验结果；最终成稿须重跑校验并传入 --validation")

    if read_error is not None:
        add_issue(issues, "无法读取 notes.json：" + read_error)
    rows, counts, usable, sources = normalize_notes(notes, read_error, issues)

    case_id = args.case_id or scalar_text(case.get("case_id")) or scalar_text(
        notes.get("case_id")
    ) or "unknown"
    if case_id == "unknown":
        add_issue(issues, "case_id 缺失，暂记为 unknown")

    if "output_contract" in case:
        output_contract = case["output_contract"]
    elif "output_contract" in notes:
        output_contract = notes["output_contract"]
    else:
        output_contract = DEFAULT_CONTRACT
        add_issue(issues, "未读到原 output_contract；result.json 使用 Skill 默认产物契约并明确标记")

    uncertainty = optional_metadata(notes, "uncertainty", issues)
    uncertainty.extend(issues)
    prior_changes = optional_metadata(notes, "change_records", issues)
    # optional_metadata 可能在 extend 之后追加 issue，确保该问题也进入 uncertainty。
    for issue in issues:
        if issue not in uncertainty:
            uncertainty.append(issue)

    if read_error is not None or usable == 0:
        status = "unable"
    elif issues:
        status = "partial"
    else:
        status = "success"

    result = {
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": prior_changes + [{
            "action": "render_notes",
            "script": "render_notes.py",
            "notes_sha256": hashlib.sha256(notes_raw).hexdigest() if notes_raw else "missing",
            "item_counts": counts,
            "validation_overall": validation_overall,
            "generated": ["notes.md", "source_map.md", "result.json"],
        }],
        "output_contract": output_contract,
        "validation": {
            "overall": validation_overall,
            "checks": len(validation.get("checks", [])) if validation and isinstance(validation.get("checks"), list) else 0,
        },
    }

    try:
        os.makedirs(args.outdir, exist_ok=True)
        outputs = {
            "notes.md": render_markdown(rows),
            "source_map.md": render_source_map(rows),
            "result.json": json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        }
        for filename, content in outputs.items():
            with open(os.path.join(args.outdir, filename), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
    except OSError as exc:
        print("ERROR: 无法写入产物：%s" % exc, file=sys.stderr)
        return 1

    print("status=%s notes_md=notes.md source_map=source_map.md result=result.json" % status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
