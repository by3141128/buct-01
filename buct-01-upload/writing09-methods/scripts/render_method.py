#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render_method.py — 方法与实验章节成稿脚本（纯 Python3 标准库）。

把 method.json 中的六类要素渲染为可编辑的 methods.md，并生成：
  - methods.md    固定覆盖六要素的章节草稿
  - source_map.md 事实/数值 → 来源 的逐条映射
  - result.json   case_id / status / sources / uncertainty / change_records，
                  并合并 case.json 的 output_contract 字段

原则：
  - 只依据 method.json 已有内容成稿，不生成、不补造任何科学数值；
  - 数值项必须有单位与来源；缺单位/缺来源/占位符一律标 [需人工确认]；
  - 缺失小节或缺失关键字段一律标 missing，并进入 uncertainty 追问清单。

依赖：仅 Python3 标准库（argparse / json / os / re / sys / datetime）。

用法：
  python3 render_method.py --method /app/work/method.json
  python3 render_method.py --method /app/work/method.json \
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

# 复现清单关键项（SKILL.md 约定）
REQUIRED_REPRO_ITEMS = ("code_version", "environment", "random_seed", "command", "data_access")

# 六要素固定标题
SIX_SECTIONS = ("方法步骤", "实验设置", "参数", "数据集与划分", "对照实验", "可复现性与限制")


def utc_now():
    """返回 UTC 时间字符串。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_missing(value):
    """None 或空白字符串视为缺失。"""
    if value is None:
        return True
    if isinstance(value, str):
        return EMPTY_RE.match(value) is not None
    return False


def to_str(value):
    """把任意值转成可读字符串。"""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def safe_id(item, idx, item_type):
    """尽量取 id/name/item，否则回退为类型+序号。"""
    return item.get("id") or item.get("name") or item.get("item") or "%s[%d]" % (item_type, idx)


def has_placeholder(text):
    """文本是否含占位符/疑问标记。"""
    if not isinstance(text, str):
        return False
    return bool(STRONG_PLACEHOLDER_RE.search(text) or WEAK_PLACEHOLDER_RE.search(text))


def looks_numeric(value):
    """判断 value 是否可视为数值（含科学计数法、正负号、小数）。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s:
        return False
    return re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", s) is not None


class RenderContext:
    """收集成稿过程中的来源、缺口与统计信息。"""

    def __init__(self):
        self.sources = []
        self._seen_sources = set()
        self.uncertainty = []
        self._seen_unc = set()
        self.mapping = []  # (section, item_id, text, source)
        self.missing_sources = 0
        self.missing_units = 0
        self.placeholder_hits = 0
        self.missing_sections = []
        self.missing_repro_items = []
        self.section_counts = {}

    def add_source(self, src):
        src = str(src).strip()
        if src and src not in self._seen_sources:
            self._seen_sources.add(src)
            self.sources.append(src)

    def add_uncertainty(self, msg):
        msg = str(msg).strip()
        if msg and msg not in self._seen_unc:
            self._seen_unc.add(msg)
            self.uncertainty.append(msg)

    def add_map(self, section, item_id, text, source):
        self.mapping.append((section, str(item_id), str(text), to_str(source)))


def render_value(value, unit, source, ctx, label):
    """渲染单个“取值 + 单位 + 来源”三元组，返回 (value_cell, unit_cell, source_cell)。

    数值必须带单位；缺单位/缺来源/占位符均标 [需人工确认]。
    """
    if is_missing(value):
        value_cell = "missing"
        ctx.add_uncertainty("%s 取值缺失，请作者确认" % label)
    else:
        text = to_str(value).strip()
        value_cell = text
        if has_placeholder(text):
            value_cell = text + " [需人工确认：占位符未确认]"
            ctx.placeholder_hits += 1
            ctx.add_uncertainty("%s 含占位符/疑问标记，请作者确认：%s" % (label, text[:120]))

    if looks_numeric(value):
        if is_missing(unit):
            unit_cell = "[需人工确认：单位缺失]"
            ctx.missing_units += 1
            ctx.add_uncertainty("%s 为数值但单位缺失，请作者确认单位" % label)
        else:
            unit_cell = to_str(unit)
    else:
        unit_cell = "—"

    if is_missing(source):
        source_cell = "[需人工确认]"
        ctx.missing_sources += 1
        ctx.add_uncertainty("%s 缺少 source 定位，请作者确认来源" % label)
    else:
        source_cell = to_str(source)
        ctx.add_source(source_cell)
    return value_cell, unit_cell, source_cell


