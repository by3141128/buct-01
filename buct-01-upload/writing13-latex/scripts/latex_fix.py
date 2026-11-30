#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LaTeX 保守修复器：只做三类确定性、低风险的源码修复，其余问题只记录不修改。

纯 Python3 标准库实现，无第三方依赖。

修复规则（每条都会写入 fix_report.json 与 result.json 的 change_records）
--------------------------------------------------------------------------
R1 duplicate_label  重复 \\label{key}：保留第一个定义，后续定义重命名为
                    key-2 / key-3 / ...（生成前避开已有标签），并把同文件内
                    “位于该重命名定义之后、且按解析顺序应指向它”的
                    \\ref / \\eqref 同步为新 key；无法判定时只记录不修改。
R2 align_rowbreak   align/flalign 等多行公式环境中缺少行分隔 \\\\：
                    仅当当前行与下一行“相邻非空、各恰好一个 &、当前行不以
                    \\\\ 结尾、当前行不以明显续行符结尾”时才在行尾补 \\\\。
R3 undefined_ref_cite_keep  未定义的 \\ref 系列 / \\cite 系列：一律保留原样，
                    只写入 unresolved 清单（绝不模糊匹配、绝不编造文献条目）。

输出
----
- corrected/            修复后的完整工程副本（.tex 已替换，其余文件原样复制）
- fix_report.json       逐条改动、diff、未解决清单、构建记录
- changes.diff          所有源码改动的 unified diff（可 git apply 复核）
- result.json           case_id / status / sources / uncertainty / change_records，
                        并回填 case.json 中 output_contract 声明的字段
                         （无法诚实填写的置 null）
