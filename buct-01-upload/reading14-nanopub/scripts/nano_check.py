#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nanopublication 结构化结果机械校验（纯 Python3 标准库）。

只做校验，不生成任何科学内容，也不写 result.json / nanopub.trig：
  1. 读取 nanopub.json（断言数组 + 来源元数据），校验 JSON 合法性与字段契约；
  2. 按启发式规则告警“整段塞进一条断言 / 证据不是最小片段 / 来源不完整”；
  3. 写 validation.json（status/errors/warnings/断言数/证据数/来源数）。

导出由 nano_export.py 负责：读 nanopub.json（与 validation.json），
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

CONFIDENCE_VALUES = {"high", "medium", "low", "unknown"}

RELATION_VOCAB = {
    "claims", "finds", "shows", "demonstrates", "improves", "outperforms",
    "correlates", "associates", "causes", "increases", "decreases", "reduces",
    "enhances", "inhibits", "activates", "binds", "expresses", "predicts",
    "compares", "equals", "is_a", "has_part", "derived_from", "located_in",
    "measured_in", "uses", "evaluates", "consists_of", "other",
}

CONFIDENCE_BASIS_VOCAB = {
    "direct_quote", "figure_data", "table_data", "author_statement",
    "statistical_result", "reported_value", "inferred", "expert_judgment",
    "other",
}

EVIDENCE_KIND_VOCAB = {"direct", "inferred"}

# “并列/递进”标记，用于检测一条断言里塞了多个可独立判断的命题。
_PARALLEL_MARKERS = re.compile(
    r"并且|而且|此外|与此同时|一方面|另一方面|除此之外|以及|同时|"
    r"moreover|furthermore|in addition|additionally|as well as|；|;",
    re.IGNORECASE,
)
_STRONG_SINGLE_MARKERS = (
    "一方面", "另一方面", "并且", "而且", "与此同时", "此外",
    "furthermore", "moreover", "in addition", "additionally", "as well as",
)

LONG_ASSERTION_CHARS = 400   # 超过视为“疑似整段塞入”
LONG_EVIDENCE_CHARS = 500    # 超过视为“证据片段不够最小”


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


def check_source(source, errors, warnings):
    """Validate top-level source metadata."""
    if not isinstance(source, dict):
        errors.append("source 必须是对象(dict)")
        return
    if not is_nonempty_str(source.get("paper")):
        errors.append("source.paper 缺失或为空")
    authors = source.get("authors")
    if not isinstance(authors, list) or not authors:
        errors.append("source.authors 缺失、为空或不是非空数组")
    else:
        for idx, author in enumerate(authors):
            if not isinstance(author, str) or not author.strip():
                warnings.append("source.authors[%d] 不是非空字符串" % idx)
    year = source.get("year")
    if year is None or (isinstance(year, str) and not year.strip()):
        errors.append("source.year 缺失或为空")
    if not is_nonempty_str(source.get("version")):
        warnings.append("source.version 缺失，版本可追溯性降低")
    if not is_nonempty_str(source.get("doi")):
        warnings.append("source.doi 缺失，来源去重与回溯能力降低")