def render_source_only(source, ctx, label):
    """渲染仅带 source 的条目（如步骤），返回 source_cell。"""
    if is_missing(source):
        ctx.missing_sources += 1
        ctx.add_uncertainty("%s 缺少 source 定位，请作者确认来源" % label)
        return "[需人工确认]"
    ctx.add_source(to_str(source))
    return to_str(source)


# ---------------------------------------------------------------------------
# 各节渲染函数：返回 Markdown 行列表，并向 ctx 写入映射与缺口。
# ---------------------------------------------------------------------------

def render_steps(steps, ctx):
    lines = ["## 方法步骤", ""]
    if not isinstance(steps, list):
        steps = []
    if not steps:
        ctx.missing_sections.append("方法步骤")
        ctx.add_uncertainty("方法步骤（steps）材料缺失，请作者确认是否需补充可执行步骤序列")
        ctx.section_counts["方法步骤"] = 0
        lines.append("该节材料缺失（missing），需人工确认是否补充可执行步骤序列。")
        lines.append("")
        return lines

    ctx.section_counts["方法步骤"] = len(steps)
    lines.append("> 覆盖：输入 → 操作 → 输出 → 判断条件；每步保留来源定位。")
    lines.append("")
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            lines.append("- **[%d] 条目格式错误（missing）**" % idx)
            ctx.add_uncertainty("方法步骤第 %d 条不是对象，无法成稿" % (idx + 1))
            lines.append("")
            continue
        sid = safe_id(step, idx, "step")
        name = to_str(step.get("name") or step.get("operation") or "未命名步骤")
        src_cell = render_source_only(step.get("source"), ctx, "步骤 %s" % sid)
        lines.append("- **%s｜%s**（来源：%s）" % (sid, name, src_cell))
        for field, label in (("input", "输入"), ("operation", "操作"),
                             ("output", "输出"), ("condition", "判断条件")):
            v = step.get(field)
            if is_missing(v):
                cell = "missing"
                if field in ("input", "output"):
                    ctx.add_uncertainty("步骤 %s 缺少%s，请作者确认" % (sid, label))
            else:
                cell = to_str(v)
                if has_placeholder(cell):
                    cell = cell + " [需人工确认：占位符未确认]"
                    ctx.placeholder_hits += 1
                    ctx.add_uncertainty("步骤 %s 的%s含占位符，请作者确认" % (sid, label))
            lines.append("  - %s：%s" % (label, cell))
        ctx.add_map("方法步骤", sid, "%s（%s）" % (name, to_str(step.get("operation") or "")), step.get("source"))
        lines.append("")
    return lines


def normalize_setup(setup):
    """实验设置兼容列表或字典两种形态。"""
    if isinstance(setup, list):
        return [s for s in setup if isinstance(s, dict)]
    if isinstance(setup, dict):
        items = []
        for key, value in setup.items():
            if isinstance(value, dict):
                item = dict(value)
                item.setdefault("id", key)
                item.setdefault("aspect", key)
            else:
                item = {"id": key, "aspect": key, "value": value}
            items.append(item)
        return items
    return []


def render_setup(setup, ctx):
    lines = ["## 实验设置", ""]
    items = normalize_setup(setup)
    if not items:
        ctx.missing_sections.append("实验设置")
        ctx.add_uncertainty("实验设置（experimental_setup/setup）材料缺失，请作者确认硬件、软件、随机种子与重复次数")
        ctx.section_counts["实验设置"] = 0
        lines.append("该节材料缺失（missing），需人工确认训练/验证/测试流程、硬件、软件版本、随机种子与重复次数。")
        lines.append("")
        return lines

    ctx.section_counts["实验设置"] = len(items)
    lines.append("> 训练 / 验证 / 测试流程建议分开描述；数值项必须带单位与来源。")
    lines.append("")
    lines.append("| 条目 | 取值 | 单位 | 来源 |")
    lines.append("|---|---|---|---|")
    for idx, item in enumerate(items):
        iid = safe_id(item, idx, "setup")
        aspect = to_str(item.get("aspect") or item.get("item") or item.get("id") or "未命名条目")
        label = "实验设置 %s（%s）" % (iid, aspect)
        v_cell, u_cell, s_cell = render_value(
            item.get("value"), item.get("unit"), item.get("source"), ctx, label)
        lines.append("| %s | %s | %s | %s |" % (aspect, v_cell, u_cell, s_cell))
        ctx.add_map("实验设置", iid, "%s=%s" % (aspect, to_str(item.get("value"))), item.get("source"))
    lines.append("")
    return lines


