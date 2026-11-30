#!/usr/bin/env python3
"""Render an evidence-linked introduction from draft.json (stdlib only).

The renderer formats supplied text; it never writes or paraphrases scientific
content. Strict validation is the default. Use --allow-partial only to preserve
an honestly degraded draft when the source material is insufficient.

Exit codes: 0=ok, 1=partial output written, 2=invalid input/no files written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

SKILL = "evidence-linked-introduction"
RENDERER = "render_intro.py"
SECTIONS = ("background", "related_work", "research_gap", "contributions")
REQUIRED_DRAFT_FIELDS = (
    "case_id", "language", "sections", "references", "claims", "gaps", "contributions"
)
REQUIRED_REF_FIELDS = ("authors", "year", "source", "locator", "group")
DECLARED_CLAIM_STATUSES = {
    "author_judgment", "inference", "material_insufficient", "conflicting"
}
UNVERIFIED_STATUSES = {"unverified", "metadata_unverified", "unchecked"}
SUPERLATIVES = ("首次", "颠覆", "革命性", "全面优于", "国际领先", "填补空白")
REF_ID_RE = re.compile(r"R[1-9][0-9]*$")
INLINE_REF_RE = re.compile(r"\[(R[1-9][0-9]*)\]")
UNGROUPED = {"zh": "其他（未分组）", "en": "Other (ungrouped)"}
HEADINGS = {
    "zh": {
        "title": "引言与相关工作（草稿）", "background": "研究背景",
        "related_work": "相关工作", "research_gap": "研究空白",
        "contributions": "本文贡献", "refs": "参考文献", "derived": "推导依据",
        "evidence": "证据", "judgment": "（作者判断）",
        "missing": "材料不足：此部分未由 draft.json 提供，需作者补写。",
        "note": "> 本稿由 scripts/render_intro.py 依据 draft.json 机械渲染；"
                "未新增或改写科学内容，`[Rn]` 可在 evidence_map.md 回溯。",
        "unverified": "（元数据待核）",
    },
    "en": {
        "title": "Introduction and Related Work (draft)", "background": "Background",
        "related_work": "Related Work", "research_gap": "Research Gap",
        "contributions": "Contributions", "refs": "References", "derived": "derived from",
        "evidence": "evidence", "judgment": " (author judgment)",
        "missing": "Insufficient material: this part is absent from draft.json and must be written by the author.",
        "note": "> Rendered mechanically from draft.json by scripts/render_intro.py; "
                "no scientific content was added or paraphrased; `[Rn]` keys resolve in evidence_map.md.",
        "unverified": "(metadata unverified)",
    },
}


class DraftError(Exception):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("; ".join(problems))


def txt(value):
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def norm_language(value):
    return "en" if txt(value).lower().startswith("en") else "zh"


def ids(item, key):
    raw = item.get(key, [])
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = []
    for value in raw:
        value = txt(value)
        if value and value not in out:
            out.append(value)
    return out


def markers(ref_ids):
    return "".join("[%s]" % rid for rid in ref_ids)


def with_citations(text, ref_ids):
    body = txt(text)
    missing = [rid for rid in ref_ids if ("[%s]" % rid) not in body]
    if missing:
        body = body.rstrip() + " " + markers(missing)
    return body


def cell(value):
    return txt(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ") or "—"


def short(value, limit=100):
    value = txt(value).replace("\n", " ")
    return value if len(value) <= limit else value[:limit - 1] + "…"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def read_json(path, label):
    if not os.path.isfile(path):
        raise DraftError(["%s 不存在：%s" % (label, path)])
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (ValueError, OSError, UnicodeError) as exc:
        raise DraftError(["%s 无法解析为 UTF-8 JSON：%s (%s)" % (label, path, exc)])


def inline_ids(value):
    return sorted(set(INLINE_REF_RE.findall(txt(value))))


def validate(draft):
    """Return normalized data, warnings, and validation problems."""
    problems, warnings = [], []
    for key in REQUIRED_DRAFT_FIELDS:
        if key not in draft:
            problems.append("缺少顶层字段：%s" % key)
    if not txt(draft.get("case_id")):
        problems.append("draft.case_id 不能为空")
    if txt(draft.get("language")) and not txt(draft.get("language")).lower().startswith(("zh", "en")):
        problems.append("draft.language 仅支持 zh 或 en")

    raw_sections = draft.get("sections", {})
    if not isinstance(raw_sections, dict):
        problems.append("draft.sections 必须是对象")
        raw_sections = {}
    sections = {}
    for sec in SECTIONS:
        if sec not in raw_sections:
            problems.append("sections 缺少键：%s" % sec)
        value = raw_sections.get(sec, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            problems.append("sections.%s 必须是字符串" % sec)
            value = ""
        sections[sec] = value.strip()

    raw_refs = draft.get("references", [])
    if not isinstance(raw_refs, list):
        problems.append("draft.references 必须是数组")
        raw_refs = []
    if not raw_refs:
        problems.append("references 为空：文献不足时须用 --allow-partial 并明确降级")
    refs, refs_by_id = [], {}
    for index, ref in enumerate(raw_refs, 1):
        if not isinstance(ref, dict):
            problems.append("references[%d] 不是对象" % index)
            continue
        rid = txt(ref.get("id"))
        if not rid:
            problems.append("references[%d] 缺少 id" % index)
            continue
        if not REF_ID_RE.fullmatch(rid):
            problems.append("引用 id 必须是 R1/R2/... 形式：%s" % rid)
        if rid in refs_by_id:
            problems.append("引用 id 重复：%s" % rid)
            continue
        refs.append(ref)
        refs_by_id[rid] = ref
        missing = [key for key in REQUIRED_REF_FIELDS if not txt(ref.get(key))]
        if missing:
            problems.append("引用 %s 缺少字段：%s" % (rid, ", ".join(missing)))
        status = txt(ref.get("status")).lower() or "unchecked"
        if status in ("fabricated", "invented", "fake"):
            problems.append("引用 %s 被标为 fabricated/invented，不得进入稿件" % rid)
        elif status in UNVERIFIED_STATUSES:
            warnings.append("引用 %s 的元数据或核验状态为 %s" % (rid, status))

    raw_claims = draft.get("claims", [])
    if not isinstance(raw_claims, list):
        problems.append("draft.claims 必须是数组")
        raw_claims = []
    claims, claims_by_section = [], {sec: [] for sec in SECTIONS}
    claim_ids = set()
    for index, claim in enumerate(raw_claims, 1):
        if not isinstance(claim, dict):
            problems.append("claims[%d] 不是对象" % index)
            continue
        cid = txt(claim.get("id"))
        if not cid:
            problems.append("claims[%d] 缺少 id" % index)
            cid = "C%d" % index
        if cid in claim_ids:
            problems.append("论断 id 重复：%s" % cid)
        claim_ids.add(cid)
        sec = txt(claim.get("section"))
        if sec not in SECTIONS:
            problems.append("论断 %s 的 section 缺失或非法：%s" % (cid, sec or "—"))
            continue
        if not txt(claim.get("text")):
            problems.append("论断 %s 缺少 text" % cid)
            continue
        if "citation_ids" not in claim:
            problems.append("论断 %s 缺少 citation_ids（无引用的作者判断也须给空数组）" % cid)
        citation_ids = ids(claim, "citation_ids")
        dangling = [rid for rid in citation_ids if rid not in refs_by_id]
        if dangling:
            problems.append("论断 %s 引用了不存在的引用：%s" % (cid, ", ".join(dangling)))
        status = txt(claim.get("status")) or ("supported" if citation_ids else "material_insufficient")
        if status not in DECLARED_CLAIM_STATUSES and not citation_ids:
            problems.append("论断 %s 无引用且未声明为作者判断/材料不足/冲突" % cid)
        if citation_ids and not txt(claim.get("source_locator")):
            problems.append("论断 %s 有引用但缺少 source_locator" % cid)
        inline = inline_ids(claim.get("text"))
        not_declared = [rid for rid in inline if rid not in citation_ids]
        if not_declared:
            problems.append("论断 %s 正文中的引用未列入 citation_ids：%s" % (cid, ", ".join(not_declared)))
        bad_inline = [rid for rid in inline if rid not in refs_by_id]
        if bad_inline:
            problems.append("论断 %s 正文含未定义引用：%s" % (cid, ", ".join(bad_inline)))
        if sec == "related_work" and not txt(claim.get("group")):
            groups = {txt(refs_by_id[rid].get("group")) for rid in citation_ids if rid in refs_by_id}
            groups.discard("")
            if not groups:
                problems.append("相关工作论断 %s 缺少 group，且引用也未提供分组" % cid)
        normalized = dict(claim)
        normalized.update({"id": cid, "section": sec, "status": status})
        claims.append(normalized)
        claims_by_section[sec].append(normalized)

    for sec in ("background", "related_work"):
        if not sections[sec] and not claims_by_section[sec]:
            problems.append("缺少部分：%s" % sec)
    if not claims_by_section["related_work"]:
        problems.append("related_work 至少需要一条结构化论断，以便分组和证据映射")

    raw_gaps = draft.get("gaps", [])
    if not isinstance(raw_gaps, list):
        problems.append("draft.gaps 必须是数组")
        raw_gaps = []
    if not raw_gaps:
        problems.append("gaps 至少需一条；无法从文献推出时应降级而不是虚构")
    gaps = []
    for index, gap in enumerate(raw_gaps, 1):
        if not isinstance(gap, dict):
            problems.append("gaps[%d] 不是对象" % index)
            continue
        if not txt(gap.get("text")):
            problems.append("研究空白 %d 缺少 text" % index)
            continue
        derived = ids(gap, "derived_from")
        if not derived:
            problems.append("研究空白 %d 缺少 derived_from" % index)
        dangling = [rid for rid in derived if rid not in refs_by_id]
        if dangling:
            problems.append("研究空白 %d 的 derived_from 无法解析：%s" % (index, ", ".join(dangling)))
        unverified = [rid for rid in derived if rid in refs_by_id and
                      (txt(refs_by_id[rid].get("status")).lower() or "unchecked") in UNVERIFIED_STATUSES]
        if unverified:
            problems.append("研究空白 %d 使用了未核实引用作为关键依据：%s" % (index, ", ".join(unverified)))
        if not txt(gap.get("rationale")):
            problems.append("研究空白 %d 缺少 rationale" % index)
        bad_inline = [rid for rid in inline_ids(gap.get("text")) if rid not in refs_by_id]
        if bad_inline:
            problems.append("研究空白 %d 正文含未定义引用：%s" % (index, ", ".join(bad_inline)))
        gaps.append(gap)

    raw_contributions = draft.get("contributions", [])
    if not isinstance(raw_contributions, list):
        problems.append("draft.contributions 必须是数组")
        raw_contributions = []
    if not raw_contributions:
        problems.append("contributions 至少需一条；无证据时不得编造贡献")
    contributions = []
    for index, contribution in enumerate(raw_contributions, 1):
        if not isinstance(contribution, dict):
            problems.append("contributions[%d] 不是对象" % index)
            continue
        text = txt(contribution.get("text"))
        if not text:
            problems.append("贡献 %d 缺少 text" % index)
            continue
        if not txt(contribution.get("evidence_locator")):
            problems.append("贡献 %d 缺少 evidence_locator" % index)
        hits = [word for word in SUPERLATIVES if word in text]
        if hits:
            warnings.append("贡献 %d 含需证据支持的强度词：%s" % (index, "/".join(hits)))
        contributions.append(contribution)

    if not sections["research_gap"] and not claims_by_section["research_gap"] and not gaps:
        problems.append("缺少部分：research_gap")
    if not sections["contributions"] and not claims_by_section["contributions"] and not contributions:
        problems.append("缺少部分：contributions")

    # Prose may contain only references that actually exist. Prefer structured
    # claims for factual prose so each sentence remains visible in evidence_map.
    for sec in SECTIONS:
        bad = [rid for rid in inline_ids(sections[sec]) if rid not in refs_by_id]
        if bad:
            problems.append("sections.%s 含未定义引用：%s" % (sec, ", ".join(bad)))
        if inline_ids(sections[sec]):
            warnings.append("sections.%s 含直接引用；相应事实也应有 claims/gaps 证据映射" % sec)

    for sec in SECTIONS:
        size = len(sections[sec]) + sum(len(txt(item.get("text"))) for item in claims_by_section[sec])
        if sec == "research_gap":
            size += sum(len(txt(item.get("text"))) for item in gaps)
        if sec == "contributions":
            size += sum(len(txt(item.get("text"))) for item in contributions)
        if 0 < size < 60:
            warnings.append("部分 %s 正文仅 %d 字符，需人工检查是否过简" % (sec, size))

    return {
        "sections": sections, "refs": refs, "refs_by_id": refs_by_id,
        "ref_ids": [txt(ref.get("id")) for ref in refs],
        "claims": claims, "claims_by_section": claims_by_section,
        "gaps": gaps, "contributions": contributions,
    }, warnings, problems


def claim_paragraph(claim, data, lang):
    text = with_citations(claim.get("text"), ids(claim, "citation_ids"))
    if txt(claim.get("status")) in ("author_judgment", "inference"):
        text += HEADINGS[lang]["judgment"]
    return text


def section_blocks(sec, data, lang, mode):
    blocks = []
    claims = data["claims_by_section"][sec]
    prose_first = mode == "prose" and sec in ("background", "related_work")
    if claims and not prose_first and sec == "related_work":
        groups, order = {}, []
        for claim in claims:
            group = txt(claim.get("group"))
            if not group:
                citation_ids = ids(claim, "citation_ids")
                if citation_ids:
                    group = txt(data["refs_by_id"].get(citation_ids[0], {}).get("group"))
            group = group or UNGROUPED[lang]
            if group not in groups:
                groups[group] = []
                order.append(group)
            groups[group].append(claim)
        for index, group in enumerate(order, 1):
            blocks.append("### 2.%d %s" % (index, group))
            blocks.extend(claim_paragraph(claim, data, lang) for claim in groups[group])
    elif not prose_first:
        blocks.extend(claim_paragraph(claim, data, lang) for claim in claims)

    if sec == "research_gap":
        for gap in data["gaps"]:
            body = txt(gap.get("text"))
            derived = ids(gap, "derived_from")
            if derived:
                suffix = ("（%s：%s）" if lang == "zh" else " (%s: %s)") % (
                    HEADINGS[lang]["derived"], markers(derived))
                body = body.rstrip() + suffix
            blocks.append(body)
    if sec == "contributions":
        items = []
        for index, contribution in enumerate(data["contributions"], 1):
            line = "%d. %s" % (index, txt(contribution.get("text")))
            if data.get("inline_evidence"):
                suffix = ("（%s：%s）" if lang == "zh" else " (%s: %s)") % (
                    HEADINGS[lang]["evidence"], txt(contribution.get("evidence_locator")))
                line += suffix
            items.append(line)
        if items:
            blocks.append("\n".join(items))

    prose = data["sections"][sec]
    if prose and (mode == "both" or prose_first or not blocks):
        blocks.append(prose)
    if not blocks:
        blocks.append("> " + HEADINGS[lang]["missing"])
    return blocks


def render_manuscript(data, lang, title, case_id, mode):
    lines = ["# " + title, "", HEADINGS[lang]["note"], ""]
    if lang == "zh":
        lines += ["> case_id: `%s`；引用格式：`[Rn]`。" % case_id, ""]
    else:
        lines += ["> case_id: `%s`; citation style: `[Rn]`." % case_id, ""]
    for index, sec in enumerate(SECTIONS, 1):
        lines += ["## %d. %s" % (index, HEADINGS[lang][sec]), ""]
        for block in section_blocks(sec, data, lang, mode):
            lines += [block, ""]
    if data["ref_ids"]:
        lines += ["## 5. %s" % HEADINGS[lang]["refs"], ""]
        for rid in data["ref_ids"]:
            ref = data["refs_by_id"][rid]
            entry = "[%s] %s. (%s)." % (rid, txt(ref.get("authors")).rstrip(".。"), txt(ref.get("year")))
            if txt(ref.get("title")):
                entry += " %s." % txt(ref.get("title")).rstrip(".。")
            entry += " %s." % txt(ref.get("source")).rstrip(".。")
            if txt(ref.get("doi")):
                entry += " DOI: %s." % txt(ref.get("doi")).rstrip(".。")
            status = txt(ref.get("status")).lower() or "unchecked"
            if status in UNVERIFIED_STATUSES:
                entry += " " + HEADINGS[lang]["unverified"]
            lines += [re.sub(r"\s+", " ", entry), ""]
    return "\n".join(lines).rstrip() + "\n"


def render_evidence_map(data, lang, problems, warnings):
    zh = lang == "zh"
    rows = ["# 证据对照表（evidence map）" if zh else "# Evidence map", "",
            "> 由 draft.json 机械生成；所有定位均来自输入，复核时须打开原材料。" if zh else
            "> Mechanically generated from draft.json; every locator is copied from the input and must be checked against the original material.", ""]
    rows += ["## 1. 论断 → 引用 → 来源" if zh else "## 1. Claim -> citation -> source", "",
             "| 论断 | 部分 | 论断摘要 | 引用 | 来源定位 | 状态 |" if zh else
             "| Claim | Section | Text | Citations | Source locator | Status |",
             "|---|---|---|---|---|---|"]
    if data["claims"]:
        for claim in data["claims"]:
            rows.append("| %s | %s | %s | %s | %s | %s |" % (
                cell(claim.get("id")), cell(claim.get("section")), cell(short(claim.get("text"))),
                cell(" ".join("[%s]" % rid for rid in ids(claim, "citation_ids"))),
                cell(claim.get("source_locator")), cell(claim.get("status"))))
    else:
        rows.append("| — | — | 无结构化论断 | — | — | — |")

    rows += ["", "## 2. 研究空白 → 推导依据" if zh else "## 2. Gap -> derivation", "",
             "| # | 空白 | 依据引用 | 推导理由 |" if zh else "| # | Gap | References | Rationale |",
             "|---|---|---|---|"]
    if data["gaps"]:
        for index, gap in enumerate(data["gaps"], 1):
            rows.append("| %d | %s | %s | %s |" % (
                index, cell(gap.get("text")),
                cell(" ".join("[%s]" % rid for rid in ids(gap, "derived_from"))), cell(gap.get("rationale"))))
    else:
        rows.append("| — | 无结构化研究空白 | — | — |")

    rows += ["", "## 3. 贡献 → 证据" if zh else "## 3. Contribution -> evidence", "",
             "| # | 贡献 | 证据定位（方法/图表/实验） |" if zh else
             "| # | Contribution | Evidence locator (method/figure/experiment) |", "|---|---|---|"]
    if data["contributions"]:
        for index, contribution in enumerate(data["contributions"], 1):
            rows.append("| %d | %s | %s |" % (
                index, cell(contribution.get("text")), cell(contribution.get("evidence_locator"))))
    else:
        rows.append("| — | 无结构化贡献 | — |")

    rows += ["", "## 4. 引用与核验状态" if zh else "## 4. References and verification", "",
             "| ID | 作者 | 年份 | 题名 | 来源 | DOI | 材料定位 | 分组 | 状态 |" if zh else
             "| ID | Authors | Year | Title | Venue/source | DOI | Material locator | Group | Status |",
             "|---|---|---|---|---|---|---|---|---|"]
    if data["refs"]:
        for rid in data["ref_ids"]:
            ref = data["refs_by_id"][rid]
            rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                cell(rid), cell(ref.get("authors")), cell(ref.get("year")), cell(ref.get("title")),
                cell(ref.get("source")), cell(ref.get("doi")), cell(ref.get("locator")),
                cell(ref.get("group")), cell(ref.get("status") or "unchecked")))
    else:
        rows.append("| — | 文献库为空 | — | — | — | — | — | — | — |")

    open_items = ["- " + item for item in problems + warnings]
    for claim in data["claims"]:
        if txt(claim.get("status")) in DECLARED_CLAIM_STATUSES:
            open_items.append("- 论断 %s：%s。" % (claim.get("id"), claim.get("status")) if zh else
                              "- Claim %s: %s." % (claim.get("id"), claim.get("status")))
    rows += ["", "## 5. 未决与降级项" if zh else "## 5. Open and degraded items", ""]
    rows += open_items or ["- 无（仅限机械检查，科学质量仍需人工复核）。" if zh else
                           "- None found by mechanical checks; scientific quality still requires human review."]
    return "\n".join(rows).rstrip() + "\n"


def auto_contract_key(key):
    lowered = key.lower()
    return (("case" in lowered and "id" in lowered) or lowered in ("status", "状态") or
            any(token in lowered for token in ("manuscript", "intro", "draft", "evidence", "result",
                                               "audit", "source", "uncertain", "change", "warning")) or
            any(token in key for token in ("正文", "稿件", "证据", "结果", "审计", "来源", "不确定", "修改", "警告")))


def contract_value(key, value, case_id, status, outputs, sources, uncertainty, changes, warnings, outdir):
    """Fill only recognizable blank contract fields; never invent free text."""
    if value is not None and (not isinstance(value, str) or value.strip()):
        return value
    lowered = key.lower()
    if "case" in lowered and "id" in lowered:
        return case_id
    if lowered in ("status", "状态"):
        return status
    if "manuscript" in lowered or "intro" in lowered or "正文" in key or "稿件" in key:
        return outputs["manuscript.md"]
    if "draft" in lowered:
        return outputs["draft.json"]
    if "evidence" in lowered or "证据" in key:
        return outputs["evidence_map.md"]
    if "result" in lowered or "结果" in key:
        return outputs["result.json"]
    if "audit" in lowered or "审计" in key:
        path = os.path.abspath(os.path.join(outdir, "audit.json"))
        return path if os.path.isfile(path) else ""
    if "source" in lowered or "来源" in key:
        return sources
    if "uncertain" in lowered or "不确定" in key:
        return uncertainty
    if "change" in lowered or "修改" in key:
        return changes
    if "warning" in lowered or "警告" in key:
        return warnings
    return value


def build_result(draft, draft_path, case, data, status, warnings, problems, outputs, prior, outdir):
    case = case if isinstance(case, dict) else {}
    expected = txt(case.get("case_id") or case.get("id") or case.get("caseId"))
    case_id = expected or txt(draft.get("case_id")) or "unknown"
    if expected and txt(draft.get("case_id")) and expected != txt(draft.get("case_id")):
        warnings.append("draft.case_id 与 case.json 不一致；result 采用 case.json 的 %s" % expected)
        status = "partial"

    sources = []
    for rid in data["ref_ids"]:
        ref = data["refs_by_id"][rid]
        sources.append({
            "id": rid, "authors": txt(ref.get("authors")), "year": txt(ref.get("year")),
            "title": txt(ref.get("title")), "source": txt(ref.get("source")),
            "doi": txt(ref.get("doi")), "locator": txt(ref.get("locator")),
            "group": txt(ref.get("group")), "status": txt(ref.get("status")) or "unchecked",
        })
    uncertainty = []
    for problem in problems:
        uncertainty.append("校验未通过：" + problem)
    for rid in data["ref_ids"]:
        ref = data["refs_by_id"][rid]
        ref_status = txt(ref.get("status")).lower() or "unchecked"
        if ref_status in UNVERIFIED_STATUSES:
            uncertainty.append("引用 %s 未核实，状态为 %s" % (rid, ref_status))
    for claim in data["claims"]:
        claim_status = txt(claim.get("status"))
        if claim_status in DECLARED_CLAIM_STATUSES:
            uncertainty.append("论断 %s：%s" % (claim.get("id"), claim_status))

    changes = list(prior.get("change_records", [])) if isinstance(prior, dict) and isinstance(prior.get("change_records"), list) else []
    for output in outputs:
        changes.append({"seq": len(changes) + 1, "action": "render", "target": output["name"],
                        "tool": RENDERER, "detail": output["detail"]})

    result = {
        "case_id": case_id, "status": status, "skill": SKILL,
        "renderer": "scripts/" + RENDERER, "language": norm_language(draft.get("language")),
        "citation_style": "bracket",
        "outputs": dict(outputs_map(outputs, draft_path, outdir)),
        "counts": {"references": len(data["refs"]), "claims": len(data["claims"]),
                   "gaps": len(data["gaps"]), "contributions": len(data["contributions"])},
        "sources": sources, "uncertainty": uncertainty, "warnings": warnings,
        "change_records": changes,
        "limitations": "机械渲染与审计不证明转述准确、分组合理或空白成立；这些仍需对照原材料复核。",
    }
    if isinstance(prior, dict):
        for key, value in prior.items():
            if key not in result and key != "output_contract":
                result[key] = value

    original_contract = case.get("output_contract", {})
    if not original_contract and isinstance(prior, dict):
        original_contract = prior.get("output_contract", {})
    if isinstance(original_contract, dict):
        contract = dict(original_contract)
    elif isinstance(original_contract, list):
        contract = {txt(key): "" for key in original_contract if txt(key)}
    else:
        # Preserve unusual contract forms verbatim rather than inventing a schema.
        contract = original_contract
    if isinstance(contract, dict):
        if isinstance(prior, dict) and isinstance(prior.get("output_contract"), dict):
            for key, value in prior["output_contract"].items():
                if (key in contract and not auto_contract_key(key) and
                        (not isinstance(contract[key], str) or not contract[key].strip())):
                    contract[key] = value
        for key, value in list(contract.items()):
            contract[key] = contract_value(key, value, case_id, status, result["outputs"], sources,
                                           uncertainty, changes, warnings, outdir)
        empty = [key for key, value in contract.items()
                 if value is None or (isinstance(value, str) and not value.strip())]
        if empty:
            warnings.append("output_contract 未自动填充，需人工补齐：%s" % ", ".join(empty))
            uncertainty.append("output_contract 存在空字段：%s" % ", ".join(empty))
            status = "partial"
    result["status"] = status
    if isinstance(contract, dict):
        for key in contract:
            if key.lower() in ("status", "状态") and isinstance(contract[key], str):
                contract[key] = status
    result["output_contract"] = contract
    changes.append({"seq": len(changes) + 1, "action": "status", "target": "result.json",
                    "detail": "status=%s；audit_intro.py 尚需运行；未决项见 uncertainty" % status})
    return result


def outputs_map(outputs, draft_path, outdir):
    mapping = {output["name"]: output["path"] for output in outputs}
    mapping["draft.json"] = os.path.abspath(draft_path)
    mapping["result.json"] = os.path.abspath(os.path.join(outdir, "result.json"))
    return mapping


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render manuscript.md, evidence_map.md and result.json from draft.json")
    parser.add_argument("--draft", required=True, help="structured UTF-8 draft.json")
    parser.add_argument("--outdir", required=True, help="output directory, normally /app/output")
    parser.add_argument("--case", default="", help="/input/case.json, used for case_id and output_contract")
    parser.add_argument("--title", default="", help="optional manuscript title; otherwise draft.title/default")
    parser.add_argument("--inline-evidence", action="store_true", help="show contribution evidence locators in manuscript")
    parser.add_argument("--section-source", choices=("auto", "both", "prose"), default="auto",
                        help="auto: structured items take precedence; both: append prose; prose: prefer background/related-work prose")
    parser.add_argument("--allow-partial", action="store_true", help="write status=partial despite validation problems")
    args = parser.parse_args(argv)

    try:
        draft = read_json(args.draft, "draft.json")
        if not isinstance(draft, dict):
            raise DraftError(["draft.json 顶层必须是对象"])
    except DraftError as exc:
        print("ERROR: " + "; ".join(exc.problems), file=sys.stderr)
        return 2

    case = {}
    if args.case:
        try:
            loaded_case = read_json(args.case, "case.json")
            if not isinstance(loaded_case, dict):
                raise DraftError(["case.json 顶层必须是对象"])
            case = loaded_case
        except DraftError as exc:
            print("ERROR: " + "; ".join(exc.problems), file=sys.stderr)
            return 2

    data, warnings, problems = validate(draft)
    expected = txt(case.get("case_id") or case.get("id") or case.get("caseId"))
    if expected and txt(draft.get("case_id")) and expected != txt(draft.get("case_id")):
        problems.append("draft.case_id 与 case.json 不一致")
    if problems and not args.allow_partial:
        print("ERROR: draft.json 未通过校验，未写出任何文件：", file=sys.stderr)
        for problem in problems:
            print("  - " + problem, file=sys.stderr)
        print("确属材料不足时，使用 --allow-partial 保留标为 partial 的诚实草稿。", file=sys.stderr)
        return 2

    case_id = expected or txt(draft.get("case_id")) or "unknown"
    lang = norm_language(draft.get("language"))
    data["inline_evidence"] = args.inline_evidence
    title = args.title or txt(draft.get("title")) or HEADINGS[lang]["title"]
    manuscript = render_manuscript(data, lang, title, case_id, args.section_source)

    if args.section_source == "auto":
        for sec in SECTIONS:
            structured = data["claims_by_section"][sec]
            structured = structured or (sec == "research_gap" and data["gaps"])
            structured = structured or (sec == "contributions" and data["contributions"])
            if data["sections"][sec] and structured:
                warnings.append("sections.%s 未进入正文；如需保留该文本，使用 --section-source both" % sec)

    evidence_map = render_evidence_map(data, lang, problems, warnings)
    os.makedirs(args.outdir, exist_ok=True)
    rendered = []

    def write_output(name, content, detail):
        path = os.path.abspath(os.path.join(args.outdir, name))
        previous = ""
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8-sig") as handle:
                    previous = handle.read()
            except (OSError, UnicodeError):
                previous = ""
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        if previous and previous != content:
            detail += "；覆盖旧文件 sha256:%s→%s" % (digest(previous), digest(content))
        rendered.append({"name": name, "path": path, "detail": detail})

    write_output("manuscript.md", manuscript, "四部分；%d 论断/%d 空白/%d 贡献/%d 引用" % (
        len(data["claims"]), len(data["gaps"]), len(data["contributions"]), len(data["refs"])))
    write_output("evidence_map.md", evidence_map, "claim→citation/source、gap→derivation、contribution→evidence")

    prior = {}
    result_path = os.path.join(args.outdir, "result.json")
    if os.path.isfile(result_path):
        try:
            loaded_prior = read_json(result_path, "既有 result.json")
            if isinstance(loaded_prior, dict):
                prior = loaded_prior
        except DraftError as exc:
            warnings.append("既有 result.json 无法复用：" + "; ".join(exc.problems))

    degrade = bool(problems)
    degrade = degrade or any((txt(ref.get("status")).lower() or "unchecked") in UNVERIFIED_STATUSES
                             for ref in data["refs"])
    degrade = degrade or any(txt(claim.get("status")) in ("material_insufficient", "conflicting")
                             for claim in data["claims"])
    degrade = degrade or any(any(word in txt(item.get("text")) for word in SUPERLATIVES)
                             for item in data["contributions"])
    degrade = degrade or any(("未进入正文" in warning or "直接引用" in warning) for warning in warnings)
    status = "partial" if degrade else "ok"
    result = build_result(draft, args.draft, case, data, status, warnings, problems, rendered, prior, args.outdir)
    with open(result_path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print(json.dumps({"status": result["status"], "case_id": result["case_id"],
                      "outputs": ["manuscript.md", "evidence_map.md", "result.json"],
                      "unresolved": problems, "warnings": warnings}, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
