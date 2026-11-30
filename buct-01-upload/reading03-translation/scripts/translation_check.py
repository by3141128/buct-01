#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
translation_check.py — 文献翻译回译自检脚本（纯 Python3 标准库，离线）。

读取 translation.json（结构自定）：
{
  "source": "<原文全文>",
  "translation": "<译文全文>",
  "glossary": [{"source": "yield", "target": "产率"}, ...]   # 可省略
}

检查项：
1. 数字/百分比/单位是否原样保留（FAIL 级）；
2. glossary 术语是否统一执行（FAIL/WARN 级）；
3. 是否有明显漏译段（按句子数/长度启发式，WARN 级）；
4. 是否存在未解释新增（译文中出现原文没有的数字，FAIL 级）。

输出：
- <outdir>/validation.json：逐项问题明细；
- <outdir>/result.json：含 case_id / status / sources / uncertainty / change_records。

退出码：0=成功完成检查（即使发现问题）；2=输入错误。
"""
import argparse
import json
import os
import re
import sys

# 常见单位（含组合），长单位在前避免短匹配截断
UNITS = [
    "mol/L", "mg/mL", "g/mL", "mL/min", "kg/m3", "g/cm3",
    "kPa", "MPa", "GPa", "Pa", "bar", "atm", "mmHg",
    "kJ/mol", "J/mol", "kJ", "kcal", "eV", "MeV", "keV",
    "nm", "µm", "um", "mm", "cm", "km", "m",
    "mg", "µg", "ug", "kg", "g",
    "mL", "µL", "uL", "L",
    "mol", "mmol", "µmol", "umol",
    "wt%", "vol%", "mol%",
    "mM", "nM", "µM", "uM",
    "h", "min", "s", "ms",
    "rpm", "Hz", "kHz", "MHz",
    "K", "°C", "℃", "K",
    "V", "mV", "A", "mA", "W", "kW",
]
# 纯数字正则：可带千分位/小数/科学计数；范围 "10-20" 拆为两个数字分别比对
PURE_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?")
SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?\.])\s+|[\n\r]+")
CJK_RE = re.compile(r"[一-鿿]")


def extract_numbers(text):
    """提取文本中的数字记号（规范化：去千分位逗号），返回多重集合列表。"""
    return [t.replace(",", "") for t in PURE_NUM_RE.findall(text)]


def extract_units(text):
    """提取文本中出现过的单位符号集合。"""
    found = set()
    for u in UNITS:
        if re.search(r"(?<![A-Za-zµ°])" + re.escape(u) + r"(?![A-Za-z])", text):
            found.add(u)
    if "%" in text:
        found.add("%")
    return found


def split_sentences(text):
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text) if p.strip()]
    return parts


def text_len(text):
    """有效长度：CJK 按字计，其余按词计，避免中英长度不可比。"""
    cjk = len(CJK_RE.findall(text))
    words = len(re.findall(r"[A-Za-z0-9]+", CJK_RE.sub(" ", text)))
    return cjk + words


def check(data):
    issues = []  # {level, type, detail}
    source = data["source"]
    translation = data["translation"]
    glossary = data.get("glossary") or []

    # 1) 数字/百分比/单位保真
    src_nums = extract_numbers(source)
    tgt_nums = extract_numbers(translation)
    src_counts = {}
    for n in src_nums:
        src_counts[n] = src_counts.get(n, 0) + 1
    tgt_counts = {}
    for n in tgt_nums:
        tgt_counts[n] = tgt_counts.get(n, 0) + 1
    for n, c in src_counts.items():
        if tgt_counts.get(n, 0) < c:
            issues.append({
                "level": "FAIL", "type": "number_missing",
                "detail": "原文数字记号 %r 出现 %d 次，译文仅 %d 次" % (n, c, tgt_counts.get(n, 0)),
            })
    # 4) 未解释新增：译文中原文没有的数字
    for n, c in tgt_counts.items():
        if src_counts.get(n, 0) < c:
            issues.append({
                "level": "FAIL", "type": "number_added",
                "detail": "译文数字记号 %r 为原文未有的新增（译文 %d 次 / 原文 %d 次）"
                          % (n, c, src_counts.get(n, 0)),
            })
    src_units = extract_units(source)
    tgt_units = extract_units(translation)
    for u in sorted(src_units - tgt_units):
        issues.append({
            "level": "FAIL", "type": "unit_missing",
            "detail": "原文单位 %r 未在译文中出现" % u,
        })

    # 2) 术语一致性
    for entry in glossary:
        if not isinstance(entry, dict):
            issues.append({
                "level": "WARN", "type": "glossary_entry_invalid",
                "detail": "术语表条目不是对象，已跳过: %r" % (entry,),
            })
            continue
        s = (entry.get("source") or "").strip()
        t = (entry.get("target") or "").strip()
        if not s or not t:
            continue
        s_hits = len(re.findall(re.escape(s), source, flags=re.IGNORECASE))
        if s_hits == 0:
            issues.append({
                "level": "WARN", "type": "glossary_term_absent_in_source",
                "detail": "术语 %r 未在原文出现，术语表条目可能多余" % s,
            })
            continue
        t_hits = translation.count(t)
        if t_hits == 0:
            issues.append({
                "level": "FAIL", "type": "glossary_target_missing",
                "detail": "术语 %r 在原文出现 %d 次，但目标译名 %r 在译文出现 0 次"
                          % (s, s_hits, t),
            })
        elif t_hits < s_hits:
            issues.append({
                "level": "WARN", "type": "glossary_target_underused",
                "detail": "术语 %r 原文 %d 次 / 译名 %r 译文 %d 次，可能有不一致译法"
                          % (s, s_hits, t, t_hits),
            })

    # 3) 漏译启发式：句数与长度
    src_sents = split_sentences(source)
    tgt_sents = split_sentences(translation)
    if len(tgt_sents) < max(1, int(len(src_sents) * 0.7)):
        issues.append({
            "level": "WARN", "type": "possible_omission_sentence_count",
            "detail": "原文约 %d 句，译文约 %d 句（<70%%），疑似漏译" % (len(src_sents), len(tgt_sents)),
        })
    sl, tl = text_len(source), text_len(translation)
    if sl > 0 and tl < sl * 0.5:
        issues.append({
            "level": "WARN", "type": "possible_omission_length",
            "detail": "译文有效长度 %d 不足原文 %d 的 50%%，疑似漏译" % (tl, sl),
        })
    if tl > sl * 3:
        issues.append({
            "level": "WARN", "type": "possible_addition_length",
            "detail": "译文有效长度 %d 超过原文 %d 的 3 倍，疑似未解释新增" % (tl, sl),
        })

    return issues


def main():
    ap = argparse.ArgumentParser(description="文献翻译回译自检（离线，标准库）")
    ap.add_argument("--input", required=True, help="translation.json 路径")
    ap.add_argument("--outdir", default=".", help="输出目录")
    ap.add_argument("--case-id", default=None, help="案例 ID，缺省取输入文件中的 case_id 或 'unknown'")
    args = ap.parse_args()

    try:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print("输入错误：无法读取/解析 %s: %s" % (args.input, e), file=sys.stderr)
        return 2

    missing = [k for k in ("source", "translation") if not isinstance(data.get(k), str) or not data.get(k).strip()]
    if missing:
        print("输入错误：translation.json 缺少非空字段: %s" % ", ".join(missing), file=sys.stderr)
        return 2
    if not isinstance(data.get("glossary", []), list):
        print("输入错误：glossary 必须是列表", file=sys.stderr)
        return 2

    case_id = args.case_id or data.get("case_id") or "unknown"
    issues = check(data)
    fails = [i for i in issues if i["level"] == "FAIL"]
    warns = [i for i in issues if i["level"] == "WARN"]
    status = "success" if not fails else "partial"

    os.makedirs(args.outdir, exist_ok=True)
    validation = {
        "case_id": case_id,
        "checker": "translation_check.py",
        "summary": {"fail": len(fails), "warn": len(warns), "pass": not issues},
        "issues": issues,
    }
    result = {
        "case_id": case_id,
        "status": status if issues else "success",
        "sources": ["translation.json: source / translation / glossary 字段", "原文（source 字段）"],
        "uncertainty": [i["detail"] for i in warns] +
                       ["自检为启发式规则，WARN/FAIL 项需人工确认"] if issues else [],
        "change_records": [],
        "output_contract": {
            "validation_file": "validation.json",
            "result_file": "result.json",
            "checks": ["number_unit_fidelity", "glossary_consistency",
                       "omission_heuristic", "unexplained_addition"],
        },
    }
    vpath = os.path.join(args.outdir, "validation.json")
    rpath = os.path.join(args.outdir, "result.json")
    with open(vpath, "w", encoding="utf-8") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2)
    with open(rpath, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("检查完成：FAIL=%d WARN=%d -> %s, %s" % (len(fails), len(warns), vpath, rpath))
    return 0


if __name__ == "__main__":
    sys.exit(main())
