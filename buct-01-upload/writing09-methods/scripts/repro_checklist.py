#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
repro_checklist.py — 可复现六要素核对清单脚本（纯 Python3 标准库）。

对 method.json 与已渲染的 methods.md 做机械核对，检查六要素是否齐全且带 source：
  1. 环境/软件版本
  2. 随机种子
  3. 数据版本与划分
  4. 基线对象与版本
  5. 评价指标
  6. 失败场景

规则：
  - 只做机械核对，不生成、不补造任何科学数值；
  - 某要素整个小节/条目不存在 → 标 `missing`；
  - 要素存在，但取值缺失、含占位符、缺来源，或 methods.md 未能对齐（章节缺失、
    章节被标 missing、取值未出现在成稿中）→ 标 `需人工确认`；
  - 同时读取 methods.md，把 method.json 与成稿做交叉核对，防止“有中间结构但没写进稿子”。

输出：
  - repro_checklist.md  面向作者的可读核对清单
  - repro_report.json   结构化核对结果
  - result.json         合并 case.json 的 output_contract 与 case_id，追加 repro_summary，
                        与 render_method.py / method_audit.py 的 result.json 闭环合并

依赖：仅 Python3 标准库（argparse / json / os / re / sys / datetime）。

用法：
  python3 repro_checklist.py --method /app/work/method.json \
      --methods-md /app/output/methods.md \
      --case /input/case.json --out-dir /app/output
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# 占位符识别。命中即视为“未完成”，不作为真实数值使用。
# ---------------------------------------------------------------------------
STRONG_PLACEHOLDER_RE = re.compile(
    r"(?i)\b(todo|tbd|fixme|placeholder|xxx)\b|待补|待补充|待确认|待定|待填|缺失|未填"
)
WEAK_PLACEHOLDER_RE = re.compile(r"(?i)\bunknown\b|？|\?")
EMPTY_RE = re.compile(r"^\s*$")

# 可复现六要素（本脚本核对对象）
SIX_ELEMENTS = [
    "环境/软件版本",
    "随机种子",
    "数据版本与划分",
    "基线对象与版本",
    "评价指标",
    "失败场景",
]

# 关键词集合（均先经 normalize_key 归一化后再比较）
ENV_KEYS = {
    "environment", "env", "software", "software_version", "software_versions",
    "requirements", "dependencies", "dependency", "python", "python_version",
    "torch", "torch_version", "pytorch", "framework", "framework_version",
    "library", "libraries", "runtime", "runtime_version", "os",
    "operating_system", "code_version", "code_versions", "commit",
    "commit_hash", "git_commit",
}
SEED_KEYS = {"random_seed", "seed", "randomseed", "random_seeds", "seed_value", "seeds"}
METRIC_KEYS = {
    "metric", "metrics", "evaluation", "evaluation_metric", "eval_metric",
    "primary_metric", "main_metric", "score", "accuracy", "f1", "auc",
    "bleu", "rouge",
}

# 各要素在 methods.md 中应出现的章节锚点（命中任一即可视为“章节存在”）
MD_ANCHORS = {
    "环境/软件版本": ("## 实验设置", "### 复现清单", "## 可复现性与限制"),
    "随机种子": ("## 实验设置", "### 复现清单", "## 数据集与划分"),
    "数据版本与划分": ("## 数据集与划分",),
    "基线对象与版本": ("## 对照实验",),
    "评价指标": ("## 对照实验",),
    "失败场景": ("### 限制条件", "## 可复现性与限制"),
}

# 成稿中整节缺失的标记（render_method.py 的固定文案）
SECTION_MISSING_MARKERS = ("该节材料缺失", "复现清单材料缺失", "限制条件材料缺失")


