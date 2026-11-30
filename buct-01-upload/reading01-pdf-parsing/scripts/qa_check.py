#!/usr/bin/env python3
"""qa_check.py - per-question coverage and evidence audit for a parsed PDF case.

Reads case.json (questions / tasks / output_contract), answer.md and blocks.jsonl,
then reports for every case question or required output field:
  ok | partial | missing | unable_to_judge
plus whether the answer carries a pNN-bNNN citation that really exists in
blocks.jsonl, and whether the cited block is topically related to the question.

No network. No answer is generated: the script only checks what is already in
answer.md / result.json and never fills a gap with guessed content.

Outputs (in --outdir):
  qa_report.json            machine-readable audit
  questions_checklist.md    human checklist of the case questions (write answers against it)
  result.json               merged, keeping case_id/status/sources/uncertainty/change_records
"""
import argparse
import datetime
import json
import os
import re
import sys

REF_RE = re.compile(r"p\d{2}-b\d{3}")
ASCII_RE = re.compile(r"[a-z0-9][a-z0-9._%+-]{1,}")

QUESTION_KEYS = (
    "questions", "question_list", "questionnaire", "tasks", "subtasks", "items",
    "queries", "prompts", "qa", "qa_pairs", "qa_list", "evaluation_questions",
    "reading_questions", "answer_questions", "required_questions",
)
CONTRACT_KEYS = (
    "output_contract", "outputs", "required_outputs", "deliverables",
    "fields", "required_fields", "answer_fields", "expected_outputs",
)
CONTAINER_KEYS = ("case", "spec", "input", "payload", "data", "task")
STATUS_RANK = {"ok": 0, "partial": 1, "unable_to_judge": 2, "failed": 3}


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def load_json(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        return json.load(f)


def dump_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def clean(s):
    s = re.sub(r"\s+", " ", str(s)).strip()
    s = re.sub(r"^[\-\*\u2022>\s]+", "", s)
    s = re.sub(r"^\d{1,2}[.)\u3001]\s*", "", s)
    return s.strip()


def case_id_of(case):
    if not isinstance(case, dict):
        return "unknown"
    for k in ("case_id", "caseId", "id", "case", "slug"):
        v = case.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return "unknown"


def pick(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return clean(v)
        if isinstance(v, (int, float)):
            return str(v)
    return ""


def norm_text(s):
    return re.sub(r"[\s\u3000]+", "", s.lower())


CJK_STOP = set("\u7684\u4e86\u662f\u5728\u548c\u4e0e\u53ca\u6216\u6709\u65e0\u4e3a\u5bf9\u4e2d\u4e0a\u4e0b\u8bf7\u5417\u5462\u4ec0\u4e48\u591a\u5c11\u5982\u4f55\u54ea\u4e9b\u5426"
               "\u628a\u88ab\u5c06\u5c31\u90fd\u4e5f\u5f88\u66f4\u6700\u53ef")
EN_STOP = set("what which who whom whose when where why how is are was were be been being "
              "the a an of in on at to for from by with and or not do does did this that "
              "these those it its as than then there their please give list describe explain "
              "state report according paper study".split())


def cjk_chars(s):
    return set(re.sub(r"[^\u4e00-\u9fff]", "", s)) - CJK_STOP


def cjk_bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fff]", "", s)
    if len(s) < 2:
        return set(s)
    return set(s[i:i + 2] for i in range(len(s) - 1))


def tokens(s):
    s = s.lower()
    words = set(ASCII_RE.findall(s)) - EN_STOP
    return words, cjk_chars(s), cjk_bigrams(s)


def overlap(question, text):
    """Best of ASCII-word, CJK-character and CJK-bigram coverage (0..1).

    CJK characters dominate because word segmentation is unavailable in the
    standard library; bigrams guard against accidental single-character hits.
    """
    qa, qc, qb = tokens(question)
    ta, tc, tb = tokens(text)
    parts = []
    if qa:
        parts.append(len(qa & ta) / float(len(qa)))
    if qc:
        parts.append(len(qc & tc) / float(len(qc)))
    if qb:
        parts.append(0.8 * len(qb & tb) / float(len(qb)))
    return max(parts) if parts else 0.0


LIMITATION_RE = re.compile(
    r"missing|not\s+reported|not\s+available|no\s+data|n/?a\b|\u672a\u62a5\u544a|\u672a\u7ed9\u51fa|"
    r"\u672a\u63d0\u53ca|\u672a\u8bf4\u660e|\u65e0\u6cd5\u5224\u65ad|\u4e0d\u80fd\u786e\u5b9a|\u65e0\u6cd5\u786e\u5b9a|\u672a\u7ed9\u51fa\u6570\u503c",
    re.I)


# ---------------------------------------------------------------- item harvest
def split_question_string(s):
    s = str(s).strip()
    if not s:
        return []
    lines = [clean(x) for x in re.split(r"\r?\n", s) if clean(x)]
    if len(lines) > 1:
        q_marks = sum(1 for x in lines if x.endswith(("?", "\uff1f")))
        if q_marks >= max(2, len(lines) // 2):
            return lines
    parts = [clean(p) for p in re.split(r"(?:^|\s)\d{1,2}[.)\u3001]\s*", s) if clean(p)]
    if len(parts) > 1:
        return parts
    return [clean(s)]


def item_from(obj, kind, source):
    if isinstance(obj, str):
        return {"id": "", "text": clean(obj), "kind": kind, "source": source}
    if not isinstance(obj, dict):
        return None
    qid = pick(obj, ("id", "qid", "question_id", "questionId", "key", "name",
                     "label", "field", "slug"))
    text = pick(obj, ("question", "text", "prompt", "q", "description", "desc",
                      "task", "requirement", "instruction", "content", "title"))
    if not text:
        for v in obj.values():
            if isinstance(v, str) and v.strip():
                text = clean(v)
                break
    if not text:
        return None
    return {"id": qid, "text": text, "kind": kind, "source": source}


def parse_questions(value, source, out):
    if value is None:
        return
    if isinstance(value, str):
        for piece in split_question_string(value):
            out.append({"id": "", "text": piece, "kind": "question", "source": source})
        return
    if isinstance(value, dict):
        looks_single = any(isinstance(value.get(k), str) and value.get(k, "").strip()
                           for k in ("question", "text", "prompt", "q"))
        if looks_single:
            it = item_from(value, "question", source)
            if it:
                out.append(it)
            return
        for k, v in value.items():
            if isinstance(v, str):
                out.append({"id": str(k), "text": clean(v), "kind": "question", "source": source})
            elif isinstance(v, dict):
                it = item_from(v, "question", source + "." + str(k))
                if it:
                    if not it["id"]:
                        it["id"] = str(k)
                    out.append(it)
            elif isinstance(v, list):
                parse_questions(v, source + "." + str(k), out)
        return
    if isinstance(value, list):
        for v in value:
            parse_questions(v, source, out)


def parse_contract(value, source, out):
    """One audit row per required output field; text is the field description."""
    if value is None:
        return
    if isinstance(value, str):
        for line in re.split(r"[\r\n;\uff1b]+", value):
            line = clean(line)
            if not line:
                continue
            m = re.match(r"^([A-Za-z_][\w.\-]*)\s*[:\uff1a]\s*(.*)$", line)
            if m:
                out.append({"id": m.group(1), "text": clean(m.group(2)), "kind": "field", "source": source})
            elif re.match(r"^[A-Za-z_][\w.\-]*$", line):
                out.append({"id": line, "text": "", "kind": "field", "source": source})
            else:
                out.append({"id": "", "text": line, "kind": "field", "source": source})
        return
    if isinstance(value, dict):
        for k, v in value.items():
            text = ""
            if isinstance(v, str):
                text = clean(v)
            elif isinstance(v, dict):
                text = pick(v, ("description", "desc", "question", "text", "requirement"))
            elif isinstance(v, list):
                text = " ".join(clean(x) for x in v if isinstance(x, (str, int)))
            out.append({"id": str(k), "text": text, "kind": "field", "source": source})
        return
    if isinstance(value, list):
        for v in value:
            if isinstance(v, str):
                s = clean(v)
                m = re.match(r"^([A-Za-z_][\w.\-]*)\s*[:\uff1a]\s*(.*)$", s)
                if m:
                    out.append({"id": m.group(1), "text": clean(m.group(2)), "kind": "field", "source": source})
                elif re.match(r"^[A-Za-z_][\w.\-]*$", s):
                    out.append({"id": s, "text": "", "kind": "field", "source": source})
                else:
                    out.append({"id": "", "text": s, "kind": "field", "source": source})
            elif isinstance(v, dict):
                it = item_from(v, "field", source)
                if it:
                    out.append(it)


def fallback_items(case, task_path):
    """Last resort when case.json has no structured questions: pull numbered or
    question-marked lines out of the prompt text. Always flagged for review."""
    chunks = []
    if isinstance(case, dict):
        for k in ("question", "prompt", "instruction", "task", "requirement", "description"):
            v = case.get(k)
            if isinstance(v, str) and v.strip():
                chunks.append(v)
    if task_path and os.path.exists(task_path):
        try:
            chunks.append(read_text(task_path))
        except OSError:
            pass
    cand = []
    for chunk in chunks:
        for line in re.split(r"\r?\n", chunk):
            s = clean(line)
            if not 6 <= len(s) <= 300:
                continue
            numbered = re.match(r"^\d{1,2}[.)\u3001]", line.strip())
            asks = s.endswith(("?", "\uff1f"))
            if numbered or asks:
                cand.append(s)
    cand = list(dict.fromkeys(cand))[:20]
    return [{"id": "h%02d" % i, "text": t, "kind": "question",
             "source": "heuristic_prompt_text", "heuristic": True}
            for i, t in enumerate(cand, 1)]


def collect_items(case):
    out, containers = [], []
    if isinstance(case, dict):
        containers.append((case, ""))
        for k in CONTAINER_KEYS:
            v = case.get(k)
            if isinstance(v, dict):
                containers.append((v, k + "."))
    for cont, prefix in containers:
        for key in QUESTION_KEYS:
            if key in cont:
                parse_questions(cont[key], prefix + key, out)
        for key in CONTRACT_KEYS:
            if key in cont:
                parse_contract(cont[key], prefix + key, out)

    seen, items = set(), []
    for it in out:
        if not it["text"] and not it["id"]:
            continue
        sig = (it["kind"], norm_text(it["text"])[:240], it["id"])
        if sig in seen:
            continue
        seen.add(sig)
        items.append(it)
    used = set()
    for i, it in enumerate(items, 1):
        qid = it["id"].strip()
        if not qid or qid in used:
            qid = "q%02d" % i
        used.add(qid)
        it["id"] = qid
    return items


# ---------------------------------------------------------------- answer audit
def aliases(item):
    qid = item["id"]
    out = [qid]
    m = re.match(r"^(?:q|question|\u95ee\u9898|\u984c|\u9898)[-_ ]?0*(\d+)$", qid, re.I)
    if m:
        n = int(m.group(1))
        out += ["q%d" % n, "q%02d" % n, "question %d" % n, "\u95ee\u9898%d" % n,
                "\u95ee\u9898 %d" % n, "\u7b2c%d\u9898" % n]
    return list(dict.fromkeys(out))


def find_anchor(answer, item):
    best = None
    for al in aliases(item):
        esc = re.escape(al)
        head = re.compile(r"(?im)^[ \t>#*\-]{0,12}\[?%s\]?(?=[\s.\u3001:\uff1a)\uff09\-]|$)" % esc)
        m = head.search(answer)
        if m and (best is None or m.start() < best):
            best = m.start()
    if best is not None:
        return best
    for al in aliases(item):
        esc = re.escape(al)
        if re.match(r"^[\x00-\x7f]+$", al):
            pat = re.compile(r"(?i)(?<![a-z0-9])%s(?![a-z0-9])" % esc)
        else:
            pat = re.compile(esc)
        m = pat.search(answer)
        if m and (best is None or m.start() < best):
            best = m.start()
    return best


def segment_for(answer, qid, anchors):
    start = anchors.get(qid)
    if start is None:
        return ""
    later = [p for other, p in anchors.items() if p > start and other != qid]
    return answer[start:(min(later) if later else len(answer))]


def block_index(blocks_path):
    ids, roles, texts, malformed = {}, {}, {}, []
    if not os.path.exists(blocks_path):
        return ids, roles, texts, malformed
    with open(blocks_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                b = json.loads(line)
            except ValueError:
                malformed.append(line[:60])
                continue
            if not isinstance(b, dict):
                malformed.append(line[:60])
                continue
            bid = str(b.get("id", ""))
            if not REF_RE.fullmatch(bid):
                malformed.append(bid or "<no-id>")
                continue
            ids[bid] = True
            roles[bid] = str(b.get("role", ""))
            texts[bid] = str(b.get("text", ""))
    return ids, roles, texts, malformed


def audit_question(item, answer, seg, ids, roles, texts):
    qid = item["id"]
    notes, warnings = [], []
    text = item["text"]

    score = overlap(text, answer) if text else 0.0
    mentioned = False
    for al in aliases(item):
        if re.match(r"^[\x00-\x7f]+$", al):
            hit = re.search(r"(?i)(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(al), answer)
        else:
            hit = al in answer
        if hit:
            mentioned = True
            break

    if score >= 0.6 or (mentioned and score >= 0.4):
        coverage = "covered"
    elif score >= 0.3:
        coverage = "partial"
    else:
        coverage = "missing"

    explicit = bool(LIMITATION_RE.search(seg or "")) and (coverage != "missing" or mentioned)

    refs = list(dict.fromkeys(REF_RE.findall(seg or "")))
    valid = [r for r in refs if r in ids]
    bad = [r for r in refs if r not in ids]

    if not seg:
        # No per-question section: only accept a cited block that is topically
        # close to this question; otherwise the attribution stays unverified.
        cited = list(dict.fromkeys(REF_RE.findall(answer)))
        close = [r for r in cited if r in texts and overlap(text, texts[r]) >= 0.25]
        if close:
            valid = close
            refs = close
            notes.append("\u672a\u627e\u5230\u8be5\u9898\u5c0f\u8282\u6807\u9898\uff0c\u6309\u5168\u7bc7\u76f8\u5173\u5f15\u7528\u5224\u5b9a\uff1b\u5efa\u8bae\u6539\u4e3a\u9010\u9898\u5c0f\u8282")
        else:
            notes.append("\u672a\u627e\u5230\u8be5\u9898\u5c0f\u8282\u6807\u9898\uff0c\u65e0\u6cd5\u628a\u5f15\u7528\u5f52\u5230\u672c\u9898")

    for r in valid:
        if roles.get(r) in ("header", "footer"):
            warnings.append("%s \u6307\u5411\u9875\u7709/\u9875\u811a\u5757\uff0c\u4e0d\u80fd\u4f5c\u4e3a\u6b63\u6587\u8bc1\u636e" % r)
        if text and overlap(text, texts.get(r, "")) < 0.12:
            warnings.append("%s \u6587\u672c\u4e0e\u672c\u9898\u5173\u952e\u8bcd\u91cd\u5408\u5ea6\u4f4e\uff0c\u8bf7\u4eba\u5de5\u786e\u8ba4\u5f15\u7528\u662f\u5426\u5bf9\u9898" % r)
    if bad:
        notes.append("\u5f15\u7528\u4e0d\u5b58\u5728\u4e8e blocks.jsonl: " + ", ".join(bad))

    if coverage == "missing" and not explicit:
        if len(text) > 80 and not seg:
            status = "unable_to_judge"
            notes.append("\u9898\u9762\u8f83\u957f\u4e14\u672a\u627e\u5230\u5bf9\u5e94\u5c0f\u8282\uff0c\u9700\u4eba\u5de5\u786e\u8ba4")
        else:
            status = "missing"
    elif bad:
        status = "partial"
    elif explicit:
        status = "ok"
        if not valid:
            notes.append("\u5df2\u660e\u786e\u6807\u6ce8\u672a\u62a5\u544a/\u65e0\u6cd5\u5224\u65ad\uff0c\u6309\u8981\u6c42\u4e0d\u9700\u865a\u6784\u6570\u503c")
    elif not valid:
        status = "partial"
        notes.append("\u7f3a\u5c11\u53ef\u6838\u9a8c\u7684 pNN-bNNN \u5f15\u7528")
    elif coverage == "partial":
        status = "partial"
    else:
        status = "ok"

    return {"id": qid, "kind": "question", "question": text, "status": status,
            "coverage": coverage, "evidence": valid, "bad_references": bad,
            "notes": notes, "warnings": warnings}


def field_rows(items, result, result_exists=True):
    rows = []
    for it in items:
        if it["kind"] != "field":
            continue
        key = it["id"]
        val = result.get(key)
        ok = val not in (None, "", [], {})
        if ok:
            status, note = "ok", ""
        elif result_exists:
            status, note = "missing", "result.json \u7f3a\u5c11\u5b57\u6bb5 %s \u6216\u503c\u4e3a\u7a7a" % key
        else:
            status, note = "unable_to_judge", "result.json \u5c1a\u672a\u751f\u6210\uff0c\u5b57\u6bb5 %s \u65e0\u6cd5\u6838\u5bf9" % key
        rows.append({"id": key, "kind": "field", "question": it["text"] or key,
                     "status": status,
                     "coverage": "covered" if ok else "missing",
                     "evidence": [], "bad_references": [],
                     "notes": [note] if note else [],
                     "warnings": []})
    return rows


def build_checklist(case_id, rows, items, answer_present):
    lines = ["# \u95ee\u9898\u6e05\u5355\u4e0e\u4f5c\u7b54\u81ea\u67e5", "",
             "- case_id: `%s`" % case_id,
             "- \u751f\u6210: qa_check.py\uff08\u4f9d\u636e case.json \u7684 questions/tasks/output_contract \u81ea\u52a8\u5217\u51fa\uff09",
             "- \u7ea6\u5b9a: \u6bcf\u9898\u5728 answer.md \u4e2d\u4ee5 `## <id>` \u5f00\u5934\u4f5c\u7b54\uff0c\u5e76\u7ed9\u51fa\u771f\u5b9e\u5757\u5f15\u7528 `[pNN-bNNN]`\u3002",
             ""]
    if not rows:
        lines += ["\u672a\u4ece case.json \u8bc6\u522b\u5230\u7ed3\u6784\u5316\u95ee\u9898\uff1b\u8bf7\u4eba\u5de5\u786e\u8ba4 task.md \u7684\u95ee\u9898\u6e05\u5355\u3002", ""]
        return "\n".join(lines)
    for r in rows:
        mark = "x" if r["status"] == "ok" else " "
        lines.append("- [%s] **%s** %s" % (mark, r["id"], r["question"]))
        if r["status"] != "ok":
            detail = "\uff1b".join(r["notes"]) if r["notes"] else ""
            lines.append("  - \u72b6\u6001: `%s`%s" % (r["status"], ("\uff1b" + detail) if detail else ""))
    if not answer_present:
        lines += ["", "> answer.md \u4e0d\u5b58\u5728\uff1a\u4ee5\u4e0a\u5168\u90e8\u4e3a\u5f85\u7b54\u3002"]
    lines.append("")
    return "\n".join(lines)


def as_list(v):
    if isinstance(v, list):
        return v
    if v in (None, "", {}):
        return []
    return [v]


def merge_result(outdir, cid, qa_status, rows, case_path):
    path = os.path.join(outdir, "result.json")
    result = {}
    if os.path.exists(path):
        try:
            result = load_json(path)
        except ValueError:
            result = {"status": "failed",
                      "uncertainty": ["result.json \u4e0d\u662f\u5408\u6cd5 JSON\uff0c\u5df2\u91cd\u5efa\u9aa8\u67b6"]}
    if not isinstance(result, dict):
        result = {}
    result.setdefault("case_id", cid)
    if str(result.get("case_id")) != cid:
        result["change_records"] = as_list(result.get("change_records"))
        result["change_records"].append(
            "qa_check: case_id \u7531 %r \u6821\u6b63\u4e3a %r" % (result.get("case_id"), cid))
        result["case_id"] = cid
    result["sources"] = as_list(result.get("sources"))
    result["uncertainty"] = as_list(result.get("uncertainty"))
    result["change_records"] = as_list(result.get("change_records"))
    art = result.get("artifacts")
    result["artifacts"] = art if isinstance(art, dict) else {}
    if not str(result.get("status", "")) in STATUS_RANK:
        result["status"] = "partial"

    if not result["sources"]:
        result["sources"].append({"path": os.path.abspath(case_path), "role": "case_input"})
    result["artifacts"]["qa_report"] = "qa_report.json"
    result["artifacts"]["questions_checklist"] = "questions_checklist.md"

    # Refresh QA notes only, so repeated runs stay idempotent.
    result["uncertainty"] = [u for u in result["uncertainty"] if not str(u).startswith("qa_check|")]
    result["change_records"] = [c for c in result["change_records"] if not str(c).startswith("qa_check|")]

    missing = [r["id"] for r in rows if r["status"] in ("missing", "needs_value")]
    partial = [r["id"] for r in rows if r["status"] == "partial"]
    unjudged = [r["id"] for r in rows if r["status"] == "unable_to_judge"]
    bad = sorted({b for r in rows for b in r.get("bad_references", [])})

    result["answer_questions"] = [{
        "id": r["id"], "question": r["question"], "status": r["status"],
        "evidence": r["evidence"], "note": "\uff1b".join(r["notes"]),
    } for r in rows if r["kind"] == "question"]
    result["answer_coverage"] = {
        "total": len(rows),
        "ok": sum(1 for r in rows if r["status"] == "ok"),
        "partial": len(partial),
        "missing": len(missing),
        "unable_to_judge": len(unjudged),
    }
    result["qa_report"] = "qa_report.json"

    if missing:
        result["uncertainty"].append("qa_check|\u672a\u8986\u76d6\u6216\u7f3a\u5c11\u5b57\u6bb5: " + ", ".join(missing))
    if partial:
        result["uncertainty"].append("qa_check|\u8bc1\u636e\u4e0d\u5b8c\u6574: " + ", ".join(partial))
    if unjudged:
        result["uncertainty"].append("qa_check|\u65e0\u6cd5\u81ea\u52a8\u5224\u65ad: " + ", ".join(unjudged))
    if bad:
        result["uncertainty"].append("qa_check|\u5f15\u7528\u65e0\u6cd5\u5728 blocks.jsonl \u89e3\u6790: " + ", ".join(bad))

    old = result.get("status", "partial")
    worst = max(STATUS_RANK.get(old, 1), STATUS_RANK.get(qa_status, 1))
    for k, v in STATUS_RANK.items():
        if v == worst:
            result["status"] = k
            break
    result["change_records"].append(
        "qa_check|\u8986\u76d6 %d/%d\uff1aok %d, partial %d, missing %d, unable %d\uff1b\u65e0\u6548\u5f15\u7528 %d"
        % (sum(1 for r in rows if r["status"] == "ok"), len(rows),
           sum(1 for r in rows if r["status"] == "ok"), len(partial), len(missing),
           len(unjudged), len(bad)))
    dump_json(path, result)
    return result


def ensure_failed_result(outdir, cid, err):
    path = os.path.join(outdir, "result.json")
    if os.path.exists(path):
        return
    dump_json(path, {
        "case_id": cid,
        "status": "failed",
        "sources": [],
        "uncertainty": ["qa_check|" + err],
        "change_records": ["qa_check|" + err],
    })


def main():
    ap = argparse.ArgumentParser(description="Per-question coverage and citation audit")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--outdir", default="/app/output")
    ap.add_argument("--answer", default="")
    ap.add_argument("--blocks", default="")
    a = ap.parse_args()

    os.makedirs(a.outdir, exist_ok=True)
    answer_path = a.answer or os.path.join(a.outdir, "answer.md")
    if not os.path.exists(answer_path) and not a.answer:
        alt = os.path.join(a.outdir, "answers.md")
        if os.path.exists(alt):
            answer_path = alt
    blocks_path = a.blocks or os.path.join(a.outdir, "blocks.jsonl")

    if not os.path.exists(a.case):
        err = "case file not found: %s" % a.case
        dump_json(os.path.join(a.outdir, "qa_report.json"),
                  {"case_id": "unknown", "status": "failed",
                   "error": err, "items": []})
        ensure_failed_result(a.outdir, "unknown", err)
        print(json.dumps({"status": "failed", "error": "case.json missing"}, ensure_ascii=False))
        return 2
    try:
        case = load_json(a.case)
    except ValueError as e:
        err = "case.json invalid JSON: %s" % e
        dump_json(os.path.join(a.outdir, "qa_report.json"),
                  {"case_id": "unknown", "status": "failed",
                   "error": err, "items": []})
        ensure_failed_result(a.outdir, "unknown", err)
        print(json.dumps({"status": "failed", "error": "case.json invalid"}, ensure_ascii=False))
        return 2

    cid = case_id_of(case)
    items = collect_items(case)
    heuristic = False
    if not items:
        items = fallback_items(case, a.task)
        heuristic = bool(items)
    answer = read_text(answer_path) if os.path.exists(answer_path) else ""
    ids, roles, texts, malformed = block_index(blocks_path)

    anchors = {}
    for it in items:
        if it["kind"] != "question":
            continue
        pos = find_anchor(answer, it)
        if pos is not None:
            anchors[it["id"]] = pos

    rows = []
    for it in items:
        if it["kind"] != "question":
            continue
        seg = segment_for(answer, it["id"], anchors) if answer else ""
        rows.append(audit_question(it, answer, seg, ids, roles, texts))

    result_exists = os.path.exists(os.path.join(a.outdir, "result.json"))
    result_pre = {}
    if result_exists:
        try:
            result_pre = load_json(os.path.join(a.outdir, "result.json"))
        except ValueError:
            result_pre = {}
    rows += field_rows(items, result_pre if isinstance(result_pre, dict) else {}, result_exists)
    rows.sort(key=lambda r: (r["kind"] != "question", r["id"]))

    bad_global = sorted({r for r in REF_RE.findall(answer) if r not in ids})
    counts = {"total": len(rows),
              "ok": sum(1 for r in rows if r["status"] == "ok"),
              "partial": sum(1 for r in rows if r["status"] == "partial"),
              "missing": sum(1 for r in rows if r["status"] in ("missing", "needs_value")),
              "unable_to_judge": sum(1 for r in rows if r["status"] == "unable_to_judge")}

    if not os.path.exists(answer_path):
        qa_status = "failed"
        note = "answer.md \u4e0d\u5b58\u5728\uff0c\u65e0\u6cd5\u6838\u5bf9\u4f5c\u7b54"
    elif not items:
        qa_status = "unable_to_judge"
        note = "case.json \u4e2d\u672a\u8bc6\u522b\u5230 questions/tasks/output_contract \u7ed3\u6784\uff0c\u8bf7\u4eba\u5de5\u786e\u8ba4\u95ee\u9898\u6e05\u5355"
    elif not os.path.exists(blocks_path):
        qa_status = "partial"
        note = "blocks.jsonl \u4e0d\u5b58\u5728\uff0c\u5f15\u7528\u65e0\u6cd5\u6838\u9a8c"
    elif counts["ok"] == 0 and counts["missing"] > 0:
        qa_status = "failed"
        note = "\u6ca1\u6709\u4efb\u4f55\u95ee\u9898/\u5b57\u6bb5\u8fbe\u5230\u53ef\u4ea4\u4ed8\u72b6\u6001"
    elif counts["ok"] == 0:
        qa_status = "unable_to_judge"
        note = "\u5168\u90e8\u9879\u76ee\u65e0\u6cd5\u81ea\u52a8\u5224\u65ad\uff0c\u8bf7\u4eba\u5de5\u6838\u5bf9"
    elif counts["ok"] < counts["total"] or bad_global or malformed or heuristic:
        qa_status = "partial"
        note = "\u5b58\u5728\u672a\u8986\u76d6\u95ee\u9898\u3001\u7f3a\u5931\u5f15\u7528\u6216\u65e0\u6548\u5757 ID"
        if heuristic:
            note += "\uff1b\u95ee\u9898\u6e05\u5355\u6765\u81ea\u81ea\u7136\u8bed\u8a00\u63d0\u793a\uff0c\u9700\u4eba\u5de5\u786e\u8ba4"
    else:
        qa_status = "ok"
        note = "\u5168\u90e8\u95ee\u9898\u6709\u4f5c\u7b54\u4e14\u5f15\u7528\u53ef\u89e3\u6790"

    merged = merge_result(a.outdir, cid, qa_status, rows, a.case)

    report = {
        "case_id": cid,
        "status": qa_status,
        "checked_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "answer_file": os.path.basename(answer_path),
        "blocks_file": os.path.basename(blocks_path),
        "block_count": len(ids),
        "malformed_block_ids": malformed[:20],
        "counts": counts,
        "items": rows,
        "invalid_references": bad_global,
        "heuristic_items": heuristic,
        "warnings": [w for r in rows for w in r.get("warnings", [])],
        "note": note,
        "sources": merged.get("sources", []),
        "uncertainty": merged.get("uncertainty", []),
        "change_records": merged.get("change_records", []),
    }
    dump_json(os.path.join(a.outdir, "qa_report.json"), report)
    with open(os.path.join(a.outdir, "questions_checklist.md"), "w", encoding="utf-8") as f:
        f.write(build_checklist(cid, rows, items, bool(answer)))

    print(json.dumps({"case_id": cid, "status": qa_status, "counts": counts,
                      "invalid_references": len(bad_global), "note": note,
                      "result_status": merged.get("status")}, ensure_ascii=True))
    return 0 if qa_status != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
