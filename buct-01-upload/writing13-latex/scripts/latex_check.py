#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LaTeX 静态诊断器：只做 undefined / multiply-defined / rerun 诊断。

纯 Python3 标准库实现，无第三方依赖，不做模糊匹配，不启动编译器。

功能
----
1. 静态分析所有 .tex / .bib：
   - \\label 重复定义（multiply-defined）
   - \\ref 系列 / \\cite 系列使用了未定义的 key（undefined）
   - \\bibitem 与 .bib 条目 key 收集
2. 解析已有 .log（来自历史构建，或 latex_fix.py 的编译）：
   - Reference `xxx' ... undefined
   - Citation `xxx' ... undefined
   - Label `xxx' multiply defined
   - Citation `xxx' multiply defined
   - Rerun to get cross-references right / Rerun to get citations correct

输出
----
- issues.json   : 检出问题列表（detector 区分 tex_static / log）
- result.json   : case_id / status / sources / uncertainty / change_records，
                  并回填 case.json 中 output_contract 声明的字段（缺失置 null）。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from pathlib import Path

TOOL_NAME = "latex_check.py"
TOOL_VERSION = "2.0.0"

# ---------------------------------------------------------------------------
# 正则定义
# ---------------------------------------------------------------------------

LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
REF_RE = re.compile(
    r"\\(?:ref|eqref|pageref|autoref|cref|Cref|nameref|vref|Vref|fref|Fref|zref|subref)\s*\{([^{}]+)\}"
)
CITE_RE = re.compile(
    r"\\(?:cite|citet|citep|cites|citealp|citealt|citeauthor|citeyear|citeyearpar|"
    r"parencite|textcite|supercite|autocite|smartcite|footcite|footcitetext|nocite)\s*\{([^{}]+)\}"
)
BIBITEM_RE = re.compile(r"\\bibitem(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
BIBLIOGRAPHY_RE = re.compile(r"\\bibliography\s*\{([^{}]+)\}")
ADDBIBRESOURCE_RE = re.compile(r"\\(?:addbibresource|addglobalbib)\s*\{([^{}]+)\}")
DOCUMENTCLASS_RE = re.compile(r"\\documentclass")
BEGIN_DOC_RE = re.compile(r"\\begin\s*\{document\}")
BIBLATEX_RE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\s*\{[^{}]*biblatex")

LOG_UNDEF_REF_RE = re.compile(r"Reference `([^']+)'[^\n]*undefined")
LOG_UNDEF_CITE_RE = re.compile(r"Citation `([^']+)'[^\n]*undefined")
LOG_DUP_LABEL_RE = re.compile(r"Label `([^']+)' multiply defined")
LOG_DUP_CITE_RE = re.compile(r"Citation `([^']+)' multiply defined")
LOG_RERUN_REF_RE = re.compile(r"Rerun to get cross-references right")
LOG_RERUN_CITE_RE = re.compile(r"Rerun to get citations correct")
LOG_USER_TEX_RE = re.compile(r"\(([^\s()]*\.tex)")


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def read_text(path):
    """读取文本文件，依次尝试 utf-8-sig / utf-8 / latin-1，失败则 errors=replace。"""
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def strip_tex_comments(text):
    """去掉 LaTeX 注释（% 到行尾），保留转义 \\% 与换行，确保行号不变。"""
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "\\":
                out.append("\\\\")
                i += 2
                continue
            if nxt == "%":
                out.append("\\%")
                i += 2
                continue
        if c == "%":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return str(path)


def sha256_of_bytes(data):
    return hashlib.sha256(data).hexdigest()


def rel_to_root(path, root):
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(Path(path).resolve())


def common_parent(paths):
    """计算一组文件的最深公共父目录，用于生成可读的相对路径。"""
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


def split_keys(raw):
    keys = []
    for part in raw.split(","):
        k = part.strip()
        if k and k != "*":
            keys.append(k)
    return keys


# ---------------------------------------------------------------------------
# 工程发现与源码静态分析
# ---------------------------------------------------------------------------

def collect_project_files(dirs):
    tex, bib, log = [], [], []
    seen = set()
    for d in dirs:
        if not d:
            continue
        d = Path(d)
        if not d.exists():
            continue
        for p in d.rglob("*"):
            if not p.is_file():
                continue
            key = str(p.resolve())
            if key in seen:
                continue
            seen.add(key)
            suf = p.suffix.lower()
            if suf == ".tex":
                tex.append(p)
            elif suf == ".bib":
                bib.append(p)
            elif suf == ".log":
                log.append(p)
    return tex, bib, log


def scan_tex_file(path, root):
    raw_bytes = path.read_bytes()
    text = strip_tex_comments(read_text(path))
    rel = rel_to_root(path, root)
    labels = []
    refs = []
    cites = []
    bibitems = []
    bibliography_files = []
    addbibresources = []
    for ln, line in enumerate(text.splitlines(), 1):
        for m in LABEL_RE.finditer(line):
            labels.append({"key": m.group(1).strip(), "file": rel, "line": ln})
        for m in REF_RE.finditer(line):
            for k in split_keys(m.group(1)):
                refs.append({"key": k, "file": rel, "line": ln})
        for m in CITE_RE.finditer(line):
            for k in split_keys(m.group(1)):
                cites.append({"key": k, "file": rel, "line": ln})
        for m in BIBITEM_RE.finditer(line):
            bibitems.append({"key": m.group(1).strip(), "file": rel, "line": ln})
        for m in BIBLIOGRAPHY_RE.finditer(line):
            for name in split_keys(m.group(1)):
                bibliography_files.append(name)
        for m in ADDBIBRESOURCE_RE.finditer(line):
            addbibresources.append(m.group(1).strip())
    return {
        "path": path,
        "rel": rel,
        "sha256": sha256_of_bytes(raw_bytes),
        "size_bytes": len(raw_bytes),
        "labels": labels,
        "refs": refs,
        "cites": cites,
        "bibitems": bibitems,
        "bibliography_files": bibliography_files,
        "addbibresources": addbibresources,
        "has_documentclass": bool(DOCUMENTCLASS_RE.search(text)),
        "has_begin_document": bool(BEGIN_DOC_RE.search(text)),
        "uses_biblatex": bool(BIBLATEX_RE.search(text)),
    }


def scan_bib_file(path, root):
    raw_bytes = path.read_bytes()
    raw = read_text(path)
    rel = rel_to_root(path, root)
    keys = []
    # @type{key,  或  @type ( key  两种风格
    for m in re.finditer(r"@\w+\s*[\(\{]\s*([^,\s\)\}]+)", raw):
        keys.append({"key": m.group(1), "file": rel})
    return {
        "path": path,
        "rel": rel,
        "sha256": sha256_of_bytes(raw_bytes),
        "size_bytes": len(raw_bytes),
        "keys": keys,
    }


def choose_main_tex(scans):
    if not scans:
        return None
    best = None
    best_score = -1
    for s in scans:
        score = 0
        if s["has_documentclass"]:
            score += 10
        if s["has_begin_document"]:
            score += 5
        name = Path(s["rel"]).name.lower()
        if name in (
            "main.tex", "master.tex", "root.tex", "document.tex",
            "paper.tex", "article.tex", "manuscript.tex", "thesis.tex",
        ):
            score += 4
        if name == "main.tex":
            score += 2
        score += min(s["size_bytes"] // 1000, 5)
        if score > best_score:
            best_score = score
            best = s
    return best


# ---------------------------------------------------------------------------
# 日志解析（只识别 undefined / multiply-defined / rerun）
# ---------------------------------------------------------------------------

def _find_user_tex_before(lines, idx):
    """向上回溯最近打开的、看似用户工程的 .tex 文件。"""
    for j in range(idx, max(idx - 80, -1), -1):
        m = LOG_USER_TEX_RE.search(lines[j])
        if m:
            p = m.group(1)
            low = p.lower()
            if "texmf" in low or "/usr/" in low or "/tex/" in low or "\\tex\\" in low:
                continue
            return p
    return None


def _extract_input_line(line):
    m = re.search(r"on input line (\d+)", line)
    return int(m.group(1)) if m else None


def parse_log(text, log_rel):
    """解析一份 .log，只返回 undefined / multiply-defined / rerun 三类问题。"""
    lines = text.splitlines()
    issues = []
    flags = {"rerun_required": False}

    def add(category, severity, key, message, idx, evidence):
        issues.append({
            "id": "%s_%d" % (category, len(issues)),
            "category": category,
            "severity": severity,
            "file": _find_user_tex_before(lines, idx),
            "line": _extract_input_line(evidence),
            "key": key,
            "message": message,
            "evidence": evidence.strip(),
            "detector": "log",
            "source_log": log_rel,
        })

    for idx, line in enumerate(lines):
        m = LOG_UNDEF_REF_RE.search(line)
        if m:
            add("undefined_reference", "error", m.group(1),
                "引用 %s 未定义（日志）" % m.group(1), idx, line)
            continue
        m = LOG_UNDEF_CITE_RE.search(line)
        if m:
            add("undefined_citation", "error", m.group(1),
                "文献引用 %s 未定义（日志）" % m.group(1), idx, line)
            continue
        m = LOG_DUP_LABEL_RE.search(line)
        if m:
            add("multiply_defined_label", "error", m.group(1),
                "标签 %s 被多重定义（日志）" % m.group(1), idx, line)
            continue
        m = LOG_DUP_CITE_RE.search(line)
        if m:
            add("multiply_defined_citation", "error", m.group(1),
                "文献条目 %s 被多重定义（日志）" % m.group(1), idx, line)
            continue
        if LOG_RERUN_REF_RE.search(line) or LOG_RERUN_CITE_RE.search(line):
            flags["rerun_required"] = True
            add("rerun_required", "warning", None,
                "需要再次编译以更新交叉引用/引用（日志）", idx, line)

    return {"issues": issues, "flags": flags}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def build_result(case_meta, payload):
    result = {
        "case_id": case_meta.get("case_id"),
        "status": payload["status"],
        "summary": payload["summary"],
        "compile": payload["compile"],
        "issues_file": payload["issues_file"],
        "issues": payload["issues"],
        "output_contract": case_meta.get("output_contract"),
        "sources": payload["sources"],
        "uncertainty": payload["uncertainty"],
        "change_records": payload["change_records"],
        "generated_at": payload["generated_at"],
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                 "python": sys.version.split()[0]},
    }
    contract = case_meta.get("output_contract")
    if isinstance(contract, dict):
        for k in contract.keys():
            result.setdefault(k, None)
    elif isinstance(contract, list):
        for k in contract:
            result.setdefault(k, None)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="LaTeX 静态诊断：undefined / multiply-defined / rerun，不编译、不模糊匹配"
    )
    parser.add_argument("--input-dir", default=os.environ.get("LATEX_CHECK_INPUT", "/input"),
                        help="含 case.json 与 task.md 的目录")
    parser.add_argument("--work-dir", default=os.environ.get("LATEX_CHECK_WORK", "/app/work"),
                        help="工程工作目录（扫描 .tex/.bib/.log）")
    parser.add_argument("--output-dir", default=os.environ.get("LATEX_CHECK_OUTPUT", "/app/output"),
                        help="输出 issues.json / result.json 的目录")
    parser.add_argument("--project-dir", default=None,
                        help="额外扫描的项目目录；缺省扫描 work-dir 与 input-dir")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    generated_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    case_meta = {"case_id": None, "output_contract": None}

    try:
        # ---- 读取 case.json 与 task.md 元信息 ----
        case_path = input_dir / "case.json"
        case_json = None
        if case_path.exists():
            try:
                case_json = json.loads(read_text(case_path))
            except json.JSONDecodeError as exc:
                case_json = {"_parse_error": str(exc)}
            case_meta["case_id"] = deep_find(case_json, "case_id") or deep_find(case_json, "id")
            case_meta["output_contract"] = deep_find(case_json, "output_contract")

        sources = []
        uncertainty = []
        change_records = []

        if case_path.exists():
            sources.append({"role": "case", "path": str(case_path.resolve()),
                            "sha256": sha256_of_bytes(case_path.read_bytes())})
        task_path = input_dir / "task.md"
        if task_path.exists():
            sources.append({"role": "task", "path": str(task_path.resolve()),
                            "sha256": sha256_of_bytes(task_path.read_bytes())})

        # ---- 扫描工程文件 ----
        scan_dirs = [work_dir, input_dir]
        if args.project_dir:
            scan_dirs.append(Path(args.project_dir))
        tex_files, bib_files, log_files = collect_project_files(scan_dirs)

        project_root = common_parent(tex_files + bib_files + log_files)
        if project_root is None:
            project_root = work_dir if work_dir.exists() else input_dir

        tex_scans = [scan_tex_file(p, project_root) for p in sorted(tex_files)]
        bib_scans = [scan_bib_file(p, project_root) for p in sorted(bib_files)]

        for s in tex_scans:
            sources.append({"role": "tex", "path": str(s["path"].resolve()),
                            "sha256": s["sha256"], "size_bytes": s["size_bytes"]})
        for s in bib_scans:
            sources.append({"role": "bib", "path": str(s["path"].resolve()),
                            "sha256": s["sha256"], "size_bytes": s["size_bytes"]})

        # ---- 静态一致性分析 ----
        all_labels = {}
        all_refs = []
        all_cites = []
        all_bibitems = {}
        all_bibkeys = {}
        for s in tex_scans:
            for d in s["labels"]:
                all_labels.setdefault(d["key"], []).append(d)
            all_refs.extend(s["refs"])
            all_cites.extend(s["cites"])
            for d in s["bibitems"]:
                all_bibitems.setdefault(d["key"], []).append(d)
        for s in bib_scans:
            for d in s["keys"]:
                all_bibkeys.setdefault(d["key"], []).append(d)

        static_issues = []
        iid = 0
        for key, defs in all_labels.items():
            if len(defs) > 1:
                iid += 1
                static_issues.append({
                    "id": "tex_dup_label_%d" % iid,
                    "category": "multiply_defined_label",
                    "severity": "error",
                    "file": defs[0]["file"],
                    "line": defs[0]["line"],
                    "key": key,
                    "message": "标签 %s 在源码中重复定义 %d 次" % (key, len(defs)),
                    "evidence": json.dumps(
                        [{"file": d["file"], "line": d["line"]} for d in defs],
                        ensure_ascii=False),
                    "detector": "tex_static",
                })
        for r in all_refs:
            if r["key"] not in all_labels:
                iid += 1
                static_issues.append({
                    "id": "tex_undef_ref_%d" % iid,
                    "category": "undefined_reference",
                    "severity": "error",
                    "file": r["file"],
                    "line": r["line"],
                    "key": r["key"],
                    "message": "\\ref 类命令引用了未定义的标签 %s" % r["key"],
                    "evidence": "\\ref{%s}" % r["key"],
                    "detector": "tex_static",
                    "confidence": "heuristic",
                })
        defined_cite_keys = set(all_bibitems.keys()) | set(all_bibkeys.keys())
        for c in all_cites:
            if c["key"] not in defined_cite_keys:
                iid += 1
                static_issues.append({
                    "id": "tex_undef_cite_%d" % iid,
                    "category": "undefined_citation",
                    "severity": "error",
                    "file": c["file"],
                    "line": c["line"],
                    "key": c["key"],
                    "message": "\\cite 类命令引用了未定义的文献 key %s" % c["key"],
                    "evidence": "\\cite{%s}" % c["key"],
                    "detector": "tex_static",
                    "confidence": "heuristic",
                })

        # ---- 已有 .log 解析 ----
        log_issues = []
        for p in sorted(log_files):
            rel = rel_to_root(p, project_root)
            sources.append({"role": "log", "path": str(p.resolve()),
                            "sha256": sha256_of_bytes(p.read_bytes())})
            parsed = parse_log(read_text(p), rel)
            log_issues.extend(parsed["issues"])

        # 去重：同一 (category, key) 的未定义问题，优先保留日志证据。
        log_sigs = {(i["category"], i.get("key")) for i in log_issues}
        merged_static = [
            i for i in static_issues
            if (i["category"], i.get("key")) not in log_sigs
        ]
        issues = log_issues + merged_static

        if not tex_scans and not log_files:
            uncertainty.append(
                "未在工作目录或输入目录找到任何 .tex/.log 文件；请确认材料已复制到 /app/work。"
            )
        if tex_scans and not bib_scans and any(s["cites"] for s in tex_scans):
            uncertainty.append(
                "存在 \\cite 引用但未找到 .bib 文件；静态“未定义文献 key”可能包含误报，"
                "以编译日志为准。"
            )
        if all_refs and not all_labels:
            uncertainty.append(
                "未在任何 .tex 中找到 \\label；若使用了 xr/外部文档交叉引用，"
                "静态未定义引用可能为误报，以编译日志为准。"
            )
        uncertainty.append(
            "latex_check 只做静态与日志诊断（不解析宏展开、\\input 外部路径、verbatim 环境），"
            "不启动编译器；编译确认由 latex_fix.py 完成。"
        )

        main_scan = choose_main_tex(tex_scans)
        category_count = {}
        for it in issues:
            category_count[it["category"]] = category_count.get(it["category"], 0) + 1
        summary = {
            "tex_files": len(tex_scans),
            "bib_files": len(bib_scans),
            "log_files": len(log_files),
            "issues_total": len(issues),
            "issues_by_category": category_count,
            "main_tex": main_scan["rel"] if main_scan else None,
            "compile_status": "static_only",
        }

        compile_info = {
            "status": "static_only",
            "reason": "latex_check 只做静态与日志诊断，不启动编译器；编译确认由 latex_fix.py 完成",
        }

        if not tex_scans and not log_files:
            status = "no_input"
        elif issues:
            status = "issues_found"
        else:
            status = "ok"

        payload = {
            "status": status,
            "summary": summary,
            "compile": compile_info,
            "issues": issues,
            "issues_file": "issues.json",
            "sources": sources,
            "uncertainty": uncertainty,
            "change_records": change_records,
            "generated_at": generated_at,
        }

        result = build_result(case_meta, payload)
        write_json(output_dir / "issues.json", issues)
        write_json(output_dir / "result.json", result)
        print(json.dumps({"status": status,
                          "issues_total": len(issues),
                          "compile": compile_info.get("status"),
                          "output_dir": str(output_dir.resolve())},
                         ensure_ascii=False))
        return 0

    except Exception as exc:  # noqa: BLE001 —— 保证任何失败都留下可读结果
        error_result = {
            "case_id": case_meta.get("case_id"),
            "status": "error",
            "summary": {"error": str(exc)},
            "compile": {"status": "static_only",
                        "reason": "脚本运行异常，未完成诊断"},
            "issues": [],
            "issues_file": "issues.json",
            "output_contract": case_meta.get("output_contract"),
            "sources": [],
            "uncertainty": ["脚本运行异常，未完成分析：%s" % exc],
            "change_records": [],
            "generated_at": generated_at,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
        }
        contract = case_meta.get("output_contract")
        if isinstance(contract, dict):
            for k in contract.keys():
                error_result.setdefault(k, None)
        elif isinstance(contract, list):
            for k in contract:
                error_result.setdefault(k, None)
        write_json(output_dir / "issues.json", [])
        write_json(output_dir / "result.json", error_result)
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
