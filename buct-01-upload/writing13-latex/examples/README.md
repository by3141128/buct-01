# 最小调用示例

> ⚠️ 本目录所有内容均为**示例，非正式案例结果**。
> `sample/`、`sample_fix/` 是故意植入问题的演示工程；本文中的 `issues.json` / `fix_report.json` /
> `result.json` 片段只用于说明接口与字段，**不冒充任何正式案例输出，也不是平台白板**。

## 目录

| 路径 | 用途 |
|-|-|
| `sample/` | 只做检查：1 个重复标签、3 个未定义 `\ref`、1 个未定义 `\cite` |
| `sample_fix/` | 检查 + 保守修复：重复标签、align 缺 `\\`；未定义 `\ref`/`\cite` 只记录不修改 |

两个工程都只有一个主文件 `main.tex` + `refs.bib`，可离线运行，不需要 TeX 发行版。
`latex_check.py` 只做静态诊断（不启动编译器）；`latex_fix.py` 加 `--no-compile` 时只做静态修复
（本机有 `pdflatex`/`latexmk` 时会自动多轮编译）。

---

## 1. 只检查：`sample/`

```bash
python ../scripts/latex_check.py \
  --input-dir ./sample --work-dir ./sample --project-dir ./sample \
  --output-dir ./tmp_out_check
```

预期（示例）`issues.json` 节选：

```json
[
  {
    "id": "tex_dup_label_1",
    "category": "multiply_defined_label",
    "severity": "error",
    "file": "main.tex",
    "line": 8,
    "key": "sec:intro",
    "message": "标签 sec:intro 在源码中重复定义 2 次",
    "detector": "tex_static"
  },
  {
    "id": "tex_undef_ref_2",
    "category": "undefined_reference",
    "severity": "error",
    "file": "main.tex",
    "line": 9,
    "key": "eq:missing",
    "message": "\\ref 类命令引用了未定义的标签 eq:missing",
    "detector": "tex_static",
    "confidence": "heuristic"
  },
  {
    "id": "tex_undef_cite_5",
    "category": "undefined_citation",
    "severity": "error",
    "file": "main.tex",
    "line": 13,
    "key": "not_in_bib",
    "message": "\\cite 类命令引用了未定义的文献 key not_in_bib",
    "detector": "tex_static",
    "confidence": "heuristic"
  }
]
```

`result.json` 关键字段（示例）：

```json
{
  "case_id": "example-0000-not-a-real-case",
  "status": "issues_found",
  "summary": {
    "tex_files": 1,
    "bib_files": 1,
    "log_files": 0,
    "issues_total": 5,
    "issues_by_category": {
      "multiply_defined_label": 1,
      "undefined_reference": 3,
      "undefined_citation": 1
    },
    "main_tex": "main.tex",
    "compile_status": "static_only"
  },
  "compile": {
    "status": "static_only",
    "reason": "latex_check 只做静态与日志诊断，不启动编译器；编译确认由 latex_fix.py 完成"
  },
  "issues_file": "issues.json",
  "deliverable": null, "evidence": null, "notes": null
}
```

这属于**诚实降级**：`latex_check.py` 不编译、不产出 PDF、不伪造日志；编译确认交给 `latex_fix.py`。

---

## 2. 检查 + 保守修复：`sample_fix/`

```bash
python ../scripts/latex_fix.py \
  --project-dir ./sample_fix \
  --input-dir ./sample_fix --work-dir ./sample_fix \
  --output-dir ./tmp_out_fix --no-compile
```

`sample_fix/main.tex` 里植入的问题与脚本动作（示例）：

| 位置 | 问题 | 规则 | 结果 |
|-|-|-|-|
| 第 14–15 行 `align` | 两行公式都没有 `\\` | `align_rowbreak` | 第 14 行行尾补 ` \\` |
| 第 22 行 `\label{sec:results}` | 与第 18 行重复 | `duplicate_label` | 改为 `\label{sec:results-2}` |
| 第 23 行 `\ref{sec:results}` | 指向重复标签，且位于被重命名的定义之后 | `ref_sync` | 改为 `\ref{sec:results-2}`（同文件最近的前置定义） |
| 第 10 行 `\ref{sec:experiment}` | 未定义、且不唯一可判定 | —（保留） | 写入 `issues`，`action="kept"` |
| 第 20 行 `\ref{fig:nonexistent}` | 无任何可匹配标签 | —（保留） | 写入 `issues`，`action="kept"` |
| 第 20 行 `\cite{missing2024}` | `.bib` 无此条目 | —（保留） | 写入 `issues`，不编造条目 |

> 第 10 行的 `\ref{sec:experiment}` 在旧版会做“模糊匹配”改成 `sec:experiments`；
> 新策略是**宁可记录不修改**，避免误修，因此保留原样并写入 `issues`。

预期（示例）`fix_report.json` 节选：

```json
{
  "summary": {
    "files_changed": 1,
    "changes_total": 3,
    "changes_by_rule": {
      "duplicate_label": 1,
      "ref_sync": 1,
      "align_rowbreak": 1
    },
    "unresolved_references": 2,
    "unresolved_citations": 1,
    "main_tex": "main.tex",
    "build_status": "skipped"
  },
  "files": [
    {
      "path": "main.tex",
      "changed": true,
      "changes": [
        {
          "rule": "align_rowbreak",
          "line": 14,
          "before": "",
          "after": " \\\\",
          "reason": "align 环境中相邻两行各恰好一个 &，且当前行不以 \\\\ 结尾，判定为缺少行分隔",
          "confidence": "high",
          "review_required": false
        }
      ]
    }
  ],
  "unresolved_references": [
    {"file": "main.tex", "line": 10, "key": "sec:experiment",
     "kind": "undefined_reference", "action": "kept"},
    {"file": "main.tex", "line": 20, "key": "fig:nonexistent",
     "kind": "undefined_reference", "action": "kept"}
  ]
}
```

