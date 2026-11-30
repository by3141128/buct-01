#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LaTeX 编译与错误分类器：多轮编译确认收敛 + 常见编译错误分类。

纯 Python3 标准库实现，无第三方依赖。

设计
----
1. 引擎优先级：latexmk（一次调用内部多遍编译）> pdflatex（多轮编译，
   必要时插入 bibtex/biber）> xelatex/lualatex（后备）。
2. 每次编译后解析 .log，识别常见错误类别并给出
   “文件:行号 → 根因 → 修复建议”；绝不只看第一条错误，也不伪造编译结果。
3. 环境无 TeX 时诚实输出 compile.status = "unavailable"。

输出
----
- compile_report.json : 引擎/版本、轮次、收敛、错误分类、警告、日志摘要
- result.json         : case_id / status / sources / uncertainty / change_records，
                        并回填 case.json 中 output_contract 声明的字段
                        （无法诚实填写的置 null）

本脚本只编译与诊断，不修改任何源码，因此 change_records 为空数组。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOL_NAME = "latex_build.py"
TOOL_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 正则定义
# ---------------------------------------------------------------------------

LOG_FILELINE_RE = re.compile(
    r"^(.+?\.(?:tex|sty|cls|bib|bbl|aux)):(\d+):\s*(.*)$"
)
LOG_BANG_RE = re.compile(r"^!\s*(.*)$")
LOG_LNUM_RE = re.compile(r"^l\.(\d+)\s?(.*)$")
LOG_PDF_RE = re.compile(r"Output written on\s+\"?([^\s\"]*\.pdf)")
LOG_UNDEF_REF_RE = re.compile(r"Reference `([^']+)'[^\n]*undefined")
LOG_UNDEF_CITE_RE = re.compile(r"Citation `([^']+)'[^\n]*undefined")
LOG_RERUN_RE = re.compile(
    r"Rerun to get (?:cross-references right|citations correct)"
)

