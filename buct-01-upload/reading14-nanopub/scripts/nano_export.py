#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nanopublication 机器可读导出与交付（纯 Python3 标准库）。

只做序列化、统计与契约透传，**不臆造任何断言或证据**：
  1. 读取 nanopub.json（断言数组 + 来源元数据 + 案例额外顶层字段）；
  2. 统计并写 manifest.json（断言数、证据数、来源数、字段覆盖率）；
  3. 导出 nanopub.trig（简化 RDF/TriG 草案，逐条忠实序列化）；
  4. 生成 result.json（case_id/status/sources/uncertainty/change_records，
     以及 output_contract 要求的全部字段，未填充字段诚实置 null）。

与 nano_check.py 的分工：
  nano_check.py 只做字段契约与质量校验，写 validation.json；
  nano_export.py 只做导出，读 nanopub.json（与可选 validation.json），
  写 nanopub.trig / manifest.json / result.json。

字段契约（与 SKILL.md 字段字典一致）：
  顶层: { "source": {...}, "assertions": [ ... ],
          "uncertainty": [str], "change_records": [dict], ...案例额外字段 }
  断言: { id, text, subject, relation, object, condition?, confidence,
          confidence_basis, evidence: [ {quote, locator, kind?} ] }
  来源: { paper, authors: [str], year, version?, doi? }
