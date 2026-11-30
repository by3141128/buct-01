#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""polish_check.py — 学术润色保真校验（纯 Python3 标准库）。

读取工作目录下的 polish.json（结构：before, after, changes[{before, after, reason, ...}]），
检查：
  1. 数字/单位/引用标记在 after 中未增未减；
  2. changes 每条有非空 reason，且每条 before 能在原文中找到（不臆造改动）；
  3. after 不含 TODO/占位符；
  4. after 与 before 长度差异在可解释范围内（默认 ±40%）。

用法：
  python3 polish_check.py [polish.json 所在目录] [输出目录]
  默认两目录均为当前工作目录。

输出：
  validation.json — 逐条检查项与结果
  result.json     — {case_id, status, sources, uncertainty, change_records, ...}
退出码：0 = ok/partial，1 = fail，2 = 输入无法解析。
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

# 数字（含小数、百分数、科学计数、千分位）
NUMBER_RE = re.compile(r"\d[\d,]*\.?\d*(?:[eE][+-]?\d+)?%?")
# 常见单位（紧随数字或独立出现的符号/缩写）
UNIT_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:°C|K|MPa|GPa|kPa|Pa|mol/L|mol|mmol|mM|μM|uM|nM|g/L|mg/mL|mg|μg|ug|kg|g|"
    r"mL|μL|uL|L|cm|mm|μm|um|nm|km|m/s|s|ms|min|h|Hz|kHz|MHz|eV|keV|MeV|J|kJ|W|kW|"
    r"V|mV|A|mA|Ω|wt%|at%|vol%|mol%|ppm|ppb|rpm|bar|atm|%))"
)
# 引用标记：[1]、[1,2]、[1-3]、(Author, 2020)、Fig. 2、Figure 3、Table 1、式(3)、Eq. (2)
CITATION_RES = [
    re.compile(r"\[\d+(?:\s*[,\-–]\s*\d+)*\]"),
    re.compile(r"\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,\s*\d{4}[a-z]?\)"),
    re.compile(r"\b(?:Fig\.?|Figure|Table|Eq\.?|Equation|Section|Sec\.|Algorithm)\s*\(?\d+[a-z]?(?:\.\d+)*\)?"),
    re.compile(r"式\s*\(\s*\d+\s*\)|图\s*\d+|表\s*\d+|第\s*\d+\s*[章节]"),
]
PLACEHOLDER_RE = re.compile(
    r"TODO|FIXME|XXX+|\?\?\?|\[待补\]|\[待填\]|<占位>|placeholder|TBD", re.IGNORECASE
)

MAX_LEN_RATIO = 0.40  # after/before 长度差异上限


def collect(patterns, text):
    """返回排序后的多重集合（计数列表），用于不增不减比较。"""
    out = []
    for pat in patterns:
        out.extend(m.group(0) for m in pat.finditer(text))
    return sorted(out)


def diff_multiset(before_items, after_items):
    """返回 (after 中新增, after 中丢失)。"""
    b = list(before_items)
    added = []
    for it in after_items:
        if it in b:
            b.remove(it)
        else:
            added.append(it)
    return added, b  # b 中剩余即丢失项


