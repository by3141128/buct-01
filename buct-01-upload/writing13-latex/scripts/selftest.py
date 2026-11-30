#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线自检：用 examples/ 下的示例工程验证 latex_check.py 与 latex_fix.py 真能跑通。

用法
----
    python scripts/selftest.py

特点
----
- 只用标准库，不需要 TeX 发行版（latex_fix.py 加 --no-compile）；
- 所有产物写到系统临时目录，不污染 /app/output，也不冒充当正式案例结果；
- 逐项打印 PASS/FAIL，退出码 0 表示全部通过，1 表示有失败项。
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "examples"


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True,
                          errors="replace", timeout=180)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="latex_selftest_"))
    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    # ---- 1) 检查器：应发现示例工程的 3 类问题 ----
    out1 = tmp / "check"
    r = run([sys.executable, str(SCRIPTS / "latex_check.py"),
             "--project-dir", str(EXAMPLES / "sample"),
             "--input-dir", str(EXAMPLES / "sample"),
             "--work-dir", str(EXAMPLES / "sample"),
             "--output-dir", str(out1)])
    check("latex_check 退出码为 0", r.returncode == 0, r.stderr[-400:])
    issues_path = out1 / "issues.json"
    issues = load(issues_path) if issues_path.exists() else []
    cats = set(i.get("category") for i in issues)
    check("检出 multiply_defined_label", "multiply_defined_label" in cats)
    check("检出 undefined_reference", "undefined_reference" in cats)
    check("检出 undefined_citation", "undefined_citation" in cats)
    check("未检出 rerun_required（示例无 .log）", "rerun_required" not in cats)

    # ---- 2) 修复器：只修可确定项、保留不可判定项 ----
    out2 = tmp / "fix"
    r = run([sys.executable, str(SCRIPTS / "latex_fix.py"),
             "--project-dir", str(EXAMPLES / "sample_fix"),
             "--input-dir", str(EXAMPLES / "sample_fix"),
             "--work-dir", str(EXAMPLES / "sample_fix"),
             "--output-dir", str(out2), "--no-compile"])
    check("latex_fix 退出码为 0", r.returncode == 0, r.stderr[-400:])

    res_path = out2 / "result.json"
    check("生成 result.json", res_path.exists())
    res = load(res_path) if res_path.exists() else {}
    check("result.json 含 case_id 字段", "case_id" in res)
    check("result.json 含 uncertainty/change_records",
          "uncertainty" in res and "change_records" in res)

    rules = set(c.get("rule") for c in res.get("change_records", []))
    for want in ("duplicate_label", "ref_sync", "align_rowbreak"):
        check("应用规则 %s" % want, want in rules)
    check("不再做模糊修复 undefined_ref_fix",
          "undefined_ref_fix" not in rules)

    keys = set(i.get("key") for i in res.get("issues", []))
    check("保留未定义的 fig:nonexistent", "fig:nonexistent" in keys)
    check("保留未定义的 missing2024", "missing2024" in keys)
    check("保留无法唯一判定的 sec:experiment", "sec:experiment" in keys)

    tex = out2 / "corrected" / "main.tex"
    body = tex.read_text(encoding="utf-8") if tex.exists() else ""
    check("重复标签已重命名为 sec:results-2", "sec:results-2" in body)
    check("align 已补行分隔 \\\\", "\\\\" in body)
    check("未定义文献条目未被编造", "@" not in body.split("\\bibliography")[0])

    report = out2 / "fix_report.json"
    check("生成 fix_report.json", report.exists())
    fr = load(report) if report.exists() else {}
    check("fix_report 含 build 与 post_check",
          "build" in fr and "post_check" in fr)

    print("临时目录: %s" % tmp)
    failed = [c for c in checks if not c[1]]
    for name, ok, detail in checks:
        line = ("PASS  " if ok else "FAIL  ") + name
        if not ok and detail:
            line += "  | " + detail
        print(line)
    print("\n%d/%d 通过" % (len(checks) - len(failed), len(checks)))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