def check_assertion(assertion, idx, errors, warnings):
    """Validate one assertion; append messages to shared lists."""
    label = "assertions[%d]" % idx
    if not isinstance(assertion, dict):
        errors.append("%s 必须是对象(dict)" % label)
        return

    aid = assertion.get("id")
    if not is_nonempty_str(aid):
        errors.append("%s.id 缺失或为空" % label)

    text = assertion.get("text", "")
    if not is_nonempty_str(text):
        errors.append("%s.text 缺失或为空" % label)
    else:
        if len(text) > LONG_ASSERTION_CHARS:
            warnings.append(
                "%s 文本 %d 字符 > %d，疑似把整段塞进一条断言"
                % (label, len(text), LONG_ASSERTION_CHARS))
        lowered = text.lower()
        marker_count = len(_PARALLEL_MARKERS.findall(text))
        has_strong = any(m in lowered for m in _STRONG_SINGLE_MARKERS)
        if has_strong or marker_count >= 2:
            warnings.append(
                "%s 疑似包含多个可独立判断的命题（并列/递进标记 %d 个），"
                "建议继续拆分" % (label, marker_count))

    if not is_nonempty_str(assertion.get("subject")):
        errors.append("%s.subject 缺失或为空" % label)
    if not is_nonempty_str(assertion.get("relation")):
        errors.append("%s.relation 缺失或为空" % label)
    else:
        rel = assertion["relation"].strip()
        if rel not in RELATION_VOCAB:
            warnings.append(
                "%s.relation=%r 不在推荐受控词表内，建议映射到标准关系" % (label, rel))
    if not is_nonempty_str(assertion.get("object")):
        errors.append("%s.object 缺失或为空" % label)

    conf = assertion.get("confidence")
    if not is_nonempty_str(conf) or str(conf).strip().lower() not in CONFIDENCE_VALUES:
        errors.append(
            "%s.confidence=%r 不在受控取值 %s 内"
            % (label, conf, sorted(CONFIDENCE_VALUES)))
    basis = assertion.get("confidence_basis")
    if not is_nonempty_str(basis):
        errors.append("%s.confidence_basis 缺失或为空" % label)
    elif basis.strip() not in CONFIDENCE_BASIS_VOCAB:
        warnings.append(
            "%s.confidence_basis=%r 不在推荐受控词表内" % (label, basis))

    evidence = assertion.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        errors.append("%s.evidence 缺失、为空或不是数组" % label)
        return

    has_full_evidence = False
    for j, ev in enumerate(evidence):
        elabel = "%s.evidence[%d]" % (label, j)
        if not isinstance(ev, dict):
            errors.append("%s 必须是对象(dict)" % elabel)
            continue
        quote = ev.get("quote")
        locator = ev.get("locator")
        if not is_nonempty_str(quote):
            warnings.append("%s.quote 缺失或为空" % elabel)
        if not is_nonempty_str(locator):
            warnings.append("%s.locator 缺失或为空" % elabel)
        else:
            if len(locator.strip()) < 3:
                warnings.append("%s.locator=%r 过短，可能无法回到原文" % (elabel, locator))
        if is_nonempty_str(quote) and is_nonempty_str(locator):
            has_full_evidence = True
        if is_nonempty_str(quote) and len(quote) > LONG_EVIDENCE_CHARS:
            warnings.append(
                "%s.quote %d 字符 > %d，证据片段疑似不够最小"
                % (elabel, len(quote), LONG_EVIDENCE_CHARS))
        kind = ev.get("kind")
        if kind is not None and kind not in EVIDENCE_KIND_VOCAB:
            warnings.append(
                "%s.kind=%r 不在 {direct, inferred} 内，按未区分处理" % (elabel, kind))

    if not has_full_evidence:
        errors.append(
            "%s 缺少至少一条同时含非空 quote 与 locator 的证据" % label)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Nanopublication 结果校验")
    ap.add_argument("--nanopub", default="/app/work/nanopub.json",
                    help="断言结构化输入 JSON（默认 /app/work/nanopub.json）")
    ap.add_argument("--case", default="/input/case.json",
                    help="案例元数据 JSON，读取 case_id（默认 /input/case.json）")
    ap.add_argument("--outdir", default="/app/output",
                    help="输出目录（默认 /app/output）")
    args = ap.parse_args(argv)

    errors, warnings = [], []
    nanopub, np_err = load_json(args.nanopub)
    if np_err:
        errors.append(np_err)

    case_id = None
    case, case_err = load_json(args.case)
    if case_err:
        warnings.append("案例元数据不可用: %s" % case_err)
    elif isinstance(case, dict):
        case_id = case.get("case_id") or case.get("id") or case.get("caseId")

    assertions = []
    source = None
    additional_sources = []

    if nanopub is not None:
        if not isinstance(nanopub, dict):
            errors.append("nanopub.json 顶层必须是对象(dict)")
        else:
            if not case_id:
                case_id = nanopub.get("case_id") or nanopub.get("caseId") or nanopub.get("id")
            source = nanopub.get("source")
            check_source(source, errors, warnings)
            if isinstance(nanopub.get("assertions"), list) and nanopub["assertions"]:
                assertions = nanopub["assertions"]
                seen_ids = set()
                for i, assertion in enumerate(assertions):
                    check_assertion(assertion, i, errors, warnings)
                    aid = assertion.get("id") if isinstance(assertion, dict) else None
                    if is_nonempty_str(aid):
                        if aid in seen_ids:
                            errors.append("断言 id 重复: %r" % aid)
                        seen_ids.add(aid)
            else:
                errors.append("assertions 缺失、为空或不是数组")
            additional_sources = nanopub.get("additional_sources") if isinstance(
                nanopub.get("additional_sources"), list) else []

    case_id = str(case_id) if case_id not in (None, "") else "unknown"

    evidence_count = 0
    for a in assertions:
        if not isinstance(a, dict):
            continue
        evidence = a.get("evidence")
        if isinstance(evidence, list):
            evidence_count += sum(1 for ev in evidence if isinstance(ev, dict))

    source_count = 0
    if isinstance(source, dict):
        source_count += 1
    source_count += sum(1 for s in additional_sources if isinstance(s, dict))

    if errors:
        status = "failed"
    elif warnings:
        status = "partial"
    else:
        status = "ok"

    validation = {
        "status": status,
        "generated_at": utcnow_iso(),
        "case_id": case_id,
        "errors": errors,
        "warnings": warnings,
        "assertion_count": len(assertions),
        "evidence_count": evidence_count,
        "source_count": source_count,
    }

    os.makedirs(args.outdir, exist_ok=True)
    val_path = os.path.join(args.outdir, "validation.json")
    with open(val_path, "w", encoding="utf-8") as fh:
        json.dump(validation, fh, ensure_ascii=False, indent=2)

    summary = {
        "status": status,
        "case_id": case_id,
        "errors": len(errors),
        "warnings": len(warnings),
        "assertion_count": len(assertions),
        "evidence_count": evidence_count,
        "source_count": source_count,
        "validation.json": val_path,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
