#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
method_audit.py — 方法与实验章节的结构化审计脚本。

聚焦：参数—来源对齐 + 可复现清单 + 缺口追问。

依赖：仅 Python3 标准库（argparse / json / os / re / sys / datetime）。
输入：method.json（结构见 SKILL.md「method.json 结构」与 examples/README.md）。
输出：
  - audit.json  逐条问题（findings）与汇总（summary）
  - result.json 含 case_id / status / sources / uncertainty / change_records，
                并合并 case.json 的 output_contract 字段。

原则：只做结构性校验与来源对齐检查；不生成、不补造任何科学数值；
      缺失与占位符一律保留为缺口，进入 uncertainty 追问清单。

用法：
  python3 method_audit.py --method method.json
  python3 method_audit.py --method method.json --case /input/case.json --out-dir /app/output
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# 占位符识别。命中即视为“未完成”，不作为真实数值使用。
# strong：明确待办/缺失标记；weak：可能是疑问或未知，需人工复核。
# ---------------------------------------------------------------------------
STRONG_PLACEHOLDER_RE = re.compile(
    r"(?i)\b(todo|tbd|fixme|placeholder|xxx)\b|待补|待补充|待确认|待定|待填|缺失|未填"
)
WEAK_PLACEHOLDER_RE = re.compile(r"(?i)\bunknown\b|？|\?")
EMPTY_RE = re.compile(r"^\s*$")

# 复现清单关键项
REQUIRED_REPRO_ITEMS = ("environment", "random_seed", "command")