DOCUMENTCLASS_RE = re.compile(r"\\documentclass")
BEGIN_DOC_RE = re.compile(r"\\begin\s*\{document\}")
BIBLATEX_RE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\s*\{[^{}]*biblatex")
BIBLIOGRAPHY_RE = re.compile(r"\\bibliography\s*\{([^{}]+)\}")

SKIP_DIRS = {".git", ".svn", "__pycache__", "node_modules"}
SKIP_SUFFIX = {
    ".aux", ".log", ".out", ".toc", ".lof", ".lot", ".bbl", ".blg", ".fls",
    ".fdb_latexmk", ".synctex.gz", ".nav", ".snm", ".vrb", ".idx", ".ilg",
    ".ind", ".xdv", ".dvi",
}
MAX_COPY_BYTES = 25 * 1024 * 1024

# 常见错误分类规则（按优先级排列，命中即返回；font/file 需在 package 之前）。
# 每条：(category, [patterns...], root_cause, suggestion)
CATEGORY_RULES = [
    (
        "undefined_control_sequence",
        [r"Undefined control sequence"],
        "命令未定义：拼写错误、所需宏包未加载或宏定义缺失",
        "检查 l.N 上下文中的命令拼写；确认已 \\usepackage 定义该命令的宏包；"
        "若是自定义宏，确保定义出现在调用之前。",
    ),
    (
        "missing_math_dollar",
        [r"Missing \$ inserted", r"Display math should end with \$\$"],
        "数学命令出现在数学模式之外，或 $/$$ 不配对",
        "在数学内容两侧补 $...$，或改用 equation/align 环境；检查 \\frac、\\sum、"
        "上下标等是否位于数学模式内。",
    ),
    (
        "alignment_tab",
        [
            r"Misplaced alignment tab character &",
            r"Extra alignment tab has been changed to \\cr",
            r"Misplaced \\noalign",
            r"Misplaced \\omit",
            r"Extra \\cr",
        ],
        "对齐/表格环境中 & 或 \\\\ 的位置/数量错误",
        "核对每行 & 数量是否与列数一致；正文中的字面 & 应写为 \\&；检查行分隔 \\\\ "
        "是否缺失或多余。",
    ),
    (
        "runaway_argument",
        [
            r"Runaway argument\?",
            r"Paragraph ended before .* was complete",
        ],
        "参数扫描未在预期位置结束（通常缺右花括号 } 或环境未闭合）",
        "检查前一命令参数是否漏写 }；\\verb、\\url 等命令的参数分隔符需成对出现。",
    ),
    (
        "missing_end",
        [
            r"Missing \\endcsname inserted",
            r"Extra \\endcsname",
            r"\\begin\{.*\}\s+on input line",
            r"\\end\{.*\}\s+on input line",
            r"ended by \\",
            r"File ended while scanning use of",
        ],
        "\\begin/\\end 环境不配对，或命令参数缺右花括号 }",
        "核对每个环境的 \\begin 与 \\end 数量与顺序；检查控制序列参数是否漏写 }。",
    ),
    (
        "environment_undefined",
        [r"Environment .* undefined", r"Undefined environment"],
        "环境未定义",
        "确认已加载定义该环境的宏包/文档类；检查环境名拼写。",
    ),
    (
        "brace_mismatch",
        [
            r"Extra \}, or forgotten",
            r"Missing \} inserted",
            r"Too many \}'s",
            r"Missing \{ inserted",
        ],
        "花括号 {} 不配对",
        "逐对检查 {} 是否平衡；定位多出或缺失的花括号。",
    ),
    (
        "macro_parameter",
        [
            r"macro parameter character #",
            r"You can't use `macro parameter",
        ],
        "# 用在正文或宏参数之外",
        "正文中的 # 应写为 \\#；# 作为宏参数只允许出现在宏定义内。",
    ),
    (
        "double_super_sub",
        [r"Double superscript", r"Double subscript"],
        "上下标重复或缺少花括号",
        "x^a^b 应写为 x^{ab}，或按意图用 x^{a}{}^{b} 之类显式分组。",
    ),
    (
        "illegal_unit",
        [
            r"Illegal unit of measure",
            r"Missing number, treated as zero",
        ],
        "长度/数字参数格式错误",
        "检查长度命令参数是否含合法数字与单位（pt/em/cm/\\linewidth 等）。",
    ),
    (
        "no_line_to_end",
        [r"There's no line here to end"],
        "\\\\ 用在不能断行的位置",
        "删除多余的 \\\\，或改为 \\newline/空行。",
    ),
    (
        "invalid_character",
        [r"Text line contains an invalid character"],
        "文本含 TeX 无法识别的字符（编码或非法 Unicode 字符）",
        "确认源文件为 UTF-8；把无法识别的特殊字符替换为对应 LaTeX 命令或 \\inputenc 声明。",
    ),
    (
        "capacity_exceeded",
        [r"TeX capacity exceeded"],
        "TeX 容量超限（递归展开、参数过多或超长宏）",
        "检查宏定义是否递归无限展开；必要时拆分超长表格或增大对应内存配置。",
    ),
    (
        "font_not_found",
        [r"Font .* not found"],
        "字体缺失",
        "安装对应字体，或改用当前发行版已安装的字体/宏包设置。",
    ),
    (
        "file_not_found",
        [r"File `[^']+' not found", r"File '[^']+' not found"],
        "文件、文档类、宏包、图片缺失",
        "确认路径正确、文件存在；确认宏包/字体已安装；把 .cls/.sty/.bib 放进工程目录"
        "或 TEXINPUTS。",
    ),
    (
        "package_class_error",
        [r"Package .* Error:", r"Class .* Error:"],
        "宏包/文档类报错（选项、参数或调用顺序不合法）",
        "阅读该宏包/类错误详情，按对应文档修正选项、参数或加载顺序。",
    ),
]

FALLBACK_RULE = (
    "unknown_error",
    "无法自动分类的编译错误",
    "结合日志紧邻行与 l.N 上下文人工判断；可先修复已分类错误后再重编译，"
    "避免错误级联干扰判断。",
)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def read_text(path):
    """utf-8-sig / utf-8 / latin-1 依次尝试，失败则 errors=replace。"""
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return str(path)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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


def run_command(cmd, cwd, timeout=300):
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


def copy_project(root, dst):
    """把工程复制到可写目录，跳过中间产物与超大文件，保留目录结构。"""
    root = Path(root).resolve()
    dst = Path(dst)
    copied = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not (Path(dirpath) / d).is_symlink()
        ]
        for name in filenames:
            src = Path(dirpath) / name
            if src.is_symlink() or src.suffix.lower() in SKIP_SUFFIX:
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