def render_parameters(params, ctx):
    lines = ["## 参数", ""]
    if not isinstance(params, list):
        params = []
    if not params:
        ctx.missing_sections.append("参数")
        ctx.add_uncertainty("参数表（parameters）材料缺失，请作者确认关键超参数")
        ctx.section_counts["参数"] = 0
        lines.append("该节材料缺失（missing），需人工确认参数取值、单位、作用对象与来源。")
        lines.append("")
        return lines

    ctx.section_counts["参数"] = len(params)
    lines.append("> 每个参数必须可回溯：名称、取值、单位、作用对象、来源；正文数值须与本表对齐。")
    lines.append("")
    lines.append("| 参数 | 取值 | 单位 | 作用对象 | 来源 |")
    lines.append("|---|---|---|---|---|")
    for idx, param in enumerate(params):
        if not isinstance(param, dict):
            lines.append("| [%d] | missing | missing | missing | [需人工确认] |" % idx)
            ctx.add_uncertainty("参数第 %d 条不是对象，无法成稿" % (idx + 1))
            continue
        pid = safe_id(param, idx, "parameter")
        name = to_str(param.get("name") or pid)
        label = "参数 %s（%s）" % (pid, name)
        v_cell, u_cell, s_cell = render_value(
            param.get("value"), param.get("unit"), param.get("source"), ctx, label)
        target = to_str(param.get("target"))
        if is_missing(param.get("target")):
            target = "missing"
            ctx.add_uncertainty("参数 %s 缺少作用对象（target），请作者确认" % pid)
        lines.append("| %s | %s | %s | %s | %s |" % (name, v_cell, u_cell, target, s_cell))
        ctx.add_map("参数", pid, "%s=%s" % (name, to_str(param.get("value"))), param.get("source"))
    lines.append("")
    return lines


def render_datasets(datasets, ctx):
    lines = ["## 数据集与划分", ""]
    if not isinstance(datasets, list):
        datasets = []
    if not datasets:
        ctx.missing_sections.append("数据集与划分")
        ctx.add_uncertainty("数据集与划分（datasets）材料缺失，请作者确认名称、版本、规模与划分")
        ctx.section_counts["数据集与划分"] = 0
        lines.append("该节材料缺失（missing），需人工确认数据集名称、版本、规模、预处理、划分比例与随机方式。")
        lines.append("")
        return lines

    ctx.section_counts["数据集与划分"] = len(datasets)
    lines.append("> 版本、划分比例与随机方式缺一不可，避免版本含混导致复现失败。")
    lines.append("")
    lines.append("| 数据集 | 版本 | 规模 | 预处理 | 划分比例 | 划分/采样方式 | 随机种子 | 用途 | 来源 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for idx, ds in enumerate(datasets):
        if not isinstance(ds, dict):
            lines.append("| [%d] | missing | missing | missing | missing | missing | missing | missing | [需人工确认] |" % idx)
            ctx.add_uncertainty("数据集第 %d 条不是对象，无法成稿" % (idx + 1))
            continue
        did = safe_id(ds, idx, "dataset")
        name = to_str(ds.get("name") or did)
        scale_label = "数据集 %s（%s）规模" % (did, name)
        v_cell, u_cell, s_cell = render_value(
            ds.get("scale"), "", ds.get("source"), ctx, scale_label)
        scale_cell = v_cell
        if looks_numeric(ds.get("scale")) and u_cell != "—":
            scale_cell = "%s %s" % (v_cell, u_cell)
        version = to_str(ds.get("version"))
        if is_missing(ds.get("version")):
            version = "missing"
            ctx.add_uncertainty("数据集 %s 缺少版本（version），请作者确认" % did)
        preprocessing = to_str(ds.get("preprocessing") or "missing")
        split = to_str(ds.get("split"))
        if is_missing(ds.get("split")):
            split = "missing"
            ctx.add_uncertainty("数据集 %s 缺少划分比例（split），请作者确认" % did)
        random_method = to_str(ds.get("split_method") or ds.get("random_method"))
        if is_missing(ds.get("split_method")) and is_missing(ds.get("random_method")):
            random_method = "missing"
            ctx.add_uncertainty("数据集 %s 缺少划分/采样随机方式，请作者确认" % did)
        seed_cell = to_str(ds.get("random_seed"))
        if is_missing(ds.get("random_seed")):
            seed_cell = "missing"
            ctx.add_uncertainty("数据集 %s 缺少随机种子，请作者确认" % did)
        usage = to_str(ds.get("usage") or "missing")
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name, version, scale_cell, preprocessing, split, random_method, seed_cell, usage, s_cell))
        ctx.add_map("数据集与划分", did, "%s（版本 %s）" % (name, to_str(ds.get("version"))), ds.get("source"))
    lines.append("")
    return lines