"""

import argparse
import datetime
import json
import os
import re
import sys

ASSERTION_COVERAGE_FIELDS = [
    "id", "text", "subject", "relation", "object",
    "condition", "confidence", "confidence_basis", "evidence",
]
EVIDENCE_COVERAGE_FIELDS = ["quote", "locator", "kind"]
SOURCE_COVERAGE_FIELDS = ["paper", "authors", "year", "version", "doi"]

# 这些键是脚本自有/保留键，不作为案例答案字段透传到 result.json 顶层。
RESERVED_TOP_KEYS = {
    "source", "assertions", "case_id", "caseId", "id",
    "uncertainty", "change_records", "sources", "additional_sources",
    "output_contract",
}


def utcnow_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace(
        "+00:00", "Z")


def load_json(path):
    """Return (obj, error_message)."""
    if not os.path.exists(path):
        return None, "文件不存在: %s" % path
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except json.JSONDecodeError as exc:
        return None, "JSON 解析失败(%s): %s" % (path, exc)
    except (OSError, UnicodeDecodeError) as exc:
        return None, "读取失败(%s): %s" % (path, exc)


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def is_missing(value):
    """契约字段是否未填充：仅 None 或空字符串视为缺失；空列表/空对象是合法值。"""
    return value is None or (isinstance(value, str) and not value.strip())


def collect_sources(nanopub):
    """主来源 + additional_sources 汇总为扁平列表，不改变内容。"""
    sources = []
    if isinstance(nanopub, dict):
        if isinstance(nanopub.get("source"), dict):
            sources.append(nanopub["source"])
        for extra in nanopub.get("additional_sources", []) or []:
            if isinstance(extra, dict):
                sources.append(extra)
    return sources


def _coverage_slot(values):
    total = len(values)
    filled = sum(1 for value in values if not is_missing(value))
    return {
        "filled": filled,
        "total": total,
        "ratio": round(filled / total, 4) if total else 0.0,
    }


def compute_manifest(case_id, nanopub):
    """统计 manifest：断言数、证据数、来源数、字段覆盖率（诚实计数）。"""
    assertions = []
    if isinstance(nanopub, dict) and isinstance(nanopub.get("assertions"), list):
        assertions = nanopub["assertions"]
    sources = collect_sources(nanopub)

    # 数组型字段按“非空数组”计为已填充（空数组/空列表视为未填充）。
    assertion_cov = {}
    for field in ASSERTION_COVERAGE_FIELDS:
        if field == "evidence":
            total = len(assertions)
            filled = 0
            for a in assertions:
                evidence = a.get("evidence") if isinstance(a, dict) else None
                if isinstance(evidence, list) and evidence:
                    filled += 1
            assertion_cov[field] = {
                "filled": filled, "total": total,
                "ratio": round(filled / total, 4) if total else 0.0,
            }
        else:
            values = [a.get(field) if isinstance(a, dict) else None for a in assertions]
            assertion_cov[field] = _coverage_slot(values)

    evidence_items = []
    for a in assertions:
        if not isinstance(a, dict):
            continue
        evidence = a.get("evidence")
        if isinstance(evidence, list):
            for ev in evidence:
                if isinstance(ev, dict):
                    evidence_items.append(ev)

    evidence_cov = {}
    for field in EVIDENCE_COVERAGE_FIELDS:
        values = [ev.get(field) if isinstance(ev, dict) else None for ev in evidence_items]
        evidence_cov[field] = _coverage_slot(values)

    source_cov = {}
    for field in SOURCE_COVERAGE_FIELDS:
        if field == "authors":
            total = len(sources)
            filled = 0
            for s in sources:
                authors = s.get("authors") if isinstance(s, dict) else None
                if isinstance(authors, list) and authors:
                    filled += 1
            source_cov[field] = {
                "filled": filled, "total": total,
                "ratio": round(filled / total, 4) if total else 0.0,
            }
        else:
            values = [s.get(field) if isinstance(s, dict) else None for s in sources]
            source_cov[field] = _coverage_slot(values)

    all_ratios = []
    for cov in (assertion_cov, evidence_cov, source_cov):
        for slot in cov.values():
            all_ratios.append(slot["ratio"])
    overall = round(sum(all_ratios) / len(all_ratios), 4) if all_ratios else 0.0

    return {
        "generated_at": utcnow_iso(),
        "case_id": str(case_id),
        "assertion_count": len(assertions),
        "evidence_count": len(evidence_items),
        "source_count": len(sources),
        "field_coverage": {
            "assertion": assertion_cov,
            "evidence": evidence_cov,
            "source": source_cov,
            "overall_ratio": overall,
        },
    }


def rdf_literal(value):
    """把任意值转成带转义的 RDF 字符串字面量。"""
    out = []
    for ch in str(value):
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def sanitize_local(value, fallback):
    """把断言/来源标识转成 TriG 可用的本地名（只替换非法字符，不改内容语义）。"""
    if value is None:
        value = fallback
    text = str(value).strip()
    if not text:
        text = fallback
    text = re.sub(r"[^A-Za-z0-9._\-]", "_", text)
    if not text or text[0].isdigit():
        text = "_" + text
    return text


def _triples(subject, pred_objs, indent="  "):
    """生成一组 `subject pred obj` 行；object 为 list 时用逗号连接。"""
    lines = []
    n = len(pred_objs)
    for i, (pred, objs) in enumerate(pred_objs):
        if isinstance(objs, (list, tuple)):
            obj_str = ", ".join(objs)
        else:
            obj_str = objs
        sep = " ;" if i < n - 1 else " ."
        lines.append("%s%s %s %s%s" % (indent, subject, pred, obj_str, sep))
    return lines


def export_trig(case_id, nanopub, path):
    """Best-effort 简化 RDF/TriG 草案。

    仅忠实序列化 nanopub.json 中已有的断言、证据与来源；不新增任何科学内容。
    词汇表使用本地 ex: 命名空间，非官方 Nanopublication 本体实现。
    """
    assertions = []
    sources = collect_sources(nanopub)
    if isinstance(nanopub, dict) and isinstance(nanopub.get("assertions"), list):
        assertions = nanopub["assertions"]

    case_local = sanitize_local(case_id, "unknown")
    np_subj = "ex:nanopublication-%s" % case_local

    lines = [
        "# Generated by nano_export.py from nanopub.json.",
        "# 简化 RDF（TriG）序列化草案：仅忠实序列化 nanopub.json 中的断言、证据与来源，",
        "# 未新增任何断言或证据。该文件非官方 Nanopublication 本体实现。",
        "@prefix ex:  <https://example.org/nanopub/> .",
        "@prefix np:  <http://www.nanopub.org/nschema#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "",
    ]

    # 来源/溯源图
    lines.append("%s {" % np_subj)
    prov_preds = [("a", "np:Nanopublication"), ("ex:caseId", rdf_literal(str(case_id)))]
    if sources:
        prov_preds.append(
            ("ex:source", ["ex:source-%d" % i for i in range(1, len(sources) + 1)]))
    lines.extend(_triples(np_subj, prov_preds))
    for i, source in enumerate(sources, start=1):
        ssubj = "ex:source-%d" % i
        spreds = [("a", "ex:Source")]
        if is_nonempty_str(source.get("paper")):
            spreds.append(("ex:paper", rdf_literal(source["paper"])))
        authors = source.get("authors")
        if isinstance(authors, list):
            author_strs = [rdf_literal(a) for a in authors if isinstance(a, str) and a.strip()]
            if author_strs:
                spreds.append(("ex:author", author_strs))
        if not is_missing(source.get("year")):
            spreds.append(("ex:year", rdf_literal(source["year"])))
        if is_nonempty_str(source.get("version")):
            spreds.append(("ex:version", rdf_literal(source["version"])))
        if is_nonempty_str(source.get("doi")):
            spreds.append(("ex:doi", rdf_literal(source["doi"])))
        lines.extend(_triples(ssubj, spreds))
    lines.append("}")
    lines.append("")

    # 每条断言一个命名图
    for idx, assertion in enumerate(assertions, start=1):
        if not isinstance(assertion, dict):
            continue
        local = sanitize_local(assertion.get("id"), "assertion-%d" % idx)
        subj = "ex:" + local
        graph_name = "ex:nanopublication-%s-assertion-%d" % (case_local, idx)
        lines.append("%s {" % graph_name)
        preds = [("a", "ex:Assertion")]
        for field, pred in (
            ("text", "ex:text"),
            ("subject", "ex:subject"),
            ("relation", "ex:relation"),
            ("object", "ex:object"),
            ("condition", "ex:condition"),
            ("confidence", "ex:confidence"),
            ("confidence_basis", "ex:confidenceBasis"),
        ):
            value = assertion.get(field)
            if is_nonempty_str(value):
                preds.append((pred, rdf_literal(value)))
        if sources:
            preds.append(("ex:source", "ex:source-1"))
        evidence = assertion.get("evidence")
        ev_refs = []
        if isinstance(evidence, list):
            for j, ev in enumerate(evidence, start=1):
                if isinstance(ev, dict):
                    ev_refs.append("ex:evidence-%d-%d" % (idx, j))
        if ev_refs:
            preds.append(("ex:evidence", ev_refs))
        lines.extend(_triples(subj, preds))
        if isinstance(evidence, list):
            for j, ev in enumerate(evidence, start=1):
                if not isinstance(ev, dict):
                    continue
                ev_subj = "ex:evidence-%d-%d" % (idx, j)
                epreds = [("a", "ex:Evidence")]
                for field, pred in (("quote", "ex:quote"),
                                    ("locator", "ex:locator"),
                                    ("kind", "ex:kind")):
                    value = ev.get(field)
                    if is_nonempty_str(value):
                        epreds.append((pred, rdf_literal(value)))
                lines.extend(_triples(ev_subj, epreds))
        lines.append("}")
        lines.append("")

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Nanopublication 机器可读导出与交付")
    ap.add_argument("--nanopub", default="/app/work/nanopub.json",
                    help="断言结构化输入 JSON（默认 /app/work/nanopub.json）")
    ap.add_argument("--case", default="/input/case.json",
                    help="案例元数据 JSON，读取 case_id 与 output_contract（默认 /input/case.json）")
    ap.add_argument("--outdir", default="/app/output",
                    help="输出目录（默认 /app/output）")
    ap.add_argument("--validation", default=None,
                    help="nano_check.py 生成的 validation.json（默认 <outdir>/validation.json）")
    ap.add_argument("--no-trig", action="store_true",
                    help="不导出 nanopub.trig")
    args = ap.parse_args(argv)

    os.makedirs(args.outdir, exist_ok=True)

    export_warnings = []

    case_id = None
    contract_fields = []
    case, case_err = load_json(args.case)
    if case_err:
        export_warnings.append("案例元数据不可用: %s" % case_err)
    elif isinstance(case, dict):
        case_id = case.get("case_id") or case.get("id") or case.get("caseId")
        contract = case.get("output_contract", {})
        if isinstance(contract, dict):
            contract_fields = [k for k in contract.keys() if isinstance(k, str)]
        elif isinstance(contract, list):
            contract_fields = [k for k in contract if isinstance(k, str)]

    nanopub, np_err = load_json(args.nanopub)
    if np_err:
        export_warnings.append(np_err)

    assertions = []
    sources = []
    uncertainty = []
    change_records = []
    extra_fields = {}
    if isinstance(nanopub, dict):
        if not case_id:
            case_id = nanopub.get("case_id") or nanopub.get("caseId") or nanopub.get("id")
        if isinstance(nanopub.get("assertions"), list):
            assertions = nanopub["assertions"]
        sources = collect_sources(nanopub)
        uncertainty = nanopub.get("uncertainty") if isinstance(
            nanopub.get("uncertainty"), list) else []
        change_records = nanopub.get("change_records") if isinstance(
            nanopub.get("change_records"), list) else []
        extra_fields = {k: v for k, v in nanopub.items() if k not in RESERVED_TOP_KEYS}

    case_id = str(case_id) if case_id not in (None, "") else "unknown"

    validation_path = args.validation or os.path.join(args.outdir, "validation.json")
    validation, val_err = load_json(validation_path)
    if val_err:
        export_warnings.append("validation.json 不可用: %s" % val_err)
        validation = None

    # 状态：优先采用 nano_check.py 的校验结论；不可用时做最小结构判断。
    if np_err:
        status = "failed"
    elif isinstance(validation, dict) and validation.get("status"):
        status = str(validation["status"])
    elif not assertions:
        status = "failed"
    else:
        status = "ok"
    if status == "ok" and export_warnings:
        status = "partial"

    manifest = compute_manifest(case_id, nanopub)

    export_record = {
        "at": utcnow_iso(),
        "by": "nano_export.py",
        "action": "exported",
        "detail": "status=%s assertions=%d evidence=%d sources=%d"
                  % (status, manifest["assertion_count"],
                     manifest["evidence_count"], manifest["source_count"]),
    }
    change_records = list(change_records) + [export_record]

    result = dict(extra_fields)
    result["case_id"] = case_id
    result["status"] = status
    result["sources"] = sources
    result["assertions"] = assertions
    result["uncertainty"] = list(uncertainty)
    result["change_records"] = change_records
    if validation is not None:
        result["validation"] = validation
    result["manifest"] = manifest

    artifacts = {
        "nanopub.json": os.path.abspath(args.nanopub),
        "manifest.json": os.path.join(args.outdir, "manifest.json"),
    }
    if validation is not None:
        artifacts["validation.json"] = validation_path
    if not args.no_trig:
        trig_path = os.path.join(args.outdir, "nanopub.trig")
        try:
            export_trig(case_id, nanopub, trig_path)
            artifacts["nanopub.trig"] = trig_path
        except (OSError, UnicodeError) as exc:
            export_warnings.append("nanopub.trig 导出失败: %s" % exc)
    result["artifacts"] = artifacts

    # output_contract：未填充字段诚实置 null 并记录。
    output_contract_missing = []
    for field in contract_fields:
        if field not in result:
            result[field] = None
            output_contract_missing.append(field)
        elif is_missing(result[field]):
            result[field] = None
            output_contract_missing.append(field)
    if output_contract_missing:
        export_warnings.append(
            "output_contract 字段未填充(值为空): %s" % ", ".join(output_contract_missing))
        if status == "ok":
            status = "partial"
    result["status"] = status
    result["output_contract_missing"] = output_contract_missing

    # 质量告警合并（放最后，确保覆盖导出与契约检查新增的告警）：
    # 导出自身的告警 + 校验脚本的 warnings，便于下游直接读取。
    quality_warnings = list(export_warnings)
    if isinstance(validation, dict):
        for warning in validation.get("warnings", []) or []:
            if warning not in quality_warnings:
                quality_warnings.append(warning)
    result["quality_warnings"] = quality_warnings

    manifest_path = os.path.join(args.outdir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    result_path = os.path.join(args.outdir, "result.json")
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    summary = {
        "status": status,
        "case_id": case_id,
        "assertion_count": manifest["assertion_count"],
        "evidence_count": manifest["evidence_count"],
        "source_count": manifest["source_count"],
        "output_contract_missing": output_contract_missing,
        "artifacts": artifacts,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