def utc_now():
    """返回 UTC 时间字符串。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_str(value):
    """把任意值转成可读字符串。"""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def is_missing(value):
    """None、空白、或明显占位缺失标记视为缺失。"""
    if value is None:
        return True
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return True
        return s.lower() in ("missing", "none", "null", "n/a", "na")
    return False


def has_placeholder(value):
    """取值是否含占位符/疑问标记。"""
    if not isinstance(value, str):
        return False
    return bool(STRONG_PLACEHOLDER_RE.search(value) or WEAK_PLACEHOLDER_RE.search(value))


def normalize_key(s):
    """把 item/aspect/字段名归一化为可比对的 key。"""
    if s is None:
        return ""
    s = str(s).strip().lower()
    s = re.sub(r"[\s\-\./]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def dedup(items):
    """列表去重且保序（对字符串，strip 后比较）。"""
    out = []
    seen = set()
    for item in items:
        key = to_str(item).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(to_str(item))
    return out


# ---------------------------------------------------------------------------
# method.json 形态兼容（与 render/audit 保持一致）
# ---------------------------------------------------------------------------

def repro_items(repro):
    """复现清单兼容列表或字典两种形态。"""
    if isinstance(repro, list):
        return [r for r in repro if isinstance(r, dict)]
    if isinstance(repro, dict):
        items = []
        for key, value in repro.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("item", key)
                item.setdefault("id", key)
            else:
                item = {"id": key, "item": key, "value": value}
            items.append(item)
        return items
    return []


def setup_items(setup):
    """实验设置兼容列表或字典两种形态。"""
    if isinstance(setup, list):
        return [s for s in setup if isinstance(s, dict)]
    if isinstance(setup, dict):
        items = []
        for key, value in setup.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("aspect", key)
                item.setdefault("id", key)
            else:
                item = {"id": key, "aspect": key, "value": value}
            items.append(item)
        return items
    return []


def find_in_items(items, keys, key_field):
    """返回 key_field 命中所给 keys 的条目（保留原始条目）。"""
    found = []
    for entry in items:
        key = normalize_key(entry.get(key_field) or entry.get("id") or entry.get("name") or "")
        if key in keys:
            found.append(entry)
    return found


# ---------------------------------------------------------------------------
# 六要素抽取（只读取，不补造）
# ---------------------------------------------------------------------------

def check_environment(repro, setup):
    cands = find_in_items(repro, ENV_KEYS, "item") + find_in_items(setup, ENV_KEYS, "aspect")
    if not cands:
        return new_element("环境/软件版本", method_present=False)
    values = []
    sources = []
    issues = []
    placeholder = False
    for entry in cands:
        value = to_str(entry.get("value"))
        if not is_missing(value):
            values.append(value)
            if has_placeholder(value):
                placeholder = True
                issues.append("环境/软件版本条目取值含占位符/疑问标记，需人工确认")
            if is_missing(entry.get("source")):
                issues.append("环境/软件版本某条目缺少 source 定位")
            else:
                sources.append(to_str(entry.get("source")))
    if not values:
        issues.append("环境/软件版本取值缺失")
    return new_element("环境/软件版本", method_present=True,
                       value="；".join(dedup(values)) or None,
                       source="；".join(dedup(sources)) or None,
                       placeholder=placeholder, issues=issues,
                       rep_token=values[0] if values else None)


def check_seed(repro, setup, datasets):
    cands = find_in_items(repro, SEED_KEYS, "item") + find_in_items(setup, SEED_KEYS, "aspect")
    ds_seeds = []
    if isinstance(datasets, list):
        for ds in datasets:
            if isinstance(ds, dict) and not is_missing(ds.get("random_seed")):
                ds_seeds.append(ds)

    values = []
    sources = []
    issues = []
    placeholder = False
    for entry in cands:
        value = to_str(entry.get("value"))
        if not is_missing(value):
            values.append(value)
            if has_placeholder(value):
                placeholder = True
                issues.append("随机种子取值含占位符/疑问标记，需人工确认")
            if is_missing(entry.get("source")):
                issues.append("随机种子条目缺少 source 定位")
            else:
                sources.append(to_str(entry.get("source")))

    if not cands and ds_seeds:
        for ds in ds_seeds:
            values.append(to_str(ds.get("random_seed")))
            if is_missing(ds.get("source")):
                issues.append("数据集划分随机种子缺少 source 定位")
            else:
                sources.append(to_str(ds.get("source")))
        issues.append("随机种子仅见于数据集划分，未见全局训练/采样种子，需人工确认是否已固定全局种子")

    if not cands and not ds_seeds:
        return new_element("随机种子", method_present=False)
    if not values:
        issues.append("随机种子取值缺失")
    return new_element("随机种子", method_present=True,
                       value="；".join(dedup(values)) or None,
                       source="；".join(dedup(sources)) or None,
                       placeholder=placeholder, issues=issues,
                       rep_token=values[0] if values else None)


def check_data(datasets):
    if not isinstance(datasets, list) or not datasets:
        return new_element("数据版本与划分", method_present=False)
    issues = []
    parts = []
    sources = []
    first_token = None
    for i, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            issues.append("数据集第 %d 条不是对象，无法核对" % (i + 1))
            continue
        name = to_str(ds.get("name")) or "数据集[%d]" % (i + 1)
        version = ds.get("version")
        split = ds.get("split")
        if first_token is None:
            first_token = name
        parts.append("%s %s split=%s" % (
            name,
            to_str(version) if not is_missing(version) else "?",
            to_str(split) if not is_missing(split) else "?"))
        if is_missing(version):
            issues.append("%s 缺少数据版本（version）" % name)
        if is_missing(split):
            issues.append("%s 缺少划分比例（split）" % name)
        if is_missing(ds.get("source")):
            issues.append("%s 缺少 source 定位" % name)
        else:
            sources.append(to_str(ds.get("source")))
    return new_element("数据版本与划分", method_present=True, value="；".join(parts),
                       source="；".join(dedup(sources)) or None,
                       placeholder=False, issues=issues, rep_token=first_token)


def check_baselines(baselines):
    if not isinstance(baselines, list) or not baselines:
        return new_element("基线对象与版本", method_present=False)
    issues = []
    parts = []
    sources = []
    first_token = None
    for i, bl in enumerate(baselines):
        if not isinstance(bl, dict):
            issues.append("基线第 %d 条不是对象，无法核对" % (i + 1))
            continue
        name = to_str(bl.get("name") or bl.get("object")) or "基线[%d]" % (i + 1)
        version = bl.get("version")
        if first_token is None:
            first_token = name
        parts.append("%s %s" % (name, to_str(version) if not is_missing(version) else "?"))
        if is_missing(version):
            issues.append("%s 缺少基线对象版本（version）" % name)
        if is_missing(bl.get("source")):
            issues.append("%s 缺少 source 定位" % name)
        else:
            sources.append(to_str(bl.get("source")))
    return new_element("基线对象与版本", method_present=True, value="；".join(parts),
                       source="；".join(dedup(sources)) or None,
                       placeholder=False, issues=issues, rep_token=first_token)


def check_metric(method, baselines, setup, repro):
    values = []
    sources = []
    tokens = []
    issues = []
    section_present = bool(isinstance(baselines, list) and baselines)

    if isinstance(baselines, list):
        for i, bl in enumerate(baselines):
            if not isinstance(bl, dict):
                continue
            name = to_str(bl.get("name") or bl.get("object")) or "基线[%d]" % (i + 1)
            metric = bl.get("metric")
            if not is_missing(metric):
                values.append(to_str(metric))
                tokens.append(to_str(metric))
                if not is_missing(bl.get("source")):
                    sources.append(to_str(bl.get("source")))
                else:
                    issues.append("%s 的评价指标缺少 source 定位" % name)
            else:
                issues.append("%s 缺少评价指标（metric）" % name)

    # 兜底：实验设置 / 复现清单中的评价指标条目
    for entry in find_in_items(setup, METRIC_KEYS, "aspect") + find_in_items(repro, METRIC_KEYS, "item"):
        section_present = True
        if not is_missing(entry.get("value")):
            values.append(to_str(entry.get("value")))
            tokens.append(to_str(entry.get("value")))
            if not is_missing(entry.get("source")):
                sources.append(to_str(entry.get("source")))
            else:
                issues.append("评价指标条目缺少 source 定位")
        else:
            issues.append("评价指标条目取值缺失")

    # 兜底：顶层 metric(s)/evaluation 标量字段
    for key in ("metric", "metrics", "evaluation", "evaluation_metric"):
        raw = method.get(key)
        if raw is None:
            continue
        if isinstance(raw, (str, int, float, bool)):
            section_present = True
            if not is_missing(raw):
                values.append(to_str(raw))
                tokens.append(to_str(raw))
            else:
                issues.append("顶层字段 %s 取值缺失" % key)
        elif isinstance(raw, (dict, list)):
            section_present = True

    if not section_present:
        return new_element("评价指标", method_present=False)
    if not values:
        issues.append("未找到任何评价指标取值（metric），请作者确认评价指标")
    return new_element("评价指标", method_present=True,
                       value="；".join(dedup(values)) or None,
                       source="；".join(dedup(sources)) or None,
                       placeholder=False, issues=issues,
                       rep_token=tokens[0] if tokens else None)


def check_failure(limitations):
    if not isinstance(limitations, list) or not limitations:
        return new_element("失败场景", method_present=False)
    issues = []
    parts = []
    sources = []
    first_token = None
    for i, lim in enumerate(limitations):
        if not isinstance(lim, dict):
            issues.append("限制条件第 %d 条不是对象，无法核对" % (i + 1))
            continue
        lid = to_str(lim.get("id") or lim.get("name")) or "限制[%d]" % (i + 1)
        fs = lim.get("failure_scenario") or lim.get("失效场景")
        if first_token is None:
            first_token = to_str(fs) if not is_missing(fs) else None
        parts.append("%s: %s" % (lid, to_str(fs) if not is_missing(fs) else "?"))
        if is_missing(fs):
            issues.append("%s 缺少具体失效场景（failure_scenario）" % lid)
        elif has_placeholder(fs):
            issues.append("%s 的失效场景含占位符/疑问标记" % lid)
        if is_missing(lim.get("source")):
            issues.append("%s 缺少 source 定位" % lid)
        else:
            sources.append(to_str(lim.get("source")))
    return new_element("失败场景", method_present=True, value="；".join(parts),
                       source="；".join(dedup(sources)) or None,
                       placeholder=False, issues=issues, rep_token=first_token)


def new_element(element, method_present, value=None, source=None, placeholder=False,
                issues=None, rep_token=None):
    """构造一条要素核对结果（统一字段）。"""
    return {
        "id": "repro.%s" % {
            "环境/软件版本": "environment",
            "随机种子": "random_seed",
            "数据版本与划分": "data_split",
            "基线对象与版本": "baseline_version",
            "评价指标": "metric",
            "失败场景": "failure_scenario",
        }[element],
        "element": element,
        "method_present": bool(method_present),
        "value": to_str(value) if value is not None else None,
        "source": to_str(source) if source is not None else None,
        "source_present": not is_missing(source),
        "placeholder": bool(placeholder),
        "issues": list(issues or []),
        "rep_token": rep_token,
    }


def decide_status(method_present, issues):
    """要素整体缺失 → missing；存在但有缺口 → 需人工确认；否则 ok。"""
    if not method_present:
        return "missing"
    if issues:
        return "需人工确认"
    return "ok"


# ---------------------------------------------------------------------------
# methods.md 交叉核对
# ---------------------------------------------------------------------------

def block_after(md, heading):
    """返回从 heading 开始到下一个 ##/### 标题前的内容块；未找到返回 None。"""
    idx = md.find(heading)
    if idx < 0:
        return None
    tail = md[idx + len(heading):]
    m = re.search(r"\n#{2,3}\s", tail)
    end = idx + len(heading) + (m.start() if m else len(tail))
    return md[idx:end]