def render_baselines(baselines, ctx):
    lines = ["## 对照实验", ""]
    if not isinstance(baselines, list):
        baselines = []
    if not baselines:
        ctx.missing_sections.append("对照实验")
        ctx.add_uncertainty("对照实验（baselines）材料缺失，请作者确认基线对象、版本、预算与指标")
        ctx.section_counts["对照实验"] = 0
        lines.append("该节材料缺失（missing），需人工确认基线对象及版本、对照条件是否同预算、评价指标与统计方式。")
        lines.append("")
        return lines

    ctx.section_counts["对照实验"] = len(baselines)
    lines.append("> 基线比较必须可比较：同预算、同指标、明确统计方式，避免“与基线比较”成为断言。")
    lines.append("")
    lines.append("| 基线对象 | 版本 | 预算条件 | 评价指标 | 统计方式 | 来源 |")
    lines.append("|---|---|---|---|---|---|")
    for idx, bl in enumerate(baselines):
        if not isinstance(bl, dict):
            lines.append("| [%d] | missing | missing | missing | missing | [需人工确认] |" % idx)
            ctx.add_uncertainty("基线第 %d 条不是对象，无法成稿" % (idx + 1))
            continue
        bid = safe_id(bl, idx, "baseline")
        name = to_str(bl.get("name") or bl.get("object") or bid)
        label = "基线 %s（%s）" % (bid, name)
        s_cell = render_source_only(bl.get("source"), ctx, label)
        version = to_str(bl.get("version"))
        if is_missing(bl.get("version")):
            version = "missing"
            ctx.add_uncertainty("基线 %s 缺少对象版本（version），请作者确认" % bid)
        budget = to_str(bl.get("budget"))
        if is_missing(bl.get("budget")):
            budget = "missing（需人工确认：未说明是否同预算）"
            ctx.add_uncertainty("基线 %s 未说明对照预算条件，请作者确认是否与主实验同预算" % bid)
        metric = to_str(bl.get("metric") or "missing")
        statistics = to_str(bl.get("statistics") or "missing")
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            name, version, budget, metric, statistics, s_cell))
        ctx.add_map("对照实验", bid, "%s（版本 %s）" % (name, to_str(bl.get("version"))), bl.get("source"))
    lines.append("")
    return lines


def normalize_repro(repro):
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


def render_limitations(limitations, ctx):
    lines = ["### 限制条件", ""]
    if not limitations:
        lines.append("限制条件材料缺失（missing），需人工确认具体失效场景与适用范围，避免套话式局限。")
        ctx.add_uncertainty("限制条件（limitations）未提供，请作者确认具体失效场景与适用范围")
        return lines
    lines.append("> 每条限制必须落到具体失效场景与适用范围，不写“本文存在一定局限”类套话。")
    lines.append("")
    for idx, lim in enumerate(limitations):
        if not isinstance(lim, dict):
            lines.append("- **[%d] 条目格式错误（missing）**" % idx)
            ctx.add_uncertainty("限制条件第 %d 条不是对象，无法成稿" % (idx + 1))
            lines.append("")
            continue
        lid = safe_id(lim, idx, "limitation")
        statement = to_str(lim.get("statement") or lim.get("name") or "未命名限制")
        s_cell = render_source_only(lim.get("source"), ctx, "限制 %s" % lid)
        lines.append("- **%s｜%s**（来源：%s）" % (lid, statement, s_cell))
        for field, label in (("failure_scenario", "失效场景"), ("scope", "适用范围")):
            v = lim.get(field)
            if is_missing(v):
                cell = "missing"
                ctx.add_uncertainty("限制 %s 缺少%s，请作者确认" % (lid, label))
            else:
                cell = to_str(v)
                if has_placeholder(cell):
                    cell = cell + " [需人工确认：占位符未确认]"
                    ctx.placeholder_hits += 1
            lines.append("  - %s：%s" % (label, cell))
        ctx.add_map("可复现性与限制", lid, statement, lim.get("source"))
        lines.append("")
    return lines