`result.json` 关键字段（示例）：

```json
{
  "case_id": null,
  "status": "fixed_with_unresolved",
  "output_contract": null,
  "corrected_dir": "tmp_out_fix/corrected",
  "deliverables": [
    {"path": "tmp_out_fix/corrected/main.tex", "role": "corrected_tex"},
    {"path": "tmp_out_fix/fix_report.json", "role": "fix_report"},
    {"path": "tmp_out_fix/changes.diff", "role": "diff"}
  ],
  "build": {"status": "skipped", "reason": "--no-compile 指定跳过", "main_tex": "main.tex"},
  "issues": [
    {"file": "main.tex", "line": 10, "key": "sec:experiment", "kind": "undefined_reference", "action": "kept"},
    {"file": "main.tex", "line": 20, "key": "fig:nonexistent", "kind": "undefined_reference", "action": "kept"},
    {"file": "main.tex", "line": 20, "key": "missing2024", "kind": "undefined_citation", "action": "kept"}
  ],
  "change_records": [
    {"path": "main.tex", "action": "auto_fix", "rule": "duplicate_label", "line": 22,
     "before": "sec:results", "after": "sec:results-2", "confidence": "high"}
  ]
}
```

> 示例中的路径已简写；脚本实际写出的是绝对路径。

`changes.diff`（示例，可直接 `git apply` 复核；路径按工程根相对）：

```diff
--- a/main.tex
+++ b/main.tex
@@ -12,5 +12,5 @@
 \section{Experiments}\label{sec:experiments}
 \begin{align}
-  & \mathcal{L} = \sum_i \ell_i,
+  & \mathcal{L} = \sum_i \ell_i, \\
   & \mathcal{R} = \frac{1}{N} \sum_i r_i
@@ -21,4 +21,4 @@
-\subsection{Discussion}\label{sec:results}
-This subsection revisits Section~\ref{sec:results} in the light of the ablation.
+\subsection{Discussion}\label{sec:results-2}
+This subsection revisits Section~\ref{sec:results-2} in the light of the ablation.
```

有 TeX 发行版时去掉 `--no-compile`，`build` 会变成：

```json
{
  "status": "partial",
  "engine": "pdflatex",
  "engine_version": "pdfTeX 3.141592653-2.6-1.40.25 (TeX Live 2023)",
  "converged": false,
  "rounds_attempted": 3,
  "pdf": ".../corrected/main.pdf",
  "records": [{"round": 1, "step": "latex", "returncode": 0, "converged": false}]
}
```

示例工程里 `\ref{sec:experiment}`、`\ref{fig:nonexistent}`、`\cite{missing2024}` 故意不可解析，
因此**不会收敛**（`status="partial"`），`result.json.uncertainty` 会说明原因——
这正是“诚实标注未解决项、宁可记录不修改”的演示，而不是缺陷。

---

## 3. 平台内正式调用

```bash
python /skills/weekly-skill/scripts/latex_check.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output

python /skills/weekly-skill/scripts/latex_fix.py \
  --input-dir /input --work-dir /app/work --output-dir /app/output
```

之后按 `SKILL.md` 第 4 步对 `/app/output/corrected` 重跑一次 `latex_check.py` 复核收敛，再用 `latex_build.py` 做多轮编译确认。

> 平台内 `case.json` 若带 `output_contract`，`result.json` 会原样保留该对象，并回填其声明的字段
> （缺失且无法诚实推导的置 `null`）。有编译器时 `result.json.build` / `fix_report.json.build`
> 额外带 `log_summary`（最终日志的错误/未定义引用/文献摘要与 `log_tail`），用于复核构建过程。

---

## 4. 编译确认 + 错误分类：`latex_build.py`

`latex_build.py` **只编译与分类，不修改源码**：`latexmk` 优先，否则 `pdflatex` 多轮编译，
并解析最终 `.log` 给出“文件:行号 → 根因 → 修复建议”。

```bash
python ../scripts/latex_build.py \
  --project-dir ./sample_fix \
  --input-dir ./sample_fix --work-dir ./sample_fix \
  --output-dir ./tmp_out_build
```

本机无 TeX 时，`compile_report.json` 会诚实输出（**示例**）：

```json
{
  "case_id": null,
  "status": "unavailable",
  "build": {
    "status": "unavailable",
    "reason": "未找到 latexmk/pdflatex/xelatex/lualatex，未执行编译，也未臆造编译结果",
    "engine": null,
    "rounds_attempted": 0,
    "converged": null
  }
}
```

有 TeX 且工程仍含不可解析引用时，示意输出（**示例，非正式案例结果**）：

```json
{
  "status": "compile_failed",
  "build": {
    "status": "partial",
    "engine": "latexmk",
    "converged": false,
    "undef_refs": ["sec:experiment", "fig:nonexistent"],
    "undef_cites": ["missing2024"]
  },
  "error_lines": []
}
```

若出现真正的编译错误，`errors[]` 每条形如（**示例**）：

```json
{
  "id": "err_1",
  "category": "undefined_control_sequence",
  "location": "main.tex:12",
  "message": "Undefined control sequence.",
  "context": "\\foo bar",
  "root_cause": "命令未定义：拼写错误、所需宏包未加载或宏定义缺失",
  "suggestion": "检查 l.N 上下文中的命令拼写；确认已 \\usepackage 定义该命令的宏包；若是自定义宏，确保定义出现在调用之前。"
}
```

> ⚠️ 上述 JSON 片段均为**示例**，用于说明接口；不是任何正式案例结果。
> 完整分类表见 `SKILL.md` 第 7.1 节。