def utc_now():
    """返回 UTC 时间字符串，用于生成时间戳。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_missing(value):
    """None 或空白字符串视为缺失。"""
    if value is None:
        return True
    if isinstance(value, str):
        return EMPTY_RE.match(value) is not None
    return False


def to_str(value):
    """把任意值转成可读字符串，便于输出。"""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def safe_id(item, idx, item_type):
    """尽量取 item 的 id/name/item，否则回退为类型+序号。"""
    return item.get("id") or item.get("name") or item.get("item") or "%s[%d]" % (item_type, idx)


def add_finding(findings, severity, category, item_type, item_id, field, message, source=""):
    """追加一条审计问题。severity: error | warning | info。"""
    findings.append({
        "severity": severity,
        "category": category,
        "item_type": item_type,
        "item_id": to_str(item_id),
        "field": field,
        "message": message,
        "source": to_str(source),
    })


def check_source(item, item_type, item_id, findings):
    """通用检查：每项必须带 source 定位字段。"""
    src = item.get("source")
    if is_missing(src):
        add_finding(findings, "error", "missing_source", item_type, item_id, "source",
                    "%s %s 缺少 source 定位字段（建议格式：文件名#章节或行号）" % (item_type, item_id))


def check_steps(steps, findings):
    """方法步骤：缺输入/输出为缺口；operation 缺失为警示。"""
    if not isinstance(steps, list) or not steps:
        add_finding(findings, "warning", "empty_section", "steps", "-", "steps",
                    "未提供方法步骤（steps），无法覆盖六要素之一")
        return
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            add_finding(findings, "warning", "invalid_item", "steps", idx, "steps",
                        "步骤条目不是对象，已跳过")
            continue
        sid = safe_id(step, idx, "step")
        if is_missing(step.get("input")):
            add_finding(findings, "error", "missing_input", "step", sid, "input",
                        "步骤 %s 缺少输入（input）" % sid)
        if is_missing(step.get("output")):
            add_finding(findings, "error", "missing_output", "step", sid, "output",
                        "步骤 %s 缺少输出（output）" % sid)
        if is_missing(step.get("operation")) and is_missing(step.get("name")):
            add_finding(findings, "warning", "missing_operation", "step", sid, "operation",
                        "步骤 %s 缺少操作描述（operation/name）" % sid)
        check_source(step, "step", sid, findings)


def check_parameters(params, findings):
    """参数表：取值/单位/来源；单位缺失时提示标注“无/无量纲”。"""
    if not isinstance(params, list) or not params:
        add_finding(findings, "warning", "empty_section", "parameters", "-", "parameters",
                    "未提供参数表（parameters），无法做参数—来源对齐")
        return
    for idx, param in enumerate(params):
        if not isinstance(param, dict):
            add_finding(findings, "warning", "invalid_item", "parameters", idx, "parameters",
                        "参数条目不是对象，已跳过")
            continue
        pid = safe_id(param, idx, "parameter")
        if is_missing(param.get("value")):
            add_finding(findings, "error", "missing_value", "parameter", pid, "value",
                        "参数 %s 缺少取值（value）" % pid)
        if "unit" not in param or param.get("unit") is None:
            add_finding(findings, "warning", "missing_unit", "parameter", pid, "unit",
                        "参数 %s 缺少单位（unit）；无量纲请显式写“无”或“无量纲”" % pid)
        elif is_missing(param.get("unit")):
            add_finding(findings, "warning", "empty_unit", "parameter", pid, "unit",
                        "参数 %s 的单位为空；无量纲请显式写“无”或“无量纲”" % pid)
        if is_missing(param.get("name")):
            add_finding(findings, "warning", "missing_name", "parameter", pid, "name",
                        "参数 %s 缺少名称（name）" % pid)
        check_source(param, "parameter", pid, findings)


def check_datasets(datasets, findings):
    """数据集：版本/划分比例/随机方式；name 缺失为警示。"""
    if not isinstance(datasets, list) or not datasets:
        add_finding(findings, "warning", "empty_section", "datasets", "-", "datasets",
                    "未提供数据集说明（datasets）")
        return
    for idx, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            add_finding(findings, "warning", "invalid_item", "datasets", idx, "datasets",
                        "数据集条目不是对象，已跳过")
            continue
        did = safe_id(ds, idx, "dataset")
        if is_missing(ds.get("version")):
            add_finding(findings, "error", "missing_version", "dataset", did, "version",
                        "数据集 %s 缺少版本（version）" % did)
        if is_missing(ds.get("split")):
            add_finding(findings, "error", "missing_split", "dataset", did, "split",
                        "数据集 %s 缺少划分比例（split）" % did)
        if is_missing(ds.get("split_method")) and is_missing(ds.get("random_method")):
            add_finding(findings, "error", "missing_random_method", "dataset", did,
                        "split_method/random_method",
                        "数据集 %s 缺少划分/采样随机方式（split_method 或 random_method）" % did)
        if is_missing(ds.get("name")):
            add_finding(findings, "warning", "missing_name", "dataset", did, "name",
                        "数据集 %s 缺少名称（name）" % did)
        check_source(ds, "dataset", did, findings)


def check_baselines(baselines, findings):
    """基线：对象版本（version）；name/object 缺失为警示。"""
    if not isinstance(baselines, list) or not baselines:
        add_finding(findings, "warning", "empty_section", "baselines", "-", "baselines",
                    "未提供对照实验/基线说明（baselines）")
        return
    for idx, bl in enumerate(baselines):
        if not isinstance(bl, dict):
            add_finding(findings, "warning", "invalid_item", "baselines", idx, "baselines",
                        "基线条目不是对象，已跳过")
            continue
        bid = safe_id(bl, idx, "baseline")
        if is_missing(bl.get("version")):
            add_finding(findings, "error", "missing_object_version", "baseline", bid, "version",
                        "基线 %s 缺少对象版本（version）" % bid)
        if is_missing(bl.get("name")) and is_missing(bl.get("object")):
            add_finding(findings, "warning", "missing_name", "baseline", bid, "name/object",
                        "基线 %s 缺少名称（name/object）" % bid)
        check_source(bl, "baseline", bid, findings)


def _repro_as_items(repro):
    """复现清单兼容两种形态：列表（推荐）或字典。返回 (items, 说明)。"""
    if isinstance(repro, list):
        return repro, "list"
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
        return items, "dict"
    return [], "none"


def check_reproducibility(repro, findings):
    """复现清单：环境/随机种子/命令为关键项；每项还检查取值与来源。"""
    items, form = _repro_as_items(repro)
    if not items:
        add_finding(findings, "warning", "empty_section", "reproducibility", "-",
                    "reproducibility", "未提供复现清单（reproducibility）")
        return
    present = set()
    for idx, entry in enumerate(items):
        if not isinstance(entry, dict):
            add_finding(findings, "warning", "invalid_item", "reproducibility", idx,
                        "reproducibility", "复现条目不是对象，已跳过")
            continue
        rid = safe_id(entry, idx, "repro")
        item_name = to_str(entry.get("item") or entry.get("id") or "").strip().lower()
        if item_name:
            present.add(item_name)
        if is_missing(entry.get("value")):
            add_finding(findings, "error", "missing_value", "reproducibility", rid, "value",
                        "复现条目 %s 缺少取值（value）" % rid)
        check_source(entry, "reproducibility", rid, findings)
    for required in REQUIRED_REPRO_ITEMS:
        if required not in present:
            add_finding(findings, "error", "missing_repro_item", "reproducibility", required,
                        required, "复现清单缺少关键项 %s" % required)


def find_placeholders(obj, path, findings):
    """递归查找占位符（TODO / 待补 / ？ / unknown 等）。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            find_placeholders(value, "%s.%s" % (path, key), findings)
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            find_placeholders(value, "%s[%d]" % (path, idx), findings)
    elif isinstance(obj, str):
        if STRONG_PLACEHOLDER_RE.search(obj):
            add_finding(findings, "warning", "placeholder", path, "", "value",
                        "检出占位符，不得作为正式数值：%s" % obj[:120], obj)
        elif WEAK_PLACEHOLDER_RE.search(obj):
            add_finding(findings, "info", "placeholder_candidate", path, "", "value",
                        "疑似占位/疑问标记，请人工确认：%s" % obj[:120], obj)