def render_repro(repro, limitations, ctx):
    lines = ["## 可复现性与限制", ""]
    items = normalize_repro(repro)
    if not isinstance(limitations, list):
        limitations = []
    present = set()
    lines.append("### 复现清单", "")
    lines.append("> 至少覆盖代码版本、环境、随机种子、命令、数据获取方式；命令需可直接执行。")
    lines.append("")
    if not items:
        ctx.add_uncertainty("复现清单（reproducibility）未提供，请作者确认代码版本、环境、种子与命令")
        lines.append("复现清单材料缺失（missing）。")
        lines.append("")
    else:
        lines.append("| 项目 | 取值 | 单位 | 来源 |")
        lines.append("|---|---|---|---|")
        for idx, entry in enumerate(items):
            rid = safe_id(entry, idx, "repro")
            item_name = to_str(entry.get("item") or entry.get("id") or "").strip().lower()
            item_name = re.sub(r"[\s\-]+", "_", item_name)
            if item_name:
                present.add(item_name)
            label = "复现项 %s（%s）" % (rid, item_name or "未命名")
            v_cell, u_cell, s_cell = render_value(
                entry.get("value"), entry.get("unit"), entry.get("source"), ctx, label)
            lines.append("| %s | %s | %s | %s |" % (
                to_str(entry.get("item") or entry.get("id") or rid), v_cell, u_cell, s_cell))
            ctx.add_map("可复现性与限制", rid, "%s=%s" % (item_name or rid, to_str(entry.get("value"))), entry.get("source"))
        lines.append("")
        missing_items = [r for r in REQUIRED_REPRO_ITEMS if r not in present]
        ctx.missing_repro_items = missing_items
        for r in missing_items:
            ctx.add_uncertainty("复现清单缺少关键项 %s，请作者确认" % r)
            lines.append("- **%s**：missing（需人工确认）" % r)
        if missing_items:
            lines.append("")

    lines.extend(render_limitations(limitations, ctx))
    lines.append("")
    if not items and not limitations:
        ctx.missing_sections.append("可复现性与限制")
    ctx.section_counts["可复现性与限制"] = len(items) + len(limitations)
    return lines


# ---------------------------------------------------------------------------
# result.json / output_contract / 来源映射
# ---------------------------------------------------------------------------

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
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


# ---------------------------------------------------------------------------
# 与 method_audit.py 的 result.json 合并（支持“render → audit → 修复 → 再 render”闭环）。
# ---------------------------------------------------------------------------
STATUS_RANK = {"unknown": 0, "ok": 1, "partial": 2, "failed": 3}