"""

from __future__ import annotations

import argparse
import bisect
import datetime
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL_NAME = "latex_fix.py"
TOOL_VERSION = "2.0.0"

ROW_BREAK = " \\\\"  # 空格 + 两个反斜杠，即 LaTeX 的行分隔

# ---------------------------------------------------------------------------
# 正则
# ---------------------------------------------------------------------------

LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
REF_RE = re.compile(
    r"\\(ref|eqref|pageref|autoref|cref|Cref|nameref|vref|Vref|subref|"
    r"fref|Fref|zref)\s*\{([^{}]+)\}"
)
CITE_RE = re.compile(
    r"\\(cite|citet|citep|cites|citealp|citealt|citeauthor|citeyear|citeyearpar|"
    r"parencite|textcite|supercite|autocite|smartcite|footcite|footcitetext|nocite)"
    r"\s*\{([^{}]+)\}"
)
BIBITEM_RE = re.compile(r"\\bibitem(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
BIBLIOGRAPHY_RE = re.compile(r"\\bibliography\s*\{([^{}]+)\}")
ADDBIB_RE = re.compile(r"\\addbibresource(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
BIBLATEX_RE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\s*\{[^{}]*biblatex")
BEGIN_ENV_RE = re.compile(r"\\begin\s*\{([^{}]+)\}")
DOCUMENTCLASS_RE = re.compile(r"\\documentclass")
BEGIN_DOC_RE = re.compile(r"\\begin\s*\{document\}")

# 规则 R2 只考虑可能按行对齐的多行公式环境；由于要求“每行恰好一个 &”，
# gather/multline 这类不使用 & 的环境自然不会被触发，保留它们是安全的。
ALIGN_ENVS = (
    "align", "align*", "flalign", "flalign*", "gather", "gather*",
    "multline", "multline*", "eqnarray", "eqnarray*",
)

# 明显是同一行公式续行的行尾字符：此时不能插入 \\。
CONTINUATION_ENDINGS = ("&", "{", "(", "+", "-", "=")

LOG_UNDEF_REF_RE = re.compile(r"Reference `([^']+)'[^\n]*undefined")
LOG_UNDEF_CITE_RE = re.compile(r"Citation `([^']+)'[^\n]*undefined")
LOG_RERUN_RE = re.compile(r"Rerun to get (?:cross-references right|citations correct)")
LOG_PDF_RE = re.compile(r"Output written on\s+\"?([^\s\"]*\.pdf)")
LOG_FILELINE_RE = re.compile(r"^((?:[A-Za-z]:)?[^\s:()]*\.tex):(\d+):\s*(.*)$")
LOG_BANG_RE = re.compile(r"^!\s*(.*)$")
LOG_LNUM_RE = re.compile(r"^l\.(\d+)\s?(.*)$")

WARNING_PREFIXES = (
    "LaTeX Warning", "LaTeX Font Warning", "Package ", "Class ",
    "Overfull", "Underfull", "LaTeX Info", "LaTeX Font Info",
)

SKIP_DIRS = {".git", ".svn", "__pycache__", "node_modules"}
SKIP_SUFFIX = {
    ".aux", ".log", ".out", ".toc", ".lof", ".lot", ".bbl", ".blg", ".fls",
    ".fdb_latexmk", ".synctex.gz", ".nav", ".snm", ".vrb", ".idx", ".ilg",
    ".ind", ".xdv", ".dvi",
}
MAX_COPY_BYTES = 25 * 1024 * 1024


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def read_text(path):
    """utf-8-sig / utf-8 / latin-1 依次尝试，失败则 replace；统一成 \\n 换行。"""
    data = Path(path).read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def detect_newline(path):
    data = Path(path).read_bytes()
    return "\r\n" if b"\r\n" in data else "\n"


def write_text(path, text, newline="\n"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = text if newline == "\n" else text.replace("\n", newline)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(body)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return str(path)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def line_starts(text):
    starts = [0]
    for m in re.finditer("\n", text):
        starts.append(m.end())
    return starts


def line_no(starts, pos):
    return bisect.bisect_right(starts, pos)


def mask_comments(text):
    """把注释字符替换成等长空格（保留换行），保证偏移量与原文一一对应。"""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "%":
            while i < n and text[i] not in "\r\n":
                out[i] = " "
                i += 1
            continue
        i += 1
    return "".join(out)


def split_keys(raw):
    return [k.strip() for k in raw.split(",") if k.strip() and k.strip() != "*"]


def rel_posix(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


def common_parent(paths):
    dirs = [str(Path(p).resolve().parent) for p in paths if p is not None]
    if not dirs:
        return None
    try:
        return Path(os.path.commonpath(dirs))
    except ValueError:
        return Path(dirs[0])


def deep_find(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = deep_find(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = deep_find(v, key)
            if r is not None:
                return r
    return None


def run_command(cmd, cwd, timeout=240):
    try:
        proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                              capture_output=True, text=True, errors="replace",
                              timeout=timeout)
        return {"returncode": proc.returncode, "stdout": proc.stdout or "",
                "stderr": proc.stderr or ""}
    except FileNotFoundError:
        return {"returncode": -127, "stdout": "",
                "stderr": "command not found: %s" % cmd[0]}
    except subprocess.TimeoutExpired:
        return {"returncode": -999, "stdout": "",
                "stderr": "timeout after %ss" % timeout}
    except OSError as exc:
        return {"returncode": -998, "stdout": "", "stderr": "OS error: %s" % exc}


def engine_version(engine):
    for flag in ("--version", "-version"):
        res = run_command([engine, flag], cwd=None, timeout=30)
        if res["returncode"] == 0 and res["stdout"].strip():
            return res["stdout"].strip().splitlines()[0]
    return None


# ---------------------------------------------------------------------------
# 源码扫描
# ---------------------------------------------------------------------------

class Doc(object):
    """一个 .tex 文件的原文、掩码文本与结构化 token。"""

    def __init__(self, path, rel, text):
        self.path = path
        self.rel = rel
        self.text = text
        self.masked = mask_comments(text)
        self.starts = line_starts(text)
        self.labels = []   # {key,start,end,line}
        self.refs = []     # {cmd,key,key_start,key_end,line}
        self.cites = []    # {cmd,key,line}
        self.bibitems = []
        self.bibliography = []
        self.addbib = []
        self.uses_biblatex = bool(BIBLATEX_RE.search(self.masked))
        self.is_main = bool(DOCUMENTCLASS_RE.search(self.masked))
        self.has_begin_document = bool(BEGIN_DOC_RE.search(self.masked))
        self.edits = []

    def scan(self):
        for m in LABEL_RE.finditer(self.masked):
            self.labels.append({
                "key": m.group(1).strip(),
                "start": m.start(1),
                "end": m.end(1),
                "line": line_no(self.starts, m.start(1)),
            })
        for m in REF_RE.finditer(self.masked):
            raw = m.group(2)
            base = m.start(2)
            cursor = 0
            for part in raw.split(","):
                idx = raw.find(part, cursor)
                if idx < 0:
                    idx = cursor
                cursor = idx + len(part)
                k = part.strip()
                if not k:
                    continue
                lead = len(part) - len(part.lstrip())
                self.refs.append({
                    "cmd": m.group(1),
                    "key": k,
                    "key_start": base + idx + lead,
                    "key_end": base + idx + lead + len(k),
                    "line": line_no(self.starts, base + idx),
                })
        for m in CITE_RE.finditer(self.masked):
            for k in split_keys(m.group(2)):
                self.cites.append({
                    "cmd": m.group(1), "key": k,
                    "line": line_no(self.starts, m.start()),
                })
        for m in BIBITEM_RE.finditer(self.masked):
            self.bibitems.append(m.group(1).strip())
        for m in BIBLIOGRAPHY_RE.finditer(self.masked):
            self.bibliography.extend(split_keys(m.group(1)))
        for m in ADDBIB_RE.finditer(self.masked):
            self.addbib.append(m.group(1).strip())

    def propose(self, start, end, new, rule, reason, confidence="high",
                review=False):
        self.edits.append({
            "start": start,
            "end": end,
            "new": new,
            "rule": rule,
            "reason": reason,
            "confidence": confidence,
            "review_required": review,
            "line": line_no(self.starts, start),
            "before": self.text[start:end],
            "after": new,
        })

    def apply(self):
        """按偏移量应用编辑；重叠的编辑跳过并记录，绝不产生错位。"""
        ordered = sorted(self.edits, key=lambda e: (e["start"], e["end"]))
        out = []
        cursor = 0
        applied, skipped = [], []
        for e in ordered:
            if e["start"] < cursor:
                skipped.append(dict(e, skip_reason="与前面的改动重叠，已跳过"))
                continue
            out.append(self.text[cursor:e["start"]])
            out.append(e["new"])
            cursor = e["end"]
            applied.append(e)
        out.append(self.text[cursor:])
        new_text = "".join(out)
        return new_text, applied, skipped


def scan_bib(path):
    raw = read_text(path)
    keys = set()
    for m in re.finditer(r"@\w+\s*[\(\{]\s*([^,\s\)\}]+)", raw):
        keys.add(m.group(1))
    return keys


# ---------------------------------------------------------------------------
# 规则 R1：重复标签与引用同步
# ---------------------------------------------------------------------------

def collect_label_index(docs):
    index = {}
    for d in docs:
        for lab in d.labels:
            index.setdefault(lab["key"], []).append((d, lab))
    return index


def plan_duplicate_labels(index, taken):
    """重复标签：保留第一个（按路径、行号、偏移排序），其余改成 key-2 / key-3 …"""
    rename = {}
    report = []
    for key in sorted(index):
        defs = index[key]
        if len(defs) < 2:
            continue
        order = sorted(defs, key=lambda t: (t[0].rel, t[1]["line"], t[1]["start"]))
        keeper = order[0]
        report.append({
            "key": key,
            "kept": {"file": keeper[0].rel, "line": keeper[1]["line"]},
            "renamed": [],
        })
        n = 2
        for d, lab in order[1:]:
            new = "%s-%d" % (key, n)
            while new in taken:
                n += 1
                new = "%s-%d" % (key, n)
            taken.add(new)
            rename[(d.rel, lab["start"])] = new
            report[-1]["renamed"].append(
                {"file": d.rel, "line": lab["line"], "new_key": new})
            d.propose(
                lab["start"], lab["end"], new,
                rule="duplicate_label",
                reason=("标签 %s 在本工程中定义 %d 次；保留 %s:%d 的第一个定义，"
                        "此处的定义重命名为 %s 以保证 \\label 唯一"
                        % (key, len(defs), keeper[0].rel, keeper[1]["line"], new)),
                confidence="high",
            )
            n += 1
    return rename, report


def plan_ref_sync(docs, index, rename, manual_review):
    """把指向重复标签的 \\ref/\\eqref 同步到“同文件内最近的前置定义”。

    只对能确定解析顺序的引用动手：同文件内存在位于该引用之前的定义。
    跨文件或引用之前没有定义时无法判定作者意图，保留原样并记入 manual_review。
    """
    synced = []
    for d in docs:
        for ref in d.refs:
            if ref["cmd"] not in ("ref", "eqref"):
                continue
            defs = index.get(ref["key"], [])
            if len(defs) < 2:
                continue
            preceding = [
                lab for (dd, lab) in defs
                if dd.rel == d.rel
                and (lab["line"], lab["start"]) < (ref["line"], ref["key_start"])
            ]
            if not preceding:
                manual_review.append({
                    "file": d.rel,
                    "line": ref["line"],
                    "key": ref["key"],
                    "kind": "ambiguous_duplicate_reference",
                    "message": ("\\%s{%s} 指向重复标签，且同文件内没有位于其之前的定义，"
                                "无法判断作者意图；保留原 key，需人工确认"
                                % (ref["cmd"], ref["key"])),
                })
                continue
            nearest = max(preceding, key=lambda lab: (lab["line"], lab["start"]))
            new_key = rename.get((d.rel, nearest["start"]))
            if not new_key:
                continue  # 最近的前置定义就是保留的第一个定义，无需改动
            d.propose(
                ref["key_start"], ref["key_end"], new_key,
                rule="ref_sync",
                reason=("\\%s{%s} 位于 %s:%d 的重复定义之后，按 LaTeX 解析顺序应指向"
                        "该定义；已同步为 %s"
                        % (ref["cmd"], ref["key"], d.rel, nearest["line"], new_key)),
                confidence="high",
            )
            ref["new_key"] = new_key
            synced.append({"file": d.rel, "line": ref["line"],
                           "old": ref["key"], "new": new_key})
    return synced


# ---------------------------------------------------------------------------
# 规则 R2：align 行分隔修复
# ---------------------------------------------------------------------------

def ends_with_rowbreak(s):
    return bool(re.search(r"\\\\\s*(\[[^\]]*\]\s*)?$", s))


def unescaped_amp_count(s):
    """统计未转义的 &（对齐分隔符），避免把 \\& 当成分隔符。"""
    count = 0
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            i += 2
            continue
        if c == "&":
            count += 1
        i += 1
    return count


def find_align_bodies(masked):
    bodies = []
    for m in BEGIN_ENV_RE.finditer(masked):
        env = m.group(1).strip()
        if env not in ALIGN_ENVS:
            continue
        end_tag = "\\end{%s}" % env
        end = masked.find(end_tag, m.end())
        if end < 0:
            continue
        bodies.append((env, m.end(), end))
    return bodies


def plan_align_rowbreaks(doc):
    """仅当能安全判定时补 \\\\：当前行与下一行相邻非空、各恰好一个 &、当前行
    不以 \\\\ 结尾、当前行不以明显续行符结尾。"""
    fixed = []
    for env, b, e in find_align_bodies(doc.masked):
        body = doc.masked[b:e]
        lines = []
        pos = b
        for ln in body.split("\n"):
            lines.append((pos, ln))
            pos += len(ln) + 1
        for i in range(len(lines) - 1):
            cur_pos, cur_raw = lines[i]
            cur_s = cur_raw.strip()
            if not cur_s:
                continue
            # 找下一个非空行；中间有空行则不是“紧接”，跳过。
            j = i + 1
            while j < len(lines) and not lines[j][1].strip():
                j += 1
            if j >= len(lines) or j != i + 1:
                continue
            nxt_s = lines[j][1].strip()
            if not nxt_s:
                continue
            if ends_with_rowbreak(cur_s):
                continue
            if cur_s.endswith(CONTINUATION_ENDINGS):
                continue  # 明显是同一行公式的续行
            if unescaped_amp_count(cur_s) != 1 or unescaped_amp_count(nxt_s) != 1:
                continue  # 多列或空列无法安全判定行边界
            insert_at = cur_pos + len(cur_raw)
            doc.propose(
                insert_at, insert_at, ROW_BREAK,
                rule="align_rowbreak",
                reason=("%s 环境中相邻两行各恰好一个 &，且当前行不以 \\\\ 结尾，"
                        "判定为缺少行分隔" % env),
                confidence="high",
            )
            fixed.append({"file": doc.rel,
                          "line": line_no(doc.starts, cur_pos),
                          "env": env, "confidence": "high"})
    return fixed


# ---------------------------------------------------------------------------
# 规则 R3：未定义引用/文献，只记录不修改
# ---------------------------------------------------------------------------

def plan_undefined(docs, defined_labels, bib_keys):
    unresolved_refs, unresolved_cites = [], []
    bibitems = {b for d in docs for b in d.bibitems}
    defined_cites = bib_keys | bibitems
    for d in docs:
        for ref in d.refs:
            key = ref.get("new_key", ref["key"])
            if key in defined_labels:
                continue
            unresolved_refs.append({
                "file": d.rel,
                "line": ref["line"],
                "key": ref["key"],
                "command": "\\" + ref["cmd"],
                "kind": "undefined_reference",
                "action": "kept",
                "message": "未定义引用；本脚本不做模糊匹配，保留原样，需人工确认",
            })
        for c in d.cites:
            if c["key"] in defined_cites:
                continue
            unresolved_cites.append({
                "file": d.rel, "line": c["line"], "key": c["key"],
                "command": "\\" + c["cmd"], "kind": "undefined_citation",
                "action": "kept",
                "message": "文献库中找不到该 key；保留原样（不编造条目），需补 .bib 或改正 key",
            })
    return unresolved_refs, unresolved_cites


# ---------------------------------------------------------------------------
# 工程复制与构建
# ---------------------------------------------------------------------------

def copy_project(root, dst, exclude=None):
    root = Path(root).resolve()
    dst = Path(dst)
    skip_dirs = set(SKIP_DIRS)
    if exclude is not None:
        skip_dirs.add(Path(exclude).resolve().as_posix())
    copied = []
    for dirpath, dirnames, filenames in os.walk(root):
        keep = []
        for d in dirnames:
            full = (Path(dirpath) / d).resolve().as_posix()
            if d in SKIP_DIRS or full in skip_dirs:
                continue
            keep.append(d)
        dirnames[:] = keep
        for name in filenames:
            src = Path(dirpath) / name
            if src.suffix.lower() in SKIP_SUFFIX:
                continue
            try:
                if src.stat().st_size > MAX_COPY_BYTES:
                    continue
            except OSError:
                continue
            rel = src.relative_to(root)
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copyfile(src, target)
                copied.append(rel.as_posix())
            except (OSError, shutil.Error):
                continue
    return copied


def choose_main(docs):
    best, best_score = None, -1
    for d in docs:
        score = 0
        if d.is_main:
            score += 10
        if d.has_begin_document:
            score += 5
        name = Path(d.rel).name.lower()
        if name in ("main.tex", "master.tex", "root.tex", "document.tex",
                    "paper.tex", "article.tex", "manuscript.tex", "thesis.tex"):
            score += 4
        if name == "main.tex":
            score += 2
        score += min(len(d.text) // 1000, 5)
        if score > best_score:
            best_score, best = score, d
    return best


def detect_bib_tool(docs):
    if any(d.uses_biblatex for d in docs):
        return "biber"
    if any(d.bibliography for d in docs):
        return "bibtex"
    return None


def summarize_log(text):
    info = {"errors": [], "warnings": [], "undef_refs": [], "undef_cites": [],
            "rerun": False, "pdf": None, "error_count": 0}
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        m = LOG_UNDEF_REF_RE.search(line)
        if m and m.group(1) not in info["undef_refs"]:
            info["undef_refs"].append(m.group(1))
        m = LOG_UNDEF_CITE_RE.search(line)
        if m and m.group(1) not in info["undef_cites"]:
            info["undef_cites"].append(m.group(1))
        if LOG_RERUN_RE.search(line):
            info["rerun"] = True
        m = LOG_PDF_RE.search(line)
        if m:
            info["pdf"] = m.group(1)
        fm = LOG_FILELINE_RE.match(line.strip().lstrip("("))
        body = None
        if fm:
            body = fm.group(3).strip()
            where = "%s:%s" % (fm.group(1), fm.group(2))
        else:
            bm = LOG_BANG_RE.match(line.strip())
            if bm:
                body = bm.group(1).strip()
                where = None
                for j in range(idx + 1, min(idx + 4, len(lines))):
                    lm = LOG_LNUM_RE.match(lines[j])
                    if lm:
                        where = "l.%s" % lm.group(1)
                        break
        if body is None:
            continue
        warning_like = body.startswith(WARNING_PREFIXES) and "Error" not in body
        if warning_like:
            if body not in info["warnings"] and len(info["warnings"]) < 30:
                info["warnings"].append(body)
            continue
        info["error_count"] += 1
        entry = (where + ": " + body) if where else body
        if entry not in info["errors"] and len(info["errors"]) < 30:
            info["errors"].append(entry)
    return info


def build_project(base_dir, main_rel, max_rounds, engine, bib_tool):
    cwd = Path(base_dir) / Path(main_rel).parent
    name = Path(main_rel).name
    stem = Path(main_rel).stem
    log_path = cwd / (stem + ".log")
    pdf_path = cwd / (stem + ".pdf")
    records = []
    errors, warnings = [], []
    converged = False
    last_rc = None
    bib_note = None

    is_latexmk = "latexmk" in Path(str(engine)).name.lower()
    for rnd in range(1, max_rounds + 1):
        if is_latexmk:
            cmd = [engine, "-pdf", "-interaction=nonstopmode",
                   "-file-line-error", "-halt-on-error", name]
        else:
            cmd = [engine, "-interaction=nonstopmode", "-file-line-error",
                   "-halt-on-error", name]
        res = run_command(cmd, cwd, timeout=300)
        log_text = read_text(log_path) if log_path.exists() else ""
        info = summarize_log(log_text)
        converged = (res["returncode"] == 0 and info["error_count"] == 0
                     and not info["rerun"] and not info["undef_refs"]
                     and not info["undef_cites"])
        errors = info["errors"]
        if info["warnings"]:
            warnings = info["warnings"]
        last_rc = res["returncode"]
        records.append({
            "round": rnd, "step": "latex", "command": " ".join(cmd),
            "returncode": res["returncode"], "exit_ok": res["returncode"] == 0,
            "converged": converged, "errors": len(info["errors"]),
            "undef_refs": info["undef_refs"], "undef_cites": info["undef_cites"],
            "stderr_tail": (res["stderr"] or "")[-400:],
        })
        if res["returncode"] != 0:
            break
        if rnd == 1 and bib_tool and not is_latexmk:
            aux_path = cwd / (stem + ".aux")
            aux_text = read_text(aux_path) if aux_path.exists() else ""
            if bib_tool == "bibtex":
                need_cite = "\\citation" in aux_text
            else:
                need_cite = ("\\abx@aux@cite" in aux_text
                             or "\\citation" in aux_text)
            if not need_cite:
                records.append({
                    "round": rnd, "step": bib_tool,
                    "command": "(skipped)",
                    "returncode": 0, "exit_ok": True,
                    "stderr_tail": "aux 中没有 \\citation，无需运行 %s" % bib_tool,
                })
            else:
                tool = shutil.which(bib_tool)
                if tool:
                    bcmd = [tool, stem]
                    bres = run_command(bcmd, cwd, timeout=180)
                    records.append({
                        "round": rnd, "step": bib_tool,
                        "command": " ".join(bcmd),
                        "returncode": bres["returncode"],
                        "exit_ok": bres["returncode"] == 0,
                        "stderr_tail": (bres["stderr"] or "")[-400:],
                    })
                    if bres["returncode"] != 0:
                        bib_note = ("%s 运行失败（rc=%d），参考文献可能未生成；见构建记录"
                                    % (bib_tool, bres["returncode"]))
                else:
                    records.append({
                        "round": rnd, "step": bib_tool,
                        "command": bib_tool + " " + stem,
                        "returncode": -127, "exit_ok": False,
                        "stderr_tail": "tool not found",
                    })
                    bib_note = "未找到 %s，参考文献未生成" % bib_tool
        if converged:
            break

    pdf_exists = pdf_path.exists()
    if last_rc != 0 or errors:
        status = "failed"
    elif converged and pdf_exists:
        status = "ok"
    elif pdf_exists:
        status = "partial"
    else:
        status = "failed"

    final_log_text = read_text(log_path) if log_path.exists() else ""
    log_summary = {
        "final": summarize_log(final_log_text),
        "log_tail": final_log_text[-2000:] if final_log_text else "",
    }
    return {
        "status": status,
        "engine": engine,
        "engine_version": engine_version(engine),
        "main_tex": name,
        "workdir": str(Path(base_dir).resolve()),
        "pdf": str(pdf_path.resolve()) if pdf_exists else None,
        "log": str(log_path.resolve()) if log_path.exists() else None,
        "rounds_attempted": len([r for r in records if r["step"] == "latex"]),
        "converged": converged,
        "bib_tool": bib_tool,
        "bib_note": bib_note,
        "errors": errors,
        "warnings": warnings[:10],
        "log_summary": log_summary,
        "records": records,
    }


def find_engine(preferred=None):
    if preferred:
        return preferred
    for cand in ("pdflatex", "xelatex", "lualatex", "latexmk"):
        if shutil.which(cand):
            return cand
    return None


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def _is_relative_to(path, base):
    try:
        path.relative_to(base)
        return True
    except ValueError:
        return False


def collect_tex(scan_dirs, skip_paths):
    files, seen = [], set()
    skip_paths = {Path(p).resolve() for p in (skip_paths or [])}
    for d in scan_dirs:
        if not d:
            continue
        d = Path(d)
        if not d.exists():
            continue
        for p in sorted(d.rglob("*.tex")):
            if not p.is_file():
                continue
            key = str(p.resolve())
            if key in seen:
                continue
            rp = p.resolve()
            if any(_is_relative_to(rp, sp) for sp in skip_paths):
                continue
            seen.add(key)
            files.append(p)
    return files


def guess_contract_value(key, deliverables):
    low = key.lower()
    if low in ("deliverables", "deliverable", "files", "outputs", "artifacts",
               "corrected_files", "editable_files"):
        return [d["path"] for d in deliverables if d["path"].endswith(".tex")]
    if low in ("notes", "note", "comments", "summary_text"):
        return "见 fix_report.json 与 result.json 的 summary/uncertainty 字段"
    return None


def fill_contract(result, contract, deliverables):
    """把 case.json 中 output_contract 声明的字段回填进 result。

    已有的字段保留（脚本真实产物优先），缺失且无法诚实推导的字段置 null。
    """
    if isinstance(contract, dict):
        for k in contract.keys():
            if k not in result:
                result[k] = guess_contract_value(k, deliverables)
    elif isinstance(contract, list):
        for k in contract:
            if isinstance(k, str) and k not in result:
                result[k] = guess_contract_value(k, deliverables)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="LaTeX 保守修复：重复标签/align 行分隔 + 未定义项记录 + 多轮构建 + 报告")
    parser.add_argument("--input-dir", default=os.environ.get("LATEX_FIX_INPUT", "/input"))
    parser.add_argument("--work-dir", default=os.environ.get("LATEX_FIX_WORK", "/app/work"))
    parser.add_argument("--output-dir", default=os.environ.get("LATEX_FIX_OUTPUT", "/app/output"))
    parser.add_argument("--project-dir", default=None,
                        help="工程根目录；缺省扫描 work-dir 与 input-dir")
    parser.add_argument("--corrected-name", default="corrected",
                        help="输出子目录名（默认 corrected）")
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--no-compile", action="store_true")
    parser.add_argument("--no-recheck", action="store_true",
                        help="修复后不调用 latex_check.py 复核")
    parser.add_argument("--engine", default=None)
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.datetime.now(datetime.timezone.utc).isoformat()

    case_meta = {"case_id": None, "output_contract": None}
    sources, uncertainty, change_records = [], [], []
    manual_review, unresolved_refs, unresolved_cites = [], [], []
    deliverables = []

    try:
        case_path = input_dir / "case.json"
        case_json = None
        if case_path.exists():
            try:
                case_json = json.loads(read_text(case_path))
            except json.JSONDecodeError as exc:
                uncertainty.append("case.json 解析失败：%s" % exc)
                case_json = {}
            case_meta["case_id"] = deep_find(case_json, "case_id") or deep_find(case_json, "id")
            case_meta["output_contract"] = deep_find(case_json, "output_contract")
            sources.append({"role": "case", "path": str(case_path.resolve()),
                            "sha256": sha256_file(case_path)})
        task_path = input_dir / "task.md"
        if task_path.exists():
            sources.append({"role": "task", "path": str(task_path.resolve()),
                            "sha256": sha256_file(task_path)})

        skip_paths = {output_dir.resolve(), (output_dir / args.corrected_name).resolve()}
        if args.project_dir:
            scan_dirs = [Path(args.project_dir)]
        else:
            # 优先用工作目录：避免 /input 与 /app/work 的同一份材料被当成两个工程。
            scan_dirs = [work_dir] if collect_tex([work_dir], skip_paths) else [input_dir]
        tex_files = collect_tex(scan_dirs, skip_paths)

        if not tex_files:
            contract = case_meta.get("output_contract")
            result = {
                "case_id": case_meta.get("case_id"),
                "status": "no_input",
                "summary": {"message": "未找到 .tex 文件，未做任何修改"},
                "compile": {"status": "skipped", "reason": "没有 .tex 可编译"},
                "build": {"status": "skipped", "reason": "没有 .tex 可编译"},
                "deliverables": [],
                "issues": [],
                "output_contract": contract,
                "sources": sources,
                "uncertainty": ["未在 %s 找到 .tex；请确认材料已复制到工作目录"
                                % ", ".join(str(d) for d in scan_dirs)],
                "change_records": [],
                "generated_at": generated_at,
                "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            }
            fill_contract(result, contract, deliverables)
            write_json(output_dir / "result.json", result)
            print(json.dumps({"status": "no_input"}, ensure_ascii=False))
            return 0

        project_root = common_parent(tex_files) or work_dir
        docs = []
        for p in tex_files:
            d = Doc(p, rel_posix(p, project_root), read_text(p))
            d.scan()
            docs.append(d)
            sources.append({"role": "tex", "path": str(p.resolve()),
                            "sha256": sha256_file(p)})
        bib_keys = set()
        for p in sorted(project_root.rglob("*.bib")):
            if p.is_file():
                bib_keys |= scan_bib(p)
                sources.append({"role": "bib", "path": str(p.resolve()),
                                "sha256": sha256_file(p)})

        # ---- 规则 R1：重复标签与 \\ref/\\eqref 同步 ----
        index = collect_label_index(docs)
        taken = set(index.keys())
        rename, dup_report = plan_duplicate_labels(index, taken)
        ref_sync = plan_ref_sync(docs, index, rename, manual_review)

        # ---- 规则 R2：align 行分隔 ----
        align_fixed = []
        for d in docs:
            align_fixed.extend(plan_align_rowbreaks(d))

        # ---- 规则 R3：未定义引用/文献只记录 ----
        defined_labels = set(index.keys()) | set(rename.values())
        unresolved_refs, unresolved_cites = plan_undefined(
            docs, defined_labels, bib_keys)

        # ---- 应用改动并写 corrected/ ----
        corrected_root = output_dir / args.corrected_name
        if corrected_root.exists():
            shutil.rmtree(corrected_root, ignore_errors=True)
        copied = copy_project(project_root, corrected_root, exclude=output_dir)

        file_reports = []
        all_diffs = []
        for d in docs:
            new_text, applied, skipped = d.apply()
            if new_text != d.text:
                write_text(corrected_root / d.rel, new_text,
                           newline=detect_newline(d.path))
            diff = "".join(difflib.unified_diff(
                d.text.splitlines(True), new_text.splitlines(True),
                fromfile="a/" + d.rel, tofile="b/" + d.rel, n=2))
            if diff:
                all_diffs.append(diff)
            for e in applied:
                change_records.append({
                    "path": d.rel,
                    "action": "auto_fix",
                    "rule": e["rule"],
                    "line": e["line"],
                    "before": e["before"],
                    "after": e["after"],
                    "reason": e["reason"],
                    "confidence": e["confidence"],
                    "review_required": e["review_required"],
                })
            if applied or skipped:
                out_path = corrected_root / d.rel
                after_bytes = (out_path.read_bytes() if out_path.exists()
                               else d.path.read_bytes())
                file_reports.append({
                    "path": d.rel,
                    "source_path": str(d.path.resolve()),
                    "sha256_before": sha256_file(d.path),
                    "sha256_after": sha256_bytes(after_bytes),
                    "changed": new_text != d.text,
                    "changes": applied,
                    "skipped_changes": skipped,
                    "diff": diff,
                })

        if all_diffs:
            write_text(output_dir / "changes.diff", "".join(all_diffs), newline="\n")

        # ---- 构建（可选，诚实降级）----
        main_doc = choose_main(docs)
        main_rel = main_doc.rel if main_doc else None
        if args.no_compile:
            build = {"status": "skipped", "reason": "--no-compile 指定跳过",
                     "main_tex": main_rel}
        else:
            engine = find_engine(args.engine)
            if not engine:
                build = {"status": "unavailable",
                         "reason": "未找到 pdflatex/xelatex/lualatex/latexmk，"
                                   "未执行编译，也未臆造编译结果",
                         "main_tex": main_rel, "engine": None, "converged": None}
            elif not main_doc:
                build = {"status": "skipped",
                         "reason": "未找到含 \\documentclass 的主文件", "main_tex": None}
            else:
                build = build_project(corrected_root, main_rel, args.max_rounds,
                                      engine, detect_bib_tool(docs))
                if build.get("pdf"):
                    deliverables.append({"path": build["pdf"], "role": "pdf_preview"})
                if build.get("bib_note"):
                    uncertainty.append(build["bib_note"])

        # ---- 修复后复核（调用 latex_check.py 静态诊断 corrected/）----
        post_check = {"status": "skipped", "reason": "--no-recheck 指定跳过"}
        checker = Path(__file__).resolve().parent / "latex_check.py"
        if not args.no_recheck and checker.exists():
            tmp_dir = Path(tempfile.mkdtemp(prefix="latex_recheck_"))
            cmd = [sys.executable, str(checker),
                   "--input-dir", str(corrected_root),
                   "--work-dir", str(corrected_root),
                   "--project-dir", str(corrected_root),
                   "--output-dir", str(tmp_dir)]
            res = run_command(cmd, None, timeout=300)
            issues_path = tmp_dir / "issues.json"
            remaining = []
            if issues_path.exists():
                try:
                    remaining = json.loads(read_text(issues_path))
                except json.JSONDecodeError:
                    remaining = []
            counts = {}
            for it in remaining:
                cat = it.get("category", "unknown")
                counts[cat] = counts.get(cat, 0) + 1
            post_check = {
                "status": "ok" if res["returncode"] == 0 and not remaining else "issues",
                "returncode": res["returncode"],
                "issues_total": len(remaining),
                "issues_by_category": counts,
                "issues": remaining[:50],
                "stderr_tail": (res["stderr"] or "")[-300:],
            }
            if remaining:
                uncertainty.append(
                    "修复后复核仍有 %d 项问题（见 post_check.issues），"
                    "其中静态未定义项需以最终编译日志为准" % len(remaining))
            shutil.rmtree(tmp_dir, ignore_errors=True)
        elif not args.no_recheck:
            post_check = {"status": "unavailable",
                          "reason": "同目录未找到 latex_check.py，未做复核"}

        # ---- 汇总 ----
        by_rule = {}
        for rec in change_records:
            by_rule[rec["rule"]] = by_rule.get(rec["rule"], 0) + 1
        changed_files = [f["path"] for f in file_reports if f["changed"]]
        for rel in changed_files:
            deliverables.append({"path": str((corrected_root / rel).resolve()),
                                 "role": "corrected_tex"})
        deliverables.append({"path": str((output_dir / "fix_report.json").resolve()),
                             "role": "fix_report"})
        if all_diffs:
            deliverables.append({"path": str((output_dir / "changes.diff").resolve()),
                                 "role": "diff"})

        unresolved_total = len(unresolved_refs) + len(unresolved_cites)
        if build.get("status") == "failed":
            status = "compile_failed"
        elif unresolved_total or manual_review:
            status = "fixed_with_unresolved"
        elif change_records:
            status = "fixed"
        else:
            status = "no_change"

        if build.get("status") == "unavailable":
            uncertainty.append("编译器不可用：%s" % build.get("reason"))
        if build.get("status") == "partial":
            uncertainty.append("已生成 PDF 但交叉引用/引用未收敛，见 build.records")
        if unresolved_refs:
            uncertainty.append("有 %d 个未定义 \\ref 无法安全自动修复，已保留原样并记录"
                               % len(unresolved_refs))
        if unresolved_cites:
            uncertainty.append("有 %d 个未定义 \\cite 已保留（不编造文献条目）"
                               % len(unresolved_cites))
        if manual_review:
            uncertainty.append("有 %d 个指向重复标签的引用无法确定解析顺序，已保留并记录"
                               % len(manual_review))
        if not change_records:
            uncertainty.append("未检出可安全自动修复的问题；若仍有编译错误，"
                               "请按 latex_check.py 的 issues.json 人工修复")

        summary = {
            "tex_files": len(docs),
            "bib_keys": len(bib_keys),
            "files_copied": len(copied),
            "files_changed": len(changed_files),
            "changes_total": len(change_records),
            "changes_by_rule": by_rule,
            "duplicate_label_groups": len(dup_report),
            "ref_synced": len(ref_sync),
            "align_rowbreak_fixed": len(align_fixed),
            "unresolved_references": len(unresolved_refs),
            "unresolved_citations": len(unresolved_cites),
            "manual_review": len(manual_review),
            "main_tex": main_rel,
            "build_status": build.get("status"),
            "post_check_status": post_check.get("status"),
        }

        fix_report = {
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
            "generated_at": generated_at,
            "case_id": case_meta.get("case_id"),
            "output_contract": case_meta.get("output_contract"),
            "project_root": str(project_root.resolve()),
            "corrected_root": str(corrected_root.resolve()),
            "summary": summary,
            "files": file_reports,
            "duplicate_labels": dup_report,
            "ref_sync": ref_sync,
            "unresolved_references": unresolved_refs,
            "unresolved_citations": unresolved_cites,
            "manual_review": manual_review,
            "build": build,
            "post_check": post_check,
        }
        write_json(output_dir / "fix_report.json", fix_report)

        contract = case_meta.get("output_contract")
        result = {
            "case_id": case_meta.get("case_id"),
            "status": status,
            "summary": summary,
            "corrected_dir": str(corrected_root.resolve()),
            "corrected_files": [d["path"] for d in deliverables
                                if d["role"] == "corrected_tex"],
            "deliverables": deliverables,
            "build": build,
            "compile": build,  # 与 latex_check.py 的字段名对齐，便于平台统一读取
            "post_check": post_check,
            "fix_report": "fix_report.json",
            "changes_file": "changes.diff" if all_diffs else None,
            "issues": unresolved_refs + unresolved_cites + manual_review,
            "output_contract": contract,
            "sources": sources,
            "uncertainty": uncertainty,
            "change_records": change_records,
            "generated_at": generated_at,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
        }
        fill_contract(result, contract, deliverables)

        write_json(output_dir / "result.json", result)
        print(json.dumps({"status": status,
                          "changes": len(change_records),
                          "unresolved_refs": len(unresolved_refs),
                          "unresolved_cites": len(unresolved_cites),
                          "build": build.get("status"),
                          "output_dir": str(output_dir.resolve())},
                         ensure_ascii=False))
        return 0

    except Exception as exc:  # noqa: BLE001 —— 任何失败都要留下可读结果
        contract = case_meta.get("output_contract")
        error_result = {
            "case_id": case_meta.get("case_id"),
            "status": "error",
            "summary": {"error": str(exc)},
            "compile": {"status": "error", "reason": "脚本内部异常"},
            "build": {"status": "error", "reason": "脚本内部异常"},
            "deliverables": deliverables,
            "issues": [],
            "output_contract": contract,
            "sources": sources,
            "uncertainty": ["脚本异常，未完成修复：%s" % exc],
            "change_records": change_records,
            "generated_at": generated_at,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
        }
        fill_contract(error_result, contract, deliverables)
        write_json(output_dir / "result.json", error_result)
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