def common_parent(paths):
    """计算一组文件的最深公共父目录。"""
    dirs = [str(Path(p).resolve().parent) for p in paths if p is not None]
    if not dirs:
        return None
    try:
        return Path(os.path.commonpath(dirs))
    except ValueError:
        return Path(dirs[0])


# ---------------------------------------------------------------------------
# 工程发现
# ---------------------------------------------------------------------------

def collect_project_files(dirs):
    files, seen = [], set()
    for d in dirs:
        if not d:
            continue
        d = Path(d)
        if not d.exists():
            continue
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            key = str(p.resolve())
            if key in seen:
                continue
            seen.add(key)
            files.append(p)
    return files


def choose_main_tex(tex_files, root):
    best, best_score = None, -1
    for p in tex_files:
        try:
            text = read_text(p)
        except OSError:
            continue
        score = 0
        if DOCUMENTCLASS_RE.search(text):
            score += 10
        if BEGIN_DOC_RE.search(text):
            score += 5
        name = p.name.lower()
        if name in (
            "main.tex", "master.tex", "root.tex", "document.tex",
            "paper.tex", "article.tex", "manuscript.tex", "thesis.tex",
        ):
            score += 4
        if name == "main.tex":
            score += 2
        score += min(p.stat().st_size // 1000, 5)
        if score > best_score:
            best_score, best = score, p
    if best is None:
        return None, None
    try:
        rel = str(Path(best).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        rel = best.name
    return best, rel.replace(os.sep, "/")


def detect_bib_tool(tex_files):
    uses_biblatex = False
    uses_bibliography = False
    for p in tex_files:
        try:
            text = read_text(p)
        except OSError:
            continue
        if not uses_biblatex and BIBLATEX_RE.search(text):
            uses_biblatex = True
        if not uses_bibliography and BIBLIOGRAPHY_RE.search(text):
            uses_bibliography = True
    if uses_biblatex:
        return "biber"
    if uses_bibliography:
        return "bibtex"
    return None


def find_engine(preferred=None):
    if preferred:
        return preferred
    for cand in ("latexmk", "pdflatex", "xelatex", "lualatex"):
        if shutil.which(cand):
            return cand
    return None


# ---------------------------------------------------------------------------
# 日志解析与错误分类
# ---------------------------------------------------------------------------

def classify_message(msg):
    for category, patterns, root_cause, suggestion in CATEGORY_RULES:
        for pat in patterns:
            if re.search(pat, msg):
                return {
                    "category": category,
                    "root_cause": root_cause,
                    "suggestion": suggestion,
                    "confidence": "high",
                }
    category, root_cause, suggestion = FALLBACK_RULE
    return {
        "category": category,
        "root_cause": root_cause,
        "suggestion": suggestion,
        "confidence": "low",
    }


def parse_log_errors(text):
    """从 .log 提取原始错误（file:line 优先，其次 ! + l.N 上下文）。"""
    lines = text.splitlines()
    raw = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        fm = LOG_FILELINE_RE.match(line.strip())
        if fm:
            ctx = None
            for j in range(i + 1, min(i + 4, len(lines))):
                lm = LOG_LNUM_RE.match(lines[j].strip())
                if lm:
                    ctx = lm.group(2).strip()
                    break
            raw.append({
                "file": fm.group(1),
                "line": int(fm.group(2)),
                "message": fm.group(3).strip(),
                "context": ctx,
                "raw": line.strip(),
            })
            i += 1
            continue
        bm = LOG_BANG_RE.match(line.strip())
        if bm:
            msg = bm.group(1).strip()
            ln, ctx = None, None
            for j in range(i + 1, min(i + 4, len(lines))):
                lm = LOG_LNUM_RE.match(lines[j].strip())
                if lm:
                    ln = int(lm.group(1))
                    ctx = lm.group(2).strip()
                    break
            raw.append({
                "file": None,
                "line": ln,
                "message": msg,
                "context": ctx,
                "raw": line.strip(),
            })
            i += 1
            continue
        if line.strip().startswith("Runaway argument?"):
            raw.append({
                "file": None, "line": None, "message": "Runaway argument?",
                "context": None, "raw": line.strip(),
            })
        i += 1

    current_file = None
    for r in raw:
        if r["file"]:
            current_file = r["file"]
        else:
            r["file"] = current_file
    return raw


def build_error_entries(text):
    raw = parse_log_errors(text)
    entries = []
    seen = set()
    noise = {"Emergency stop.", "Emergency stop", "==> Fatal error occurred,",
             "Fatal error occurred, no output PDF file produced!"}
    for idx, r in enumerate(raw):
        msg = r["message"] or ""
        if msg in noise or msg.startswith("That makes "):
            continue
        loc = r["file"] or "unknown"
        if r["line"] is not None:
            loc = "%s:%d" % (loc, r["line"])
        sig = (loc, msg)
        if sig in seen:
            continue
        seen.add(sig)
        cls = classify_message(msg)
        entries.append({
            "id": "err_%d" % (idx + 1),
            "category": cls["category"],
            "severity": "error",
            "file": r["file"] or "unknown",
            "line": r["line"],
            "location": loc,
            "message": msg,
            "context": r["context"],
            "root_cause": cls["root_cause"],
            "suggestion": cls["suggestion"],
            "confidence": cls["confidence"],
            "evidence": r["raw"],
        })
    return entries


def collect_warnings(text):
    warnings = []
    for line in text.splitlines():
        s = line.strip()
        if (s.startswith("LaTeX Warning") or s.startswith("LaTeX Font Warning")
                or s.startswith("Package ") and "Warning" in s
                or s.startswith("Class ") and "Warning" in s):
            if s not in warnings:
                warnings.append(s)
    return warnings[:20]


def summarize_log(text):
    errors = build_error_entries(text)
    undef_refs, undef_cites, rerun = [], [], False
    pdf = None
    for line in text.splitlines():
        m = LOG_UNDEF_REF_RE.search(line)
        if m and m.group(1) not in undef_refs:
            undef_refs.append(m.group(1))
        m = LOG_UNDEF_CITE_RE.search(line)
        if m and m.group(1) not in undef_cites:
            undef_cites.append(m.group(1))
        if LOG_RERUN_RE.search(line):
            rerun = True
        m = LOG_PDF_RE.search(line)
        if m:
            pdf = m.group(1)
    return {
        "errors": errors,
        "error_count": len(errors),
        "undef_refs": undef_refs,
        "undef_cites": undef_cites,
        "rerun_required": rerun,
        "pdf": pdf,
        "warnings": collect_warnings(text),
    }


def converged_p(rc, info):
    return (rc == 0 and info["error_count"] == 0 and not info["rerun_required"]
            and not info["undef_refs"] and not info["undef_cites"])


# ---------------------------------------------------------------------------
# 编译流程
# ---------------------------------------------------------------------------

def build_project(base_dir, main_rel, engine, bib_tool, max_rounds):
    cwd = Path(base_dir) / Path(main_rel).parent
    name = Path(main_rel).name
    stem = Path(main_rel).stem
    log_path = cwd / (stem + ".log")
    pdf_path = cwd / (stem + ".pdf")
    records = []
    converged = False
    last_rc = None
    bib_note = None
    is_latexmk = "latexmk" in Path(engine).name.lower()
    engine_chain = []

    for rnd in range(1, max_rounds + 1):
        if is_latexmk:
            cmd = [engine, "-pdf", "-interaction=nonstopmode",
                   "-file-line-error", "-halt-on-error", name]
            step = "latexmk"
        else:
            cmd = [engine, "-interaction=nonstopmode", "-file-line-error",
                   "-halt-on-error", name]
            step = "latex"
        if engine_chain.count(engine) == 0:
            engine_chain.append(engine)
        res = run_command(cmd, cwd, timeout=300)
        last_rc = res["returncode"]
        log_text = read_text(log_path) if log_path.exists() else ""
        info = summarize_log(log_text)
        converged = converged_p(last_rc, info)
        records.append({
            "round": rnd,
            "step": step,
            "command": " ".join(cmd),
            "returncode": last_rc,
            "exit_ok": last_rc == 0,
            "converged": converged,
            "error_count": info["error_count"],
            "undef_refs": info["undef_refs"],
            "undef_cites": info["undef_cites"],
            "stderr_tail": (res["stderr"] or "")[-400:],
        })
        if last_rc != 0:
            break
        if rnd == 1 and bib_tool and not is_latexmk:
            aux_path = cwd / (stem + ".aux")
            aux_text = read_text(aux_path) if aux_path.exists() else ""
            need_cite = ("\\citation" in aux_text
                         or ("\\abx@aux@cite" in aux_text))
            if not need_cite:
                records.append({
                    "round": rnd, "step": bib_tool, "command": "(skipped)",
                    "returncode": 0, "exit_ok": True,
                    "stderr_tail": "aux 中没有 \\citation，无需运行 %s" % bib_tool,
                })
            else:
                tool = shutil.which(bib_tool)
                if tool:
                    if bib_tool not in engine_chain:
                        engine_chain.append(bib_tool)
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
                        bib_note = ("%s 运行失败（rc=%d），参考文献可能未生成"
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
    final_log_text = read_text(log_path) if log_path.exists() else ""
    final_info = summarize_log(final_log_text)
    if last_rc is None:
        status = "unavailable"
    elif last_rc != 0 or final_info["error_count"]:
        status = "failed"
    elif converged and pdf_exists:
        status = "ok"
    elif pdf_exists:
        status = "partial"
    else:
        status = "failed"

    return {
        "status": status,
        "engine": engine,
        "engine_version": engine_version(engine),
        "engine_chain": engine_chain,
        "main_tex": main_rel,
        "workdir": str(Path(base_dir).resolve()),
        "build_dir": str(Path(base_dir).resolve()),
        "pdf": str(pdf_path.resolve()) if pdf_exists else None,
        "log": str(log_path.resolve()) if log_path.exists() else None,
        "rounds_attempted": len([r for r in records if r["step"] in
                                 ("latex", "latexmk")]),
        "converged": converged,
        "bib_tool": bib_tool,
        "bib_note": bib_note,
        "error_count": final_info["error_count"],
        "errors": final_info["errors"],
        "warnings": final_info["warnings"],
        "undef_refs": final_info["undef_refs"],
        "undef_cites": final_info["undef_cites"],
        "rerun_required": final_info["rerun_required"],
        "log_tail": final_log_text[-2000:] if final_log_text else "",
        "records": records,
    }


# ---------------------------------------------------------------------------
# result 契约
# ---------------------------------------------------------------------------

def guess_contract_value(key, deliverables):
    low = key.lower()
    if low in ("deliverables", "deliverable", "files", "outputs", "artifacts",
               "pdf", "pdf_path", "compiled_pdf"):
        for d in deliverables:
            if d.get("role") == "pdf_preview":
                return d["path"]
        return None
    if low in ("notes", "note", "comments", "summary_text"):
        return "见 compile_report.json 与 result.json 的 summary/uncertainty 字段"
    return None


def fill_contract(result, contract, deliverables):
    if isinstance(contract, dict):
        for k in contract.keys():
            if k not in result:
                result[k] = guess_contract_value(k, deliverables)
    elif isinstance(contract, list):
        for k in contract:
            if isinstance(k, str) and k not in result:
                result[k] = guess_contract_value(k, deliverables)
    return result


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="LaTeX 多轮编译确认收敛 + 常见错误分类（不修改源码）")
    parser.add_argument("--input-dir", default=os.environ.get("LATEX_BUILD_INPUT", "/input"))
    parser.add_argument("--work-dir", default=os.environ.get("LATEX_BUILD_WORK", "/app/work"))
    parser.add_argument("--output-dir", default=os.environ.get("LATEX_BUILD_OUTPUT", "/app/output"))
    parser.add_argument("--project-dir", default=None,
                        help="要编译的工程根目录；缺省扫描 work-dir 与 input-dir")
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--engine", default=None,
                        help="指定引擎；缺省 latexmk > pdflatex > xelatex > lualatex")
    parser.add_argument("--build-dir-name", default="build_work",
                        help="可写编译副本目录名（默认 build_work）")
    args = parser.parse_args(argv)

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.datetime.now(datetime.timezone.utc).isoformat()

    case_meta = {"case_id": None, "output_contract": None}
    sources, uncertainty, change_records, deliverables = [], [], [], []

    try:
        case_path = input_dir / "case.json"
        case_json = None
        if case_path.exists():
            try:
                case_json = json.loads(read_text(case_path))
            except json.JSONDecodeError as exc:
                uncertainty.append("case.json 解析失败：%s" % exc)
                case_json = {}
            case_meta["case_id"] = (deep_find(case_json, "case_id")
                                    or deep_find(case_json, "id"))
            case_meta["output_contract"] = deep_find(case_json, "output_contract")
            sources.append({"role": "case", "path": str(case_path.resolve()),
                            "sha256": sha256_file(case_path)})
        task_path = input_dir / "task.md"
        if task_path.exists():
            sources.append({"role": "task", "path": str(task_path.resolve()),
                            "sha256": sha256_file(task_path)})

        scan_dirs = [work_dir, input_dir]
        if args.project_dir:
            scan_dirs = [Path(args.project_dir)]
        project_files = collect_project_files(scan_dirs)
        tex_files = [p for p in project_files if p.suffix.lower() == ".tex"]
        bib_files = [p for p in project_files if p.suffix.lower() == ".bib"]

        if not tex_files:
            contract = case_meta.get("output_contract")
            result = {
                "case_id": case_meta.get("case_id"),
                "status": "no_input",
                "summary": {"message": "未找到 .tex 文件，未执行编译"},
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
                "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                         "python": sys.version.split()[0]},
            }
            fill_contract(result, contract, deliverables)
            write_json(output_dir / "compile_report.json", {
                "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
                "generated_at": generated_at,
                "case_id": case_meta.get("case_id"),
                "status": "no_input",
                "reason": "未找到 .tex 文件",
            })
            write_json(output_dir / "result.json", result)
            print(json.dumps({"status": "no_input"}, ensure_ascii=False))
            return 0

        # ---- 找到主文件与工程根 ----
        project_root = common_parent(tex_files) or (
            Path(args.project_dir) if args.project_dir else work_dir)
        main_tex, main_rel = choose_main_tex(tex_files, project_root)
        if main_tex is None:
            main_rel = None

        # ---- sources（原始工程证据）----
        for p in tex_files:
            sources.append({"role": "tex", "path": str(p.resolve()),
                            "sha256": sha256_file(p)})
        for p in bib_files:
            sources.append({"role": "bib", "path": str(p.resolve()),
                            "sha256": sha256_file(p)})
        for p in project_files:
            if p.suffix.lower() in (".cls", ".sty", ".bst"):
                sources.append({"role": p.suffix.lower().lstrip("."),
                                "path": str(p.resolve()), "sha256": sha256_file(p)})

        bib_tool = detect_bib_tool(tex_files)

        # ---- 引擎检测（诚实降级）----
        engine = find_engine(args.engine)
        if not engine:
            build = {
                "status": "unavailable",
                "reason": "未找到 latexmk/pdflatex/xelatex/lualatex，未执行编译，"
                          "也未臆造编译结果",
                "engine": None, "engine_version": None, "engine_chain": [],
                "main_tex": main_rel, "workdir": str(Path(project_root).resolve()),
                "pdf": None, "log": None, "rounds_attempted": 0,
                "converged": None, "bib_tool": bib_tool, "error_count": 0,
                "errors": [], "warnings": [], "undef_refs": [], "undef_cites": [],
                "rerun_required": None, "log_tail": "", "records": [],
            }
            status = "unavailable"
        elif not main_tex:
            build = {
                "status": "failed",
                "reason": "未找到含 \\documentclass 的主文件",
                "engine": engine, "engine_version": engine_version(engine),
                "engine_chain": [], "main_tex": None,
                "workdir": str(Path(project_root).resolve()), "pdf": None,
                "log": None, "rounds_attempted": 0, "converged": False,
                "bib_tool": bib_tool, "error_count": 0, "errors": [],
                "warnings": [], "undef_refs": [], "undef_cites": [],
                "rerun_required": None, "log_tail": "", "records": [],
            }
            status = "compile_failed"
        else:
            # ---- 复制到可写目录编译，避免污染/只读问题 ----
            build_dir = output_dir / args.build_dir_name
            if build_dir.exists():
                shutil.rmtree(build_dir, ignore_errors=True)
            copied = copy_project(project_root, build_dir)
            build = build_project(build_dir, main_rel, engine, bib_tool,
                                  args.max_rounds)
            build["copied_files"] = len(copied)
            if build.get("pdf"):
                deliverables.append({"path": build["pdf"], "role": "pdf_preview"})
            if build.get("log"):
                deliverables.append({"path": build["log"], "role": "build_log"})
            if build.get("bib_note"):
                uncertainty.append(build["bib_note"])
            if build.get("status") == "failed":
                status = "compile_failed"
            elif build.get("status") == "partial":
                status = "compile_failed"
            elif build.get("status") == "ok":
                status = "ok"
            else:
                status = "compile_failed"

        if build.get("status") == "unavailable":
            uncertainty.append("编译器不可用：%s" % build.get("reason"))
        if build.get("status") == "partial":
            uncertainty.append("已生成 PDF 但交叉引用/引用未收敛，见 build.records")
        if build.get("status") == "failed" and build.get("errors"):
            first = build["errors"][0]
            uncertainty.append(
                "首条编译错误 %s：%s（根因：%s）"
                % (first.get("location"), first.get("message"),
                   first.get("root_cause")))
        if build.get("undef_refs"):
            uncertainty.append("最终日志仍有未定义引用：%s"
                               % ", ".join(build["undef_refs"][:10]))
        if build.get("undef_cites"):
            uncertainty.append("最终日志仍有未定义文献引用：%s"
                               % ", ".join(build["undef_cites"][:10]))
        uncertainty.append(
            "latex_build 只编译与诊断，不修改源码；change_records 为空。"
            "修复动作由 latex_fix.py 负责，诊断由 latex_check.py 负责。")

        summary = {
            "tex_files": len(tex_files),
            "bib_files": len(bib_files),
            "main_tex": main_rel,
            "engine": engine,
            "build_status": build.get("status"),
            "converged": build.get("converged"),
            "rounds_attempted": build.get("rounds_attempted"),
            "error_count": build.get("error_count"),
            "errors_by_category": _category_counts(build.get("errors", [])),
        }

        error_lines = [
            "%s → %s → %s" % (e.get("location", "unknown"),
                               e.get("root_cause", "未分类"),
                               e.get("suggestion", "人工检查"))
            for e in build.get("errors", [])
        ]

        compile_report = {
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
            "generated_at": generated_at,
            "case_id": case_meta.get("case_id"),
            "output_contract": case_meta.get("output_contract"),
            "main_tex": main_rel,
            "project_root": str(Path(project_root).resolve()),
            "build": build,
            "errors": build.get("errors", []),
            "error_count": build.get("error_count", 0),
            "error_lines": error_lines,
            "warnings": build.get("warnings", []),
            "undef_refs": build.get("undef_refs", []),
            "undef_cites": build.get("undef_cites", []),
            "rerun_required": build.get("rerun_required"),
        }
        write_json(output_dir / "compile_report.json", compile_report)
        deliverables.append({
            "path": str((output_dir / "compile_report.json").resolve()),
            "role": "compile_report",
        })

        contract = case_meta.get("output_contract")
        result = {
            "case_id": case_meta.get("case_id"),
            "status": status,
            "summary": summary,
            "compile": build,
            "build": build,
            "compile_report": "compile_report.json",
            "deliverables": deliverables,
            "issues": build.get("errors", []),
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
                          "build": build.get("status"),
                          "error_count": build.get("error_count"),
                          "converged": build.get("converged"),
                          "output_dir": str(output_dir.resolve())},
                         ensure_ascii=False))
        return 0

    except Exception as exc:  # noqa: BLE001 —— 任何失败都留下可读结果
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
            "uncertainty": ["脚本异常，未完成编译：%s" % exc],
            "change_records": change_records,
            "generated_at": generated_at,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION,
                     "python": sys.version.split()[0]},
        }
        fill_contract(error_result, contract, deliverables)
        write_json(output_dir / "compile_report.json", {
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            "generated_at": generated_at,
            "case_id": case_meta.get("case_id"),
            "status": "error",
            "reason": str(exc),
        })
        write_json(output_dir / "result.json", error_result)
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1


def _category_counts(errors):
    counts = {}
    for e in errors:
        cat = e.get("category", "unknown")
        counts[cat] = counts.get(cat, 0) + 1
    return counts


if __name__ == "__main__":
    sys.exit(main())