def collect_sources(obj):
    """收集所有非空 source 定位字段，去重且保序。"""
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


def build_uncertainty(findings, case_id):
    """把缺口转成可回答的追问清单。"""
    lines = []
    for f in findings:
        if f["severity"] in ("error", "warning"):
            loc = ("（来源：%s）" % f["source"]) if f["source"] else ""
            lines.append("【%s %s】%s，请作者确认或补全%s" % (f["item_type"], f["item_id"], f["message"], loc))
    for f in findings:
        if f["severity"] == "info":
            lines.append("【复核】%s" % f["message"])
    if not lines:
        lines.append("未发现结构性与占位符缺口；仍需作者逐条确认数值与原始材料一致。")
    return lines


def apply_output_contract(result, contract, change_records):
    """合并 case.json 的 output_contract 字段；不覆盖已有关键字段。"""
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
        change_records.append({"action": "output_contract_absent", "note": "case.json 未提供 output_contract"})


def write_json(path, data):
    """写入 UTF-8 JSON，末尾换行。"""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


# ---------------------------------------------------------------------------
# 与 render_method.py 的 result.json 合并（支持“render → audit → 修复”闭环）。
# ---------------------------------------------------------------------------
STATUS_RANK = {"unknown": 0, "ok": 1, "partial": 2, "failed": 3}


def load_existing_result(path):
    """读取已存在的 result.json（如 render_method.py 已生成），否则返回 {}。"""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def worse_status(a, b):
    """取更严重的状态：ok < partial < failed。"""
    ra = STATUS_RANK.get(str(a).lower(), 0)
    rb = STATUS_RANK.get(str(b).lower(), 0)
    return a if ra >= rb else b


