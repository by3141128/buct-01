#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""refs_renumber.py — 依据去重结果重排正文 [n] 编号并更新文末文献列表序号。

纯 Python3 标准库实现，不联网、不生成文献条目、不改动正文正文文字。
只做三件事：
    1. 把正文中的 [n]/[n,m]/[n-m] 引用标记按 references.merged.json 的合并结果重排；
    2. 把文末参考文献列表按合并后列表重排、合并重复条目并更新序号；
    3. 输出成品稿件、最终文献表、改动记录与结构化 result.json。

输入：
    references.merged.json  由 refs_check.py 生成的去重归并结果（含 references 列表，
                            每条有 new_number / original_numbers / fields / formatted_gbt7714）。
    manuscript.md           原始稿件正文（含 [n] 引用与可选文末参考文献列表）。

输出：
    manuscript.final.md     编号重排后的稿件（正文正文文字逐字保留）。
    references.final.json   与成品稿件一致的最终文献表（final_number 1..N）。
    renumber_report.json    重编号改动记录（可逐条回溯）。
    result.json             结构化结果（case_id / status / sources / uncertainty /
                            change_records / output_contract）。

用法：
    python refs_renumber.py --merged references.merged.json --manuscript manuscript.md \
        --workdir /app/work --outdir /app/output [--case /input/case.json]