def load_existing_result(path):
    """读取已存在的 result.json（如 method_audit.py 已生成），否则返回 {}。"""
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
    """把新旧 result.json 合并：保留旧有 audit_summary/output_contract 等字段，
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


def build_source_map(ctx, case_id):
    """生成 source_map.md 的内容。"""
    lines = ["# 来源映射（source map）", "",
             "- case_id：%s" % case_id,
             "- 生成时间：%s" % utc_now(),
             ""]
    lines.append("## 来源清单（去重）")
    lines.append("")
    if ctx.sources:
        for i, src in enumerate(ctx.sources, 1):
            lines.append("%d. %s" % (i, src))
    else:
        lines.append("（无来源）")
    lines.append("")
    lines.append("## 事实 / 数值 → 来源 映射")
    lines.append("")
    current_section = None
    for section, item_id, text, source in ctx.mapping:
        if section != current_section:
            lines.append("### %s" % section)
            lines.append("")
            current_section = section
        src = source if not is_missing(source) else "[需人工确认]"
        lines.append("- %s｜%s → %s" % (item_id, text, src))
    lines.append("")
    lines.append("## 缺来源 / 需人工确认项")
    lines.append("")
    missing = [u for u in ctx.uncertainty]
    if missing:
        for u in missing:
            lines.append("- [需人工确认] %s" % u)
    else:
        lines.append("（无缺来源项；仍需作者逐条确认数值与原始材料一致。）")
    lines.append("")
    return lines


def render_methods_md(method, ctx, case_id):
    """生成 methods.md 内容（固定六要素）。"""
    lines = [
        "# 方法与实验章节（草稿，可编辑）",
        "",
        "> 生成说明：本文由 scripts/render_method.py 依据 method.json 自动成稿，固定覆盖六要素。",
        "> 所有数值需与原始材料核对；带 `[需人工确认]` 的项不得作为定稿事实。",
        "> case_id：%s；生成时间：%s。" % (case_id, utc_now()),
        "",
    ]
    lines.extend(render_steps(method.get("steps"), ctx))
    setup = method.get("experimental_setup")
    if setup is None:
        setup = method.get("setup")
    lines.extend(render_setup(setup, ctx))
    lines.extend(render_parameters(method.get("parameters"), ctx))
    lines.extend(render_datasets(method.get("datasets"), ctx))
    lines.extend(render_baselines(method.get("baselines"), ctx))
    lines.extend(render_repro(method.get("reproducibility"), method.get("limitations"), ctx))
    return lines


def compute_status(ctx):
    """存在缺口则 partial，否则 ok。"""
    if ctx.missing_sections or ctx.uncertainty or ctx.missing_repro_items:
        return "partial"
    return "ok"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="方法与实验章节成稿：固定六要素 + 来源映射 + result.json"
    )
    parser.add_argument("--method", default="method.json",
                        help="method.json 路径（默认 method.json）")
    parser.add_argument("--case", default=None,
                        help="可选 case.json 路径，用于合并 output_contract 与 case_id")
    parser.add_argument("--out-dir", default=".",
                        help="methods.md / source_map.md / result.json 输出目录")
    args = parser.parse_args(argv)

    os.makedirs(args.out_dir, exist_ok=True)

    try:
        with open(args.method, "r", encoding="utf-8") as fh:
            method = json.load(fh)
    except FileNotFoundError as exc:
        print("method.json 不存在：%s" % args.method, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 不存在，无法成稿",
                      "FileNotFoundError: %s" % exc)
        return 1
    except json.JSONDecodeError as exc:
        print("method.json 解析失败：%s" % exc, file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json JSON 非法，无法成稿",
                      "JSONDecodeError: %s" % exc)
        return 1

    if not isinstance(method, dict):
        print("method.json 顶层必须是对象（dict）", file=sys.stderr)
        write_failure(args.out_dir, "unknown", "method.json 顶层结构不是对象")
        return 1

    change_records = [{"action": "read_method", "file": os.path.abspath(args.method)}]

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

    ctx = RenderContext()
    md_lines = render_methods_md(method, ctx, to_str(case_id))
    methods_md = "\n".join(md_lines) + "\n"

    status = compute_status(ctx)

    result = {
        "case_id": to_str(case_id),
        "status": status,
        "sources": list(ctx.sources),
        "uncertainty": list(ctx.uncertainty) if ctx.uncertainty else
                      ["未发现结构性缺口；仍需作者逐条确认数值与原始材料一致。"],
        "change_records": change_records,
        "render_summary": {
            "generated_at": utc_now(),
            "six_sections": list(SIX_SECTIONS),
            "section_counts": ctx.section_counts,
            "missing_sections": list(ctx.missing_sections),
            "missing_sources": ctx.missing_sources,
            "missing_units": ctx.missing_units,
            "placeholder_hits": ctx.placeholder_hits,
            "missing_repro_items": list(ctx.missing_repro_items),
        },
    }
    change_records.append({
        "action": "render_methods",
        "status": status,
        "missing_sections": list(ctx.missing_sections),
        "missing_sources": ctx.missing_sources,
        "missing_units": ctx.missing_units,
        "placeholder_hits": ctx.placeholder_hits,
        "note": "仅按 method.json 成稿，未改写或补造任何方法数值；缺口保留并进入 uncertainty",
    })
    apply_output_contract(result, output_contract, change_records)

    methods_path = os.path.join(args.out_dir, "methods.md")
    source_map_path = os.path.join(args.out_dir, "source_map.md")
    result_path = os.path.join(args.out_dir, "result.json")

    # 若 method_audit.py 已生成 result.json，合并保留其 audit_summary 等字段，
    # 使“修复后再次成稿”不丢失审计记录。
    result = merge_results(load_existing_result(result_path), result)

    with open(methods_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(methods_md)
    with open(source_map_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(build_source_map(ctx, to_str(case_id))) + "\n")
    write_json(result_path, result)

    print("case_id=%s status=%s missing_sections=%d missing_sources=%d missing_units=%d" % (
        result["case_id"], result["status"], len(ctx.missing_sections),
        ctx.missing_sources, ctx.missing_units))
    print("methods.md -> %s" % methods_path)
    print("source_map.md -> %s" % source_map_path)
    print("result.json -> %s" % result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