def merge_list(a, b):
    """合并两个列表，按内容去重且保序。"""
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
    """把新旧 result.json 合并：保留旧有 render_summary/output_contract 等字段，
    status 取更严重者，sources/uncertainty/change_records 去重合并。"""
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
        elif key not in merged:
            merged[key] = value
    return merged


def write_failure(out_dir, case_id, message, detail=""):
    """输入不可读/非法时写 result.json（status=failed）。"""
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


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="方法与实验章节结构化审计：参数—来源对齐 + 可复现清单 + 缺口追问"
    )
    parser.add_argument("--method", default="method.json",
                        help="method.json 路径（默认 method.json）")
    parser.add_argument("--case", default=None,
                        help="可选 case.json 路径，用于合并 output_contract 与 case_id")
    parser.add_argument("--out-dir", default=".",
                        help="audit.json 与 result.json 输出目录（默认当前目录）")
    args = parser.parse_args(argv)

    os.makedirs(args.out_dir, exist_ok=True)

    # 读取 method.json
    try:
        with open(args.method, "r", encoding="utf-8") as fh:
            method = json.load(fh)
    except FileNotFoundError as exc:
        print("method.json 不存在：%s" % args.method, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 不存在，无法审计",
                      "FileNotFoundError: %s" % exc)
        return 1
    except json.JSONDecodeError as exc:
        print("method.json 解析失败：%s" % exc, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json JSON 非法，无法审计",
                      "JSONDecodeError: %s" % exc)
        return 1

    if not isinstance(method, dict):
        print("method.json 顶层必须是对象（dict）", file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 顶层结构不是对象")
        return 1

    change_records = [
        {"action": "read_method", "file": os.path.abspath(args.method)},
    ]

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

    # 逐类审计
    findings = []
    check_steps(method.get("steps"), findings)
    check_parameters(method.get("parameters"), findings)
    check_datasets(method.get("datasets"), findings)
    check_baselines(method.get("baselines"), findings)
    check_reproducibility(method.get("reproducibility"), findings)
    find_placeholders(method, "method", findings)

    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warning"]
    infos = [f for f in findings if f["severity"] == "info"]

    status = "ok" if (not errors and not warnings) else "partial"

    def count(items):
        return len(items) if isinstance(items, (list, dict)) else 0

    checked = {
        "steps": count(method.get("steps")),
        "parameters": count(method.get("parameters")),
        "datasets": count(method.get("datasets")),
        "baselines": count(method.get("baselines")),
        "reproducibility": count(_repro_as_items(method.get("reproducibility"))[0]),
    }

    audit = {
        "case_id": to_str(case_id),
        "generated_at": utc_now(),
        "status": status,
        "checked": checked,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "info": len(infos),
            "total_findings": len(findings),
        },
        "findings": findings,
    }

    result = {
        "case_id": to_str(case_id),
        "status": status,
        "sources": collect_sources(method),
        "uncertainty": build_uncertainty(findings, case_id),
        "change_records": change_records,
        "audit_summary": audit["summary"],
    }
    change_records.append({
        "action": "audit",
        "errors": len(errors),
        "warnings": len(warnings),
        "info": len(infos),
        "note": "仅做结构与来源校验，未改写任何方法数值；缺口保留原样进入 uncertainty",
    })
    apply_output_contract(result, output_contract, change_records)

    audit_path = os.path.join(args.out_dir, "audit.json")
    result_path = os.path.join(args.out_dir, "result.json")
    # 若 render_method.py 已生成 result.json，合并保留其 render_summary 等字段，
    # 使“render 成稿 → audit 校验 → 修复”闭环不互相覆盖。
    result = merge_results(load_existing_result(result_path), result)
    write_json(audit_path, audit)
    write_json(result_path, result)

    print("case_id=%s status=%s errors=%d warnings=%d info=%d" % (
        result["case_id"], result["status"], len(errors), len(warnings), len(infos)))
    print("audit.json -> %s" % audit_path)
    print("result.json -> %s" % result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