"""

import argparse
import json
import os
import re
import shutil
import sys
import unicodedata

VERSION = "1.0.0"

# 文末参考文献节标题（整行匹配；支持 "#", "##", "### ..." 前缀与尾随冒号）。
REF_HEADING_NAMES = {
    "参考文献", "参考资料", "文末参考文献", "参考文献列表",
    "references", "bibliography", "reference list", "references list",
    "references cited", "works cited", "literatur",
}

# 参考文献条目行：行首可选缩进 + [n] + 空白分隔 + 条目文字。
ENTRY_LINE_RE = re.compile(r"^(\s*)\[(\d+)\]([ \t\u00a0]*)(.*)$")

# 正文中可能为引用的 [ ... ] 片段（上限防误吞长文本）。
CITE_BRACKET_RE = re.compile(r"\[([^\[\]]{0,80})\]")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _as_text(v):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float, bool)):
        return str(v)
    if isinstance(v, (list, dict)):
        try:
            return json.dumps(v, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def _has_value(v):
    if v is None:
        return False
    if isinstance(v, str):
        return v.strip() != ""
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return True


def _read_text_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _read_json_file(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path, payload):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)


def _resolve_existing(candidates):
    for c in candidates:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


# ---------------------------------------------------------------------------
# 引用数字解析与格式化
# ---------------------------------------------------------------------------
def parse_citation_numbers(inner):
    """把 [ ... ] 内部解析为有序去重数字列表；不是数字引用时返回 None。

    支持 [1] / [1,2] / [1-3] / [1，2] / [1, 2-4] / [1 2 3] / [1 - 3]。
    """
    if not isinstance(inner, str):
        return None
    s = inner.strip()
    if not s:
        return None
    s = (s.replace("，", ",").replace("、", ",").replace("；", ",")
           .replace(";", ",").replace("–", "-").replace("—", "-"))
    tokens = re.split(r"[,]+", s)
    numbers = []
    for tok in tokens:
        tok = tok.strip()
        if not tok:
            continue
        # 优先按“含可选空格的范围”解析，例如 1-3 或 1 - 3。
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            lo, hi = (a, b) if a <= b else (b, a)
            numbers.extend(range(lo, hi + 1))
            continue
        # 否则按空格拆成数字/范围片段，例如 1 2-4 或 1 2 3。
        for piece in tok.split():
            pm = re.fullmatch(r"(\d+)\s*-\s*(\d+)", piece)
            if pm:
                a, b = int(pm.group(1)), int(pm.group(2))
                lo, hi = (a, b) if a <= b else (b, a)
                numbers.extend(range(lo, hi + 1))
            elif piece.isdigit():
                numbers.append(int(piece))
            else:
                return None
    seen = set()
    out = []
    for x in numbers:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out if out else None


def compact_numbers(numbers):
    """把数字列表压成 GB/T 7714 顺序编码制风格：连续 3 个及以上用 a-b。"""
    nums = sorted(set(int(x) for x in numbers))
    if not nums:
        return ""
    parts = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        run = j - i + 1
        if run >= 3:
            parts.append("%d-%d" % (nums[i], nums[j]))
        elif run == 2:
            parts.append("%d,%d" % (nums[i], nums[i + 1]))
        else:
            parts.append("%d" % nums[i])
        i = j + 1
    return ",".join(parts)


# ---------------------------------------------------------------------------
# 合并列表装载与旧号->新号映射
# ---------------------------------------------------------------------------
def load_merged(path):
    """读取 references.merged.json，返回 (payload, refs, old2new, merged_by_new, errors)。"""
    payload = _read_json_file(path)
    if not isinstance(payload, dict):
        return payload, None, None, None, ["references.merged.json 顶层不是对象"]
    raw = payload.get("references")
    if not isinstance(raw, list):
        raw = payload.get("merged") if isinstance(payload.get("merged"), list) else None
    if raw is None:
        return payload, None, None, None, ["references.merged.json 缺少 references 数组"]

    refs = []
    old2new = {}
    merged_by_new = {}
    errors = []
    seen_new = set()
    for idx, e in enumerate(raw):
        if not isinstance(e, dict):
            e = {}
        new_number = e.get("new_number", e.get("final_number", idx + 1))
        try:
            new_number = int(new_number)
        except (TypeError, ValueError):
            new_number = idx + 1
            errors.append("条目 %d 的 new_number 非法，回退为 %d" % (idx + 1, new_number))
        if new_number in seen_new:
            errors.append("new_number 重复：%d，保留首个映射" % new_number)
        seen_new.add(new_number)

        original = e.get("original_numbers") or []
        original_numbers = []
        for x in original:
            try:
                original_numbers.append(int(x))
            except (TypeError, ValueError):
                continue

        entry = dict(e)
        entry["new_number"] = new_number
        entry["original_numbers"] = original_numbers
        refs.append(entry)
        merged_by_new[new_number] = entry
        for o in original_numbers:
            if o in old2new and old2new[o] != new_number:
                errors.append("原编号 %d 被映射到多个新编号（%d 与 %d），保留首个" % (o, old2new[o], new_number))
            else:
                old2new.setdefault(o, new_number)
    return payload, refs, old2new, merged_by_new, errors


def canonical_original_number(entry):
    """返回主条目对应的原始编号（用于选择文末列表保留哪一条文字）。"""
    mids = entry.get("merged_ids") or []
    oids = entry.get("original_numbers") or []
    cid = entry.get("id")
    if cid and mids and len(mids) == len(oids):
        try:
            return int(oids[mids.index(cid)])
        except (ValueError, IndexError):
            pass
    if oids:
        return min(int(x) for x in oids)
    return None


# ---------------------------------------------------------------------------
# 正文引用重编号
# ---------------------------------------------------------------------------
def _renumber_segment(seg, old2new):
    """重编号一个非代码段内的引用标记；Markdown 链接 [1](url) 跳过。"""
    changes = []
    unmapped = []
    out = []
    pos = 0
    for m in CITE_BRACKET_RE.finditer(seg):
        start, end = m.span()
        if end < len(seg) and seg[end] == "(":
            continue  # Markdown 链接，跳过
        inner = m.group(1)
        nums = parse_citation_numbers(inner)
        if nums is None:
            continue  # 不是数字引用，跳过
        out.append(seg[pos:start])
        original = "[%s]" % inner
        if any(n not in old2new for n in nums):
            out.append(original)
            unmapped.append({"raw": original, "numbers": nums})
        else:
            new_nums = sorted(set(old2new[n] for n in nums))
            rendered = "[%s]" % compact_numbers(new_nums)
            out.append(rendered)
            if rendered != original:
                changes.append({
                    "before": original,
                    "after": rendered,
                    "old_numbers": nums,
                    "new_numbers": new_nums,
                })
        pos = end
    out.append(seg[pos:])
    return "".join(out), changes, unmapped


def renumber_line(line, old2new):
    """重编号单行文本，跳过行内代码 span。返回 (new_line, changes, unmapped)。"""
    segs = line.split("`")
    new_segs = []
    changes = []
    unmapped = []
    for idx, seg in enumerate(segs):
        if idx % 2 == 1:  # 行内代码，保留
            new_segs.append(seg)
        else:
            new_seg, c, u = _renumber_segment(seg, old2new)
            new_segs.append(new_seg)
            changes.extend(c)
            unmapped.extend(u)
    return "`".join(new_segs), changes, unmapped


def renumber_body(body_lines, old2new):
    """重编号正文（围栏代码块整体跳过）。返回 (new_lines, changes, unmapped)。"""
    new_lines = []
    changes = []
    unmapped = []
    in_code = False
    for line in body_lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            new_lines.append(line)
            continue
        if in_code:
            new_lines.append(line)
            continue
        new_line, c, u = renumber_line(line, old2new)
        new_lines.append(new_line)
        for d in c:
            d["line"] = len(new_lines)
        changes.extend(c)
        unmapped.extend(u)
    return new_lines, changes, unmapped


# ---------------------------------------------------------------------------
# 文末参考文献节处理
# ---------------------------------------------------------------------------
def is_reference_heading(line):
    s = line.strip()
    m = re.match(r"^(#{1,6})\s*(.+)$", s)
    if m:
        s = m.group(2).strip()
    s = s.rstrip(":：").strip().lower()
    return s in REF_HEADING_NAMES


def find_reference_section_start(lines):
    """返回 (start_index, detection_kind)。start_index 为 None 表示未检测到。"""
    for i, line in enumerate(lines):
        if is_reference_heading(line):
            return i, "heading"
    # 兜底：文末连续编号条目（无标题的参考文献列表）。
    n = len(lines)
    i = n - 1
    while i >= 0 and lines[i].strip() == "":
        i -= 1
    entry_idxs = []
    while i >= 0 and (lines[i].strip() == "" or ENTRY_LINE_RE.match(lines[i])):
        if ENTRY_LINE_RE.match(lines[i]):
            entry_idxs.append(i)
        i -= 1
    if len(entry_idxs) >= 2:
        return i + 1, "trailing_numbered_list"
    return None, None


def parse_reference_blocks(section_lines):
    """把参考文献节拆成 heading_lines（前缀）与编号条目块。"""
    heading_lines = []
    blocks = []
    current = None
    for line in section_lines:
        m = ENTRY_LINE_RE.match(line)
        if m:
            current = {
                "idx": len(blocks),
                "old_number": int(m.group(2)),
                "indent": m.group(1),
                "sep": m.group(3),
                "first": m.group(4),
                "continuation": [],
            }
            blocks.append(current)
        else:
            if current is None:
                heading_lines.append(line)
            else:
                current["continuation"].append(line)
    return heading_lines, blocks


def merged_entry_text(entry):
    """从 merged 条目生成列表文字：优先 formatted_gbt7714，其次已有字段；不造值。"""
    t = _as_text(entry.get("formatted_gbt7714")).strip()
    if t:
        return t
    fields = entry.get("fields")
    if isinstance(fields, dict):
        pieces = []
        for key in ("authors", "title", "source", "year"):
            v = _as_text(fields.get(key)).strip()
            if v:
                pieces.append(v)
        s = ". ".join(pieces)
        if s:
            return s
    return "(文献元数据缺失，待人工补全)"


def rebuild_reference_section(heading_lines, blocks, old2new, merged_by_new):
    """重建文末参考文献列表：按合并后顺序重排、合并重复条目、补齐缺失条目。"""
    grouped = {}
    unmapped_blocks = []
    for b in blocks:
        nn = old2new.get(b["old_number"])
        if nn is None:
            unmapped_blocks.append(b)
        else:
            grouped.setdefault(nn, []).append(b)

    removed_duplicates = []
    added_from_merged = []
    kept_note = []

    final_lines = list(heading_lines)
    for nn in sorted(merged_by_new.keys()):
        entry = merged_by_new[nn]
        group = grouped.get(nn, [])
        if group:
            canonical_old = canonical_original_number(entry)
            if canonical_old is not None:
                rep = next((b for b in group if b["old_number"] == canonical_old), None)
            else:
                rep = None
            if rep is None:
                rep = min(group, key=lambda b: b["old_number"])
            for b in group:
                if b is rep:
                    continue
                removed_duplicates.append({
                    "old_number": b["old_number"],
                    "new_number": nn,
                    "kept_old_number": rep["old_number"],
                    "removed_text": " ".join([b["first"]] + b["continuation"]).strip()[:240],
                })
            kept_note.append({
                "new_number": nn,
                "kept_old_number": rep["old_number"],
                "merged_old_numbers": sorted(b["old_number"] for b in group),
            })
            final_lines.append("%s[%d]%s%s" % (rep["indent"], nn, rep["sep"], rep["first"]))
            final_lines.extend(rep["continuation"])
        else:
            text = merged_entry_text(entry)
            added_from_merged.append({
                "new_number": nn,
                "id": entry.get("id"),
                "text": text[:240],
                "reason": "合并列表中存在、但原稿件文末列表中缺失的条目，按已有字段补齐列表项",
            })
            final_lines.append("[%d] %s" % (nn, text))

    # 未匹配到合并列表的原列表条目：原样保留在末尾，供人工处理。
    for b in unmapped_blocks:
        final_lines.append("%s[%d]%s%s" % (b["indent"], b["old_number"], b["sep"], b["first"]))
        final_lines.extend(b["continuation"])

    return final_lines, {
        "removed_duplicate_entries": removed_duplicates,
        "added_from_merged": added_from_merged,
        "kept_entries": kept_note,
        "unmapped_entries_kept": [
            {"old_number": b["old_number"], "text": " ".join([b["first"]] + b["continuation"]).strip()[:240]}
            for b in unmapped_blocks
        ],
    }


# ---------------------------------------------------------------------------
# case.json 辅助
# ---------------------------------------------------------------------------
def _locate_manuscript_from_case(case, case_dir):
    """轻量回退：从 case.json 中定位 manuscript（内联文本或文件路径）。"""
    if not isinstance(case, dict):
        return None, None
    inp = case.get("input") if isinstance(case.get("input"), dict) else {}
    for pool in (case, inp):
        for key in ("manuscript", "manuscript_text", "draft", "manuscript_file", "body"):
            raw = pool.get(key)
            if not isinstance(raw, str) or not raw.strip():
                continue
            if case_dir:
                cand = os.path.join(case_dir, raw.strip())
                if os.path.isfile(cand):
                    try:
                        return _read_text_file(cand), os.path.abspath(cand)
                    except OSError:
                        pass
            return raw, "case.json[%s]" % key
    return None, None


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run(args):
    case = {}
    case_path = None
    case_dir = None
    if args.case:
        cand = args.case
        if os.path.isfile(cand):
            case_path = os.path.abspath(cand)
            case_dir = os.path.dirname(case_path)
            try:
                case = _read_json_file(case_path)
                if not isinstance(case, dict):
                    case = {}
            except (OSError, ValueError, TypeError) as e:
                print("[warn] case.json 读取失败，忽略: %s" % e, file=sys.stderr)
                case = {}

    workdir = os.path.abspath(args.workdir or os.getcwd())
    outdir = os.path.abspath(args.outdir or workdir)
    os.makedirs(outdir, exist_ok=True)

    merged_path = args.merged
    if not merged_path:
        merged_path = _resolve_existing([
            os.path.join(outdir, "references.merged.json"),
            os.path.join(workdir, "references.merged.json"),
            "/app/output/references.merged.json",
            "/app/work/references.merged.json",
            "references.merged.json",
        ])

    manuscript_path = args.manuscript
    manuscript_text = None
    if manuscript_path:
        p = os.path.abspath(manuscript_path) if os.path.isfile(manuscript_path) else None
        if p:
            manuscript_path = p
            try:
                manuscript_text = _read_text_file(p)
            except OSError as e:
                manuscript_text = None
                manuscript_path = None
                print("[warn] manuscript 读取失败: %s" % e, file=sys.stderr)
    if manuscript_text is None:
        manuscript_text, origin = _locate_manuscript_from_case(case, case_dir)
        if manuscript_text is not None:
            manuscript_path = origin
    if manuscript_text is None:
        for cand in ("/input/manuscript.md", "manuscript.md"):
            if os.path.isfile(cand):
                try:
                    manuscript_text = _read_text_file(cand)
                    manuscript_path = os.path.abspath(cand)
                    break
                except OSError:
                    pass

    case_id = ""
    output_contract = {}
    if isinstance(case, dict):
        case_id = _as_text(case.get("case_id") or case.get("id") or "").strip()
        oc = case.get("output_contract")
        if isinstance(oc, dict):
            output_contract = oc
    if not case_id:
        case_id = (args.case_id or "").strip() or "unknown"

    sources = [
        {"type": "case", "path": case_path},
        {"type": "references_merged", "path": merged_path},
        {"type": "manuscript", "path": manuscript_path,
         "characters": len(manuscript_text) if isinstance(manuscript_text, str) else None},
    ]

    uncertainty = []
    change_records = []

    def _fatal(message, details=None):
        result = dict(output_contract)
        result["output_contract"] = output_contract
        result.update({
            "case_id": case_id,
            "status": "error",
            "sources": sources,
            "uncertainty": [{"type": "input_error", "detail": message}] + (details or []),
            "change_records": [],
            "summary": {"message": message},
            "outputs": {
                "manuscript_final": None,
                "references_final": None,
                "renumber_report": None,
                "result": "result.json",
            },
        })
        _write_json(os.path.join(outdir, "result.json"), result)
        return "error"

    if not merged_path:
        return _fatal("未找到 references.merged.json，请先运行 refs_check.py 完成去重")
    if manuscript_text is None:
        return _fatal("未找到 manuscript.md")

    try:
        payload, refs, old2new, merged_by_new, merge_errors = load_merged(merged_path)
    except (OSError, ValueError, TypeError) as e:
        return _fatal("references.merged.json 读取失败: %s" % e)

    if refs is None:
        return _fatal("references.merged.json 结构无效", [
            {"type": "invalid_merged", "detail": d} for d in merge_errors
        ])
    for d in merge_errors:
        uncertainty.append({"type": "merged_data_warning", "detail": d})

    # 从去重结果携带合并决策，保证最终 result.json 即便覆盖 refs_check 的 result.json 也自洽可回溯。
    for mr in (payload.get("merge_records") or []):
        if isinstance(mr, dict):
            change_records.append(mr)
    for ks in (payload.get("kept_separate") or []):
        if isinstance(ks, dict):
            uncertainty.append({
                "type": "kept_separate",
                "source_ids": ks.get("source_ids"),
                "detail": ks.get("reason", "同题名疑似不同文献，未自动归并，待人工确认"),
            })

    lines = manuscript_text.splitlines()
    sec_start, detection = find_reference_section_start(lines)

    body_lines = lines if sec_start is None else lines[:sec_start]
    new_body, citation_changes, unmapped_citations = renumber_body(body_lines, old2new)

    section_report = {
        "detected": sec_start is not None,
        "detection_method": detection,
        "heading_line": None,
        "original_entry_count": 0,
        "final_entry_count": len(merged_by_new),
        "removed_duplicate_entries": [],
        "added_from_merged": [],
        "kept_entries": [],
        "unmapped_entries_kept": [],
    }
    new_section_lines = []

    if sec_start is not None:
        section_lines = lines[sec_start:]
        heading_lines, blocks = parse_reference_blocks(section_lines)
        section_report["original_entry_count"] = len(blocks)
        if heading_lines:
            section_report["heading_line"] = heading_lines[0]
        new_section_lines, detail = rebuild_reference_section(
            heading_lines, blocks, old2new, merged_by_new
        )
        section_report.update(detail)
    else:
        uncertainty.append({
            "type": "reference_section_not_detected",
            "detail": "未检测到文末参考文献节（无“参考文献/References”标题且文末无连续编号条目），仅重排正文编号，文末列表未改。",
        })

    final_manuscript_lines = new_body + new_section_lines
    nl = "\r\n" if "\r\n" in manuscript_text else "\n"
    final_manuscript = nl.join(final_manuscript_lines)
    if final_manuscript_lines and manuscript_text and manuscript_text.endswith(("\r\n", "\n")):
        final_manuscript += nl

    # 正文正文文字是否仅改动标记：做一次保守断言（去除所有 [n] 标记后比较，遇到差异降级说明）。
    body_text_unchanged_except_markers = _assert_body_prose_unchanged(
        body_lines, new_body
    )

    # 输出 manuscript.final.md。
    manuscript_out = os.path.join(outdir, "manuscript.final.md")
    with open(manuscript_out, "w", encoding="utf-8") as fh:
        fh.write(final_manuscript)

    # 输出 references.final.json。
    final_refs = []
    for nn in sorted(merged_by_new.keys()):
        e = merged_by_new[nn]
        final_refs.append({
            "final_number": nn,
            "id": e.get("id"),
            "merged_ids": e.get("merged_ids"),
            "original_numbers": e.get("original_numbers"),
            "dedup_basis": e.get("dedup_basis"),
            "dedup_confidence": e.get("dedup_confidence"),
            "fields": e.get("fields"),
            "missing_fields": e.get("missing_fields"),
            "formatted_gbt7714": e.get("formatted_gbt7714"),
            "format_notes": e.get("format_notes"),
        })
    refs_final_payload = {
        "schema": "final-reference-list",
        "generator": "refs_renumber.py v%s" % VERSION,
        "source_merged": merged_path,
        "original_total": payload.get("original_total"),
        "merged_total": payload.get("total"),
        "total": len(final_refs),
        "references": final_refs,
    }
    refs_final_path = os.path.join(outdir, "references.final.json")
    _write_json(refs_final_path, refs_final_payload)

    # 输出 renumber_report.json。
    renumber_report = {
        "schema": "renumber-report",
        "generator": "refs_renumber.py v%s" % VERSION,
        "merged_input": merged_path,
        "manuscript_input": manuscript_path,
        "mapping": {str(k): old2new[k] for k in sorted(old2new.keys())},
        "body_citation_changes": citation_changes,
        "unmapped_citations": unmapped_citations,
        "reference_section": section_report,
        "body_text_unchanged_except_markers": body_text_unchanged_except_markers,
    }
    renumber_path = os.path.join(outdir, "renumber_report.json")
    _write_json(renumber_path, renumber_report)

    # 汇聚不确定性。
    if unmapped_citations:
        uncertainty.append({
            "type": "unmapped_citation",
            "detail": "正文存在无法映射到合并列表的引用编号，已原样保留：%s" % unmapped_citations,
            "citations": unmapped_citations,
        })
    if section_report["unmapped_entries_kept"]:
        uncertainty.append({
            "type": "unmapped_list_entry",
            "detail": "文末列表存在无法映射到合并列表的条目，已原样保留在末尾待人工处理",
            "entries": section_report["unmapped_entries_kept"],
        })
    if section_report["added_from_merged"]:
        uncertainty.append({
            "type": "list_entry_added_from_merged",
            "detail": "原稿件文末列表缺少合并列表中的条目，已按已有字段补齐列表项（未新增材料外事实）",
            "entries": section_report["added_from_merged"],
        })

    # 改动记录。
    change_records.append({
        "action": "renumber_citations",
        "mapping": {str(k): old2new[k] for k in sorted(old2new.keys())},
        "body_citation_changes": citation_changes,
        "note": "正文 [n] 编号按合并后列表重排；正文正文文字未改",
    })
    change_records.append({
        "action": "rebuild_reference_list",
        "reference_section": section_report,
        "note": "文末文献列表按合并后列表重排并更新序号，合并重复条目，补齐缺失条目",
    })
    for c in citation_changes:
        change_records.append({
            "action": "citation_renumbered",
            "line": c.get("line"),
            "before": c["before"],
            "after": c["after"],
            "old_numbers": c["old_numbers"],
            "new_numbers": c["new_numbers"],
        })
    for r in section_report["removed_duplicate_entries"]:
        change_records.append({
            "action": "remove_duplicate_list_entry",
            "old_number": r["old_number"],
            "new_number": r["new_number"],
            "kept_old_number": r["kept_old_number"],
            "removed_text": r["removed_text"],
            "note": "该条目与保留条目同属一条去重后的文献，文末列表合并为一条",
        })
    for a in section_report["added_from_merged"]:
        change_records.append({
            "action": "add_list_entry_from_merged",
            "new_number": a["new_number"],
            "id": a.get("id"),
            "text": a["text"],
            "note": a["reason"],
        })

    status = "ok" if not uncertainty else "partial"

    result = dict(output_contract)
    result["output_contract"] = output_contract
    result.update({
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "summary": {
            "mapping": {str(k): old2new[k] for k in sorted(old2new.keys())},
            "body_citation_changed": len(citation_changes),
            "body_citation_unmapped": len(unmapped_citations),
            "reference_section_detected": section_report["detected"],
            "reference_original_entries": section_report["original_entry_count"],
            "reference_final_entries": len(final_refs),
            "removed_duplicate_entries": len(section_report["removed_duplicate_entries"]),
            "added_from_merged": len(section_report["added_from_merged"]),
            "body_text_unchanged_except_markers": body_text_unchanged_except_markers,
        },
        "outputs": {
            "manuscript_final": "manuscript.final.md",
            "references_final": "references.final.json",
            "renumber_report": "renumber_report.json",
            "result": "result.json",
        },
    })
    _write_json(os.path.join(outdir, "result.json"), result)

    # 保留去重与一致性中间证据到输出目录，便于从成品回溯。
    merged_dst = os.path.join(outdir, "references.merged.json")
    if os.path.abspath(merged_path) != os.path.abspath(merged_dst):
        try:
            shutil.copy2(merged_path, merged_dst)
        except OSError as e:
            print("[warn] 复制 references.merged.json 失败: %s" % e, file=sys.stderr)
    consistency_path = _resolve_existing([
        os.path.join(os.path.dirname(merged_path), "consistency_report.json"),
        os.path.join(workdir, "consistency_report.json"),
    ])
    if consistency_path:
        consistency_dst = os.path.join(outdir, "consistency_report.json")
        if os.path.abspath(consistency_path) != os.path.abspath(consistency_dst):
            try:
                shutil.copy2(consistency_path, consistency_dst)
            except OSError as e:
                print("[warn] 复制 consistency_report.json 失败: %s" % e, file=sys.stderr)

    print("[ok] 重编号完成。状态=%s；正文引用改动 %d 处；文末列表 %d -> %d 条。"
          % (status, len(citation_changes),
             section_report["original_entry_count"], len(final_refs)))
    if not section_report["detected"]:
        print("[warn] 未检测到文末参考文献节，仅重排正文编号。")
    print("[info] 输出目录：%s" % outdir)
    return status


def _assert_body_prose_unchanged(body_lines, new_body):
    """保守校验：去掉所有 [n] 数字引用标记后，正文正文文字是否逐字一致。"""
    def strip_markers(line):
        def repl(m):
            return "" if parse_citation_numbers(m.group(1)) is not None else m.group(0)
        return CITE_BRACKET_RE.sub(repl, line)

    a = [strip_markers(l) for l in body_lines]
    b = [strip_markers(l) for l in new_body]
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x != y:
            return False
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="依据去重结果重排正文 [n] 编号并更新文末文献列表序号（纯标准库，不联网）"
    )
    parser.add_argument("--merged", help="references.merged.json 路径（refs_check.py 的去重输出）")
    parser.add_argument("--manuscript", help="manuscript.md 路径（含 [n] 引用与可选文末列表）")
    parser.add_argument("--case", help="case.json 路径（可选，用于 case_id 与 output_contract）")
    parser.add_argument("--case-id", dest="case_id", help="显式指定 case_id")
    parser.add_argument("--workdir", help="工作目录（默认当前目录或 /app/work）")
    parser.add_argument("--outdir", help="输出目录（默认工作目录或 /app/output）")
    args = parser.parse_args(argv)

    if not args.workdir and os.path.isdir("/app/work"):
        args.workdir = "/app/work"
    if not args.outdir and os.path.isdir("/app/output"):
        args.outdir = "/app/output"

    status = run(args)
    return 0 if status in ("ok", "partial") else 2


if __name__ == "__main__":
    sys.exit(main())