def md_check_for_element(md, element, rep_token):
    """返回 (md_present, md_match, note)。md_match ∈ ok/no_md/section_missing/value_not_found/n_a。"""
    if md is None:
        return False, "no_md", "methods.md 不存在或不可读，无法核对成稿对齐"

    anchors = MD_ANCHORS.get(element, ())
    anchor_hit = None
    for anchor in anchors:
        if anchor in md:
            anchor_hit = anchor
            break
    if anchor_hit is None:
        return True, "section_missing", "methods.md 未找到对应章节（%s）" % " / ".join(anchors)

    block = block_after(md, anchor_hit) or ""
    for marker in SECTION_MISSING_MARKERS:
        if marker in block:
            return True, "section_missing", "methods.md 中对应章节被标为 %s" % marker

    if rep_token and to_str(rep_token).strip():
        token = to_str(rep_token).strip()
        # 数值/名称可能带单位或表格分隔，做宽松匹配：取前 12 字符做子串比对
        hay = md
        if token not in hay and len(token) >= 4:
            short = token[:12]
            if short not in hay:
                return True, "value_not_found", "methods.md 未找到取值片段「%s」" % token[:40]
        elif token not in hay:
            return True, "value_not_found", "methods.md 未找到取值片段「%s」" % token[:40]
        return True, "ok", ""
    return True, "n_a", "该要素暂无代表性取值，仅核对到章节存在"