def main():
    work_dir = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
    out_dir = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else work_dir
    os.makedirs(out_dir, exist_ok=True)

    polish_path = os.path.join(work_dir, "polish.json")
    validation = {
        "case_id": None,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "checks": [],
        "passed": True,
    }
    result = {
        "case_id": None,
        "status": "fail",
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "summary": {},
    }

    def check(name, ok, level, detail):
        validation["checks"].append(
            {"name": name, "ok": bool(ok), "level": level, "detail": detail}
        )
        if not ok and level == "error":
            validation["passed"] = False

    # ---------- 读取输入 ----------
    try:
        with open(polish_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        check("input_readable", False, "error", "找不到 polish.json：%s" % polish_path)
        result["uncertainty"].append("polish.json 缺失，无法校验")
        _write(out_dir, validation, result)
        return 2
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        check("input_readable", False, "error", "polish.json 解析失败：%s" % e)
        result["uncertainty"].append("polish.json 不是合法 UTF-8 JSON")
        _write(out_dir, validation, result)
        return 2
    check("input_readable", True, "info", "polish.json 读取并解析成功")

    case_id = data.get("case_id")
    before = data.get("before")
    after = data.get("after")
    changes = data.get("changes")
    validation["case_id"] = case_id
    result["case_id"] = case_id
    result["sources"] = data.get("sources") or ["polish.json"]
    if isinstance(data.get("uncertainty"), list):
        result["uncertainty"].extend(str(u) for u in data["uncertainty"])

    # ---------- 结构检查 ----------
    structural_ok = True
    if not isinstance(before, str) or not before.strip():
        check("field_before", False, "error", "缺少非空 before 字段")
        structural_ok = False
    else:
        check("field_before", True, "info", "before 长度 %d 字符" % len(before))
    if not isinstance(after, str) or not after.strip():
        check("field_after", False, "error", "缺少非空 after 字段")
        structural_ok = False
    else:
        check("field_after", True, "info", "after 长度 %d 字符" % len(after))
    if not isinstance(changes, list):
        check("field_changes", False, "error", "changes 必须是数组")
        structural_ok = False
        changes = []
    else:
        check("field_changes", True, "info", "changes 共 %d 条" % len(changes))

    if structural_ok:
        # ---------- 1. 数字/单位/引用不变 ----------
        num_added, num_lost = diff_multiset(
            collect([NUMBER_RE], before), collect([NUMBER_RE], after)
        )
        check(
            "numbers_unchanged",
            not num_added and not num_lost,
            "error",
            "数字新增 %s；丢失 %s" % (num_added or "无", num_lost or "无"),
        )
        unit_added, unit_lost = diff_multiset(
            collect([UNIT_RE], before), collect([UNIT_RE], after)
        )
        check(
            "units_unchanged",
            not unit_added and not unit_lost,
            "error",
            "单位新增 %s；丢失 %s" % (unit_added or "无", unit_lost or "无"),
        )
        cite_added, cite_lost = diff_multiset(
            collect(CITATION_RES, before), collect(CITATION_RES, after)
        )
        check(
            "citations_unchanged",
            not cite_added and not cite_lost,
            "error",
            "引用标记新增 %s；丢失 %s" % (cite_added or "无", cite_lost or "无"),
        )

        # ---------- 2. changes 每条有 reason，before 可在原文找到 ----------
        bad_reason, not_in_source = [], []
        records = []
        for i, ch in enumerate(changes):
            if not isinstance(ch, dict):
                bad_reason.append(i)
                continue
            cb = ch.get("before", "")
            ca = ch.get("after", "")
            reason = ch.get("reason", "")
            ctype = ch.get("type", "未标注")
            if not isinstance(reason, str) or not reason.strip():
                bad_reason.append(i)
            if isinstance(cb, str) and cb.strip() and cb not in before:
                not_in_source.append(i)
            records.append(
                {
                    "index": i,
                    "type": ctype,
                    "before": cb,
                    "after": ca,
                    "reason": reason,
                }
            )
        check(
            "changes_have_reason",
            not bad_reason,
            "error",
            "缺少 reason 的条目索引：%s" % (bad_reason or "无"),
        )
        check(
            "changes_traceable_to_source",
            not not_in_source,
            "error",
            "before 不在原文中的条目索引（疑似臆造改动）：%s" % (not_in_source or "无"),
        )
        result["change_records"] = records

        # ---------- 3. 占位符 ----------
        ph = PLACEHOLDER_RE.findall(after)
        check(
            "no_placeholders",
            not ph,
            "error",
            "after 中发现占位符/TODO：%s" % (sorted(set(ph)) or "无"),
        )

        # ---------- 4. 长度差异可解释 ----------
        lb, la = len(before), len(after)
        ratio = abs(la - lb) / max(lb, 1)
        len_ok = ratio <= MAX_LEN_RATIO
        check(
            "length_drift_explainable",
            len_ok,
            "warning",
            "长度变化 %.1f%%（阈值 %.0f%%）；changes %d 条"
            % (ratio * 100, MAX_LEN_RATIO * 100, len(changes)),
        )
        result["summary"] = {
            "before_chars": lb,
            "after_chars": la,
            "length_change_pct": round(ratio * 100, 2),
            "change_count": len(changes),
        }
        if len(changes) == 0 and before != after:
            check(
                "no_unrecorded_changes",
                False,
                "warning",
                "before 与 after 不同但 changes 为空，存在未记录改动",
            )
        else:
            check("no_unrecorded_changes", True, "info", "改动均已记录或文本未变")

    # ---------- 汇总状态 ----------
    errors = [c for c in validation["checks"] if not c["ok"] and c["level"] == "error"]
    warnings = [c for c in validation["checks"] if not c["ok"] and c["level"] == "warning"]
    if errors:
        result["status"] = "fail"
        result["uncertainty"].append(
            "校验未通过：%s，需返修后复检" % "；".join(c["name"] for c in errors)
        )
    elif warnings or result["uncertainty"]:
        result["status"] = "partial"
        if warnings:
            result["uncertainty"].append(
                "存在警告：%s" % "；".join(c["name"] for c in warnings)
            )
    else:
        result["status"] = "ok"

    _write(out_dir, validation, result)
    return 1 if result["status"] == "fail" else 0


def _write(out_dir, validation, result):
    with open(os.path.join(out_dir, "validation.json"), "w", encoding="utf-8") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("[polish_check] status=%s -> %s" % (result["status"], out_dir))


if __name__ == "__main__":
    sys.exit(main())