# ---------------------------------------------------------------------------
# result.json / output_contract 合并（与 render/audit 保持同一套逻辑）
# ---------------------------------------------------------------------------
STATUS_RANK = {"unknown": 0, "ok": 1, "partial": 2, "failed": 3}


def load_existing_result(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def worse_status(a, b):
    ra = STATUS_RANK.get(str(a).lower(), 0)
    rb = STATUS_RANK.get(str(b).lower(), 0)
    return a if ra >= rb else b


def merge_list(a, b):
    out = []
    seen = set()
    for item in (a if isinstance(a, list) else []):
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(item)
    for item in (b if isinstance(b, list) else []):
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def merge_results(old, new):
    merged = {}
    for key, value in (old if isinstance(old, dict) else {}).items():
        merged[key] = value
    for key, value in (new if isinstance(new, dict) else {}).items():
        if key == "status":
            merged[key] = worse_status(old.get("status") if isinstance(old, dict) else None, value)
        elif key in ("sources", "uncertainty", "change_records"):
            merged[key] = merge_list(merged.get(key), value)
        elif key == "case_id":
            merged[key] = value if not is_missing(value) else merged.get(key, "unknown")
        elif key == "repro_summary":
            # 重复运行（缺项回填后重跑）时用最新核对结果覆盖旧 repro_summary
            merged[key] = value
        elif key not in merged:
            merged[key] = value
    return merged


def apply_output_contract(result, contract, change_records):
    if isinstance(contract, dict):
        for key, value in contract.items():
            if key not in result:
                result[key] = value
        change_records.append({
            "action": "merge_output_contract",
            "fields": sorted(to_str(k) for k in contract.keys()),
        })
    elif isinstance(contract, list):
        merged = []
        for item in contract:
            if isinstance(item, str):
                if item not in result:
                    result[item] = None
                merged.append(item)
            elif isinstance(item, dict) and item.get("name") and item["name"] not in result:
                result[item["name"]] = item.get("default")
                merged.append(item["name"])
        change_records.append({"action": "merge_output_contract", "fields": merged})
    else:
        change_records.append({"action": "output_contract_absent",
                               "note": "case.json 未提供 output_contract"})


def write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def write_failure(out_dir, case_id, message, detail=""):
    os.makedirs(out_dir, exist_ok=True)
    result = {
        "case_id": case_id,
        "status": "failed",
        "sources": [],
        "uncertainty": [message],
        "change_records": [{"action": "input_error", "error": detail or message}],
    }
    write_json(os.path.join(out_dir, "result.json"), result)
    return result


def collect_sources(obj):
    """收集 method.json 中所有非空 source 定位，去重且保序。"""
    out = []
    seen = set()

    def walk(node):
        if isinstance(node, dict):
            src = node.get("source")
            if not is_missing(src):
                value = to_str(src).strip()
                if value not in seen:
                    seen.add(value)
                    out.append(value)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(obj)
    return out


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------

def build_checklist_md(case_id, checklist, summary):
    lines = [
        "# 可复现六要素核对清单（repro checklist）",
        "",
        "> 本清单由 scripts/repro_checklist.py 机械核对 method.json 与 methods.md 生成，",
        "> 不生成、不补造任何科学数值；状态只区分 `ok` / `missing` / `需人工确认`。",
        "> case_id：%s；生成时间：%s。" % (case_id, utc_now()),
        "",
        "## 核对结果",
        "",
        "| # | 要素 | 状态 | 取值 | 来源 | methods.md 对齐 | 说明 |",
        "|---|---|---|---|---|---|---|",
    ]
    md_flag = {"ok": "✓", "no_md": "✗（无成稿）", "section_missing": "✗（章节缺失）",
               "value_not_found": "✗（取值未找到）", "n_a": "—"}
    for i, item in enumerate(checklist, 1):
        value = item["value"] or "（无）"
        source = item["source"] or "（无）"
        note = "；".join(item["issues"]) if item["issues"] else "—"
        if item.get("md_note"):
            note = ("%s；%s" % (note, item["md_note"])).strip("；")
        flag = md_flag.get(item.get("md_match"), "?")
        lines.append("| %d | %s | %s | %s | %s | %s | %s |" % (
            i, item["element"], item["status"], value, source, flag, note))
    lines.append("")
    lines.append("- 汇总：ok=%d，missing=%d，需人工确认=%d" % (
        summary["ok"], summary["missing"], summary["need_confirm"]))
    lines.append("")

    confirm = [it for it in checklist if it["status"] in ("missing", "需人工确认")]
    lines.append("## 缺失 / 需人工确认项")
    lines.append("")
    if confirm:
        for it in confirm:
            lines.append("- **%s｜%s**：%s" % (
                it["element"], it["status"],
                "；".join(it["issues"] + ([it["md_note"]] if it.get("md_note") else [])) or "（无补充说明）"))
    else:
        lines.append("六要素均齐全且带 source，未发现结构性缺口；仍需作者逐条确认取值与原始材料一致。")
    lines.append("")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="可复现六要素核对：环境/软件版本、随机种子、数据版本与划分、基线对象与版本、评价指标、失败场景"
    )
    parser.add_argument("--method", default="method.json",
                        help="method.json 路径（默认 method.json）")
    parser.add_argument("--methods-md", default=None,
                        help="已渲染 methods.md 路径（默认取 out-dir/methods.md）")
    parser.add_argument("--case", default=None,
                        help="可选 case.json 路径，用于合并 output_contract 与 case_id")
    parser.add_argument("--out-dir", default=".",
                        help="repro_checklist.md / repro_report.json / result.json 输出目录")
    args = parser.parse_args(argv)

    os.makedirs(args.out_dir, exist_ok=True)
    methods_md_path = args.methods_md or os.path.join(args.out_dir, "methods.md")

    # 读取 method.json
    try:
        with open(args.method, "r", encoding="utf-8") as fh:
            method = json.load(fh)
    except FileNotFoundError as exc:
        print("method.json 不存在：%s" % args.method, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 不存在，无法生成复现清单",
                      "FileNotFoundError: %s" % exc)
        return 1
    except json.JSONDecodeError as exc:
        print("method.json 解析失败：%s" % exc, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json JSON 非法，无法生成复现清单",
                      "JSONDecodeError: %s" % exc)
        return 1

    if not isinstance(method, dict):
        print("method.json 顶层必须是对象（dict）", file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 顶层结构不是对象")
        return 1

    change_records = [{"action": "read_method", "file": os.path.abspath(args.method)}]

    # 读取 case.json（可选）
    case_id = method.get("case_id")
    output_contract = None
    if args.case and os.path.isfile(args.case):
        try:
            with open(args.case, "r", encoding="utf-8") as fh:
                case = json.load(fh)
            if isinstance(case, dict):
                if not case_id:
                    case_id = case.get("case_id") or case.get("id")
                if isinstance(case.get("output_contract"), (dict, list)):
                    output_contract = case["output_contract"]
                change_records.append({
                    "action": "read_case",
                    "file": os.path.abspath(args.case),
                    "has_output_contract": output_contract is not None,
                })
        except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
            change_records.append({"action": "read_case_failed", "error": str(exc)})

    if is_missing(case_id):
        case_id = "unknown"
        change_records.append({
            "action": "case_id_default",
            "note": "method.json 与 case.json 均未提供 case_id，使用 unknown",
        })

    # 读取 methods.md（可选但推荐）
    md_text = None
    if os.path.isfile(methods_md_path):
        try:
            with open(methods_md_path, "r", encoding="utf-8") as fh:
                md_text = fh.read()
            change_records.append({
                "action": "read_methods_md",
                "file": os.path.abspath(methods_md_path),
            })
        except (OSError, UnicodeDecodeError) as exc:
            change_records.append({
                "action": "read_methods_md_failed",
                "file": os.path.abspath(methods_md_path),
                "error": str(exc),
            })
    else:
        change_records.append({
            "action": "methods_md_missing",
            "file": os.path.abspath(methods_md_path),
            "note": "未找到 methods.md，将跳过成稿对齐核对",
        })

    # 六要素抽取
    setup = method.get("experimental_setup") if method.get("experimental_setup") is not None \
        else method.get("setup")
    repro = repro_items(method.get("reproducibility"))
    setup = setup_items(setup)
    baselines = method.get("baselines")

    checklist = [
        check_environment(repro, setup),
        check_seed(repro, setup, method.get("datasets")),
        check_data(method.get("datasets")),
        check_baselines(baselines),
        check_metric(method, baselines, setup, repro),
        check_failure(method.get("limitations")),
    ]

    # methods.md 对齐 + 最终状态
    uncertainty = []
    for item in checklist:
        md_present, md_match, md_note = md_check_for_element(md_text, item["element"], item.get("rep_token"))
        item["md_present"] = md_present
        item["md_match"] = md_match
        item["md_note"] = md_note

        item["status"] = decide_status(item["method_present"], item["issues"])
        # 成稿对齐失败仅把“本可 ok”的项降为需人工确认；missing 保持 missing
        if item["status"] == "ok" and md_match != "ok":
            item["status"] = "需人工确认"
            item["issues"] = item["issues"] + [md_note] if md_note else item["issues"]
        elif item["status"] == "需人工确认" and md_note:
            item["issues"] = item["issues"] + [md_note] if md_note else item["issues"]

        if item["status"] == "missing":
            uncertainty.append("【%s】整节缺失，请作者确认是否补充并给出 source" % item["element"])
        elif item["status"] == "需人工确认":
            for issue in item["issues"]:
                uncertainty.append("【%s】%s，请作者确认或补全" % (item["element"], issue))
        elif item["status"] == "ok":
            uncertainty.append("【%s】已核对齐全且带 source，仍需作者复核取值与原始材料一致" % item["element"])

    n_ok = sum(1 for it in checklist if it["status"] == "ok")
    n_missing = sum(1 for it in checklist if it["status"] == "missing")
    n_confirm = sum(1 for it in checklist if it["status"] == "需人工确认")
    summary = {
        "elements_total": len(SIX_ELEMENTS),
        "ok": n_ok,
        "missing": n_missing,
        "need_confirm": n_confirm,
        "checked_elements": [it["element"] for it in checklist],
    }

    status = "ok" if (n_missing == 0 and n_confirm == 0) else "partial"

    # 报告（结构化的 checklist 副本，去掉内部字段）
    report_checklist = []
    for it in checklist:
        report_checklist.append({
            "id": it["id"],
            "element": it["element"],
            "status": it["status"],
            "method_present": it["method_present"],
            "value": it["value"],
            "source": it["source"],
            "source_present": it["source_present"],
            "placeholder": it["placeholder"],
            "md_present": it["md_present"],
            "md_match": it["md_match"],
            "issues": it["issues"],
        })

    repro_report = {
        "case_id": to_str(case_id),
        "generated_at": utc_now(),
        "status": status,
        "summary": summary,
        "checklist": report_checklist,
        "sources": collect_sources(method),
        "uncertainty": uncertainty,
        "change_records": change_records,
    }
    change_records.append({
        "action": "repro_check",
        "ok": n_ok,
        "missing": n_missing,
        "need_confirm": n_confirm,
        "note": "仅机械核对 method.json 与 methods.md 的六要素齐全度与来源，未改写或补造任何数值",
    })

    # result.json：合并既有 render_summary/audit_summary，追加 repro_summary
    result = {
        "case_id": to_str(case_id),
        "status": status,
        "sources": collect_sources(method),
        "uncertainty": list(uncertainty),
        "change_records": change_records,
        "repro_summary": {
            "generated_at": utc_now(),
            "elements_total": summary["elements_total"],
            "ok": n_ok,
            "missing": n_missing,
            "need_confirm": n_confirm,
            "checklist": [
                {"element": it["element"], "status": it["status"],
                 "md_match": it["md_match"]}
                for it in checklist
            ],
        },
    }
    apply_output_contract(result, output_contract, change_records)

    checklist_path = os.path.join(args.out_dir, "repro_checklist.md")
    report_path = os.path.join(args.out_dir, "repro_report.json")
    result_path = os.path.join(args.out_dir, "result.json")

    result = merge_results(load_existing_result(result_path), result)

    with open(checklist_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(build_checklist_md(to_str(case_id), checklist, summary)) + "\n")
    write_json(report_path, repro_report)
    write_json(result_path, result)

    print("case_id=%s status=%s ok=%d missing=%d need_confirm=%d" % (
        result["case_id"], result["status"], n_ok, n_missing, n_confirm))
    print("repro_checklist.md -> %s" % checklist_path)
    print("repro_report.json -> %s" % report_path)
    print("result.json -> %s" % result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
