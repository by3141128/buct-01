#!/usr/bin/env python3
"""Apply an edit instruction list to an existing deck and keep a per-slide change log.

Usage:
  python edit_deck.py --deck /input/starting_deck.pptx --spec /app/work/edit_spec.json \
      --out /app/output/deck.pptx --case /input/case.json --template /input/template.pptx \
      --log /app/output/edit_log.json --evidence /app/output/evidence_map.json --result /app/output/result.json

edit_spec.json: {"ops": [ {"op": "...", "slide": n, ...}, ... ], "constraints": {"max_slides": n}}
Slides are numbered from 1 in the deck as it is when the operation runs.
Slides that no operation touches are left exactly as they are.
"""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deck import drop_existing_slides, find_template, fit_picture, load_json, pick_layouts, write_json  # noqa: E402

R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def iter_shapes(shapes):
    for sh in shapes:
        if sh.shape_type == 6:  # group
            yield from iter_shapes(sh.shapes)
        else:
            yield sh


def text_frames(slide):
    for sh in iter_shapes(slide.shapes):
        if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            yield sh.text_frame
        if getattr(sh, "has_table", False) and sh.has_table:
            for row in sh.table.rows:
                for cell in row.cells:
                    yield cell.text_frame


def replace_text(slide, find, replace):
    n = 0
    for tf in text_frames(slide):
        for p in tf.paragraphs:
            for r in p.runs:
                if find in r.text:
                    r.text = r.text.replace(find, replace)
                    n += 1
    return n


def body_placeholder(slide):
    from pptx.enum.shapes import PP_PLACEHOLDER
    for ph in slide.placeholders:
        if ph.placeholder_format.type in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT):
            return ph
    return None


def set_lines(slide, lines):
    body = body_placeholder(slide)
    if body is None:
        return False
    tf = body.text_frame
    tf.clear()
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = str(line)
    return True


def add_slide(prs, template, item, position):
    from pptx.enum.shapes import PP_PLACEHOLDER
    from pptx.util import Emu, Pt
    title_layout, content_layout = pick_layouts(prs)
    layout = content_layout or title_layout or prs.slide_layouts[6]
    s = prs.slides.add_slide(layout)
    info = {p.placeholder_format.type: p.placeholder_format.idx for p in s.placeholders}
    t_idx = info.get(PP_PLACEHOLDER.TITLE, info.get(PP_PLACEHOLDER.CENTER_TITLE))
    if t_idx is not None:
        s.placeholders[t_idx].text_frame.text = item.get("title", "")
    body = body_placeholder(s)
    if body is not None:
        W, H = prs.slide_width, prs.slide_height
        body.width, body.height = Emu(int(W * (0.46 if item.get("figures") else 0.88))), Emu(int(H * 0.68))
        tf = body.text_frame
        tf.word_wrap = True
        lines = ([item["claim"]] if item.get("claim") else []) + list(item.get("bullets") or [])
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = str(line)
            if i == 0 and item.get("claim"):
                p.font.italic = True
    figs = [f for f in (item.get("figures") or []) if isinstance(f, dict) and f.get("image") and os.path.isfile(f["image"])]
    for j, fg in enumerate(figs[:2]):
        W, H = prs.slide_width, prs.slide_height
        each = int(W * 0.44) // len(figs[:2])
        left = int(W * 0.52) + j * each
        try:
            fit_picture(s, fg["image"], (left, int(H * 0.2), each, int(H * 0.5)), prs)
        except Exception:
            continue
        cap = " ".join(x for x in [fg.get("caption", ""), fg.get("source", "")] if x)
        if cap:
            box = s.shapes.add_textbox(Emu(left), Emu(int(H * 0.2) + int(H * 0.5)), Emu(each), Emu(int(H * 0.16)))
            box.text_frame.word_wrap = True
            box.text_frame.paragraphs[0].text = cap
            box.text_frame.paragraphs[0].font.size = Pt(11)
    if item.get("notes"):
        s.notes_slide.notes_text_frame.text = item["notes"]
    # move to the requested position (0-based index in the slide id list)
    lst = prs.slides._sldIdLst
    new = list(lst)[-1]
    lst.remove(new)
    lst.insert(max(0, min(position, len(list(lst)))), new)
    return s


def delete_slide(prs, n):
    lst = prs.slides._sldIdLst
    sld = list(lst)[n - 1]
    prs.part.drop_rel(sld.get(R_NS))
    lst.remove(sld)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deck", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--template", default="")
    ap.add_argument("--log", default="")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--result", default="")
    a = ap.parse_args()

    from pptx import Presentation

    case = load_json(a.case) if a.case and os.path.isfile(a.case) else {}
    case_id = str(case.get("case_id") or case.get("id") or "")
    spec = load_json(a.spec)
    prs = Presentation(a.deck)
    before = len(prs.slides)
    before_titles = [s.shapes.title.text_frame.text if s.shapes.title is not None else "" for s in prs.slides]
    untouched = set(range(1, before + 1))
    log = []
    if a.template and os.path.isfile(a.template):
        tpl = Presentation(a.template)
        if (tpl.slide_width, tpl.slide_height) != (prs.slide_width, prs.slide_height):
            log.append({"op": "warn", "detail": "deck slide size %s differs from template %s; run apply_template.py first if the case requires the template" % (
                (prs.slide_width, prs.slide_height), (tpl.slide_width, tpl.slide_height))})

    for op in spec.get("ops", []):
        kind = op.get("op", "")
        n = int(op.get("slide", 0) or 0)
        entry = {"op": kind, "slide": n or None, "applied": False}
        try:
            if kind == "replace_text":
                entry["replacements"] = replace_text(prs.slides[n - 1], op["find"], op.get("replace", ""))
                entry["applied"] = entry["replacements"] > 0
                if not entry["applied"]:
                    entry["detail"] = "text not found on slide"
            elif kind == "set_title":
                prs.slides[n - 1].shapes.title.text_frame.text = op["text"]
                entry["applied"] = True
            elif kind == "set_body":
                entry["applied"] = set_lines(prs.slides[n - 1], op.get("lines", []))
            elif kind == "insert_figure":
                s = prs.slides[n - 1]
                W, H = prs.slide_width, prs.slide_height
                body = body_placeholder(s)
                if body is not None:
                    body.width = int(W * 0.46)
                fit_picture(s, op["image"], (int(W * 0.52), int(H * 0.2), int(W * 0.44), int(H * 0.5)), prs)
                entry["applied"] = True
            elif kind == "add_slide":
                add_slide(prs, a.template, op, int(op.get("position", len(prs.slides))))
                entry["applied"] = True
                entry["new_slide"] = int(op.get("position", len(prs.slides) - 1)) + 1
            elif kind == "delete_slide":
                delete_slide(prs, n)
                entry["applied"] = True
            elif kind == "reorder":
                lst = prs.slides._sldIdLst
                ids = list(lst)
                order = [int(x) for x in op["order"]]
                if sorted(order) == list(range(1, len(ids) + 1)):
                    for el in ids:
                        lst.remove(el)
                    for i in order:
                        lst.append(ids[i - 1])
                    entry["applied"] = True
            else:
                entry["detail"] = "unknown op"
        except Exception as e:
            entry["detail"] = str(e)[:160]
        if n and kind != "add_slide":
            untouched.discard(n)
        log.append(entry)

    limit = (spec.get("constraints") or {}).get("max_slides")
    if limit and len(prs.slides) > int(limit):
        log.append({"op": "warn", "detail": "deck has %d slides, limit is %s; delete or merge slides" % (len(prs.slides), limit)})

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    prs.save(a.out)
    after_titles = [s.shapes.title.text_frame.text if s.shapes.title is not None else "" for s in prs.slides]
    record = {
        "case_id": case_id,
        "source_deck": os.path.basename(a.deck),
        "output_deck": os.path.basename(a.out),
        "slides_before": before,
        "slides_after": len(prs.slides),
        "slides_before_titles": before_titles,
        "slides_after_titles": after_titles,
        "ops": log,
        "ops_applied": sum(1 for e in log if e.get("applied")),
        "ops_failed": [e for e in log if e.get("applied") is False],
        "changed_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if a.log:
        write_json(a.log, record)

    # evidence map: new/edited slides carry the evidence given in the spec; others keep what the case provided
    ev_by_title = {}
    for op in spec.get("ops", []):
        if op.get("evidence") and op.get("title"):
            ev_by_title[op["title"]] = op["evidence"]
    prior = {}
    if a.evidence and os.path.isfile(a.evidence):
        try:
            for e in load_json(a.evidence).get("slides", []):
                prior[e.get("title")] = e.get("evidence")
        except Exception:
            prior = {}
    slides = []
    for i, t in enumerate(after_titles, 1):
        ev = ev_by_title.get(t) or prior.get(t) or []
        slides.append({"slide": i, "index": i, "title": t, "evidence": ev})
    unresolved = [s["slide"] for s in slides if not s["evidence"]]
    if a.evidence:
        write_json(a.evidence, {"case_id": case_id, "source": os.path.basename(a.deck), "slides": slides,
                                "summary": {"slide_count": len(slides), "slides_with_evidence": len(slides) - len(unresolved),
                                            "slides_without_evidence": unresolved}})
    if a.result:
        result = load_json(a.result) if os.path.isfile(a.result) else {}
        result.setdefault("uncertainty", [])
        for e in log:
            if e.get("op") == "warn":
                result["uncertainty"] = list(result["uncertainty"]) + [e.get("detail", "")]
        if unresolved:
            result["uncertainty"] = list(result["uncertainty"]) + ["第 %s 页没有证据定位" % unresolved]
        result.update({"case_id": case_id, "deck": os.path.basename(a.out), "slides": len(slides),
                       "edit_log": os.path.basename(a.log) if a.log else None,
                       "evidence_map": os.path.basename(a.evidence) if a.evidence else None,
                       "change_records": list(result.get("change_records") or []) + [
                           {"at": record["changed_at"], "change": "applied %d edit operations" % len(log)}]})
        write_json(a.result, result)
    print(json.dumps({"slides_before": before, "slides_after": len(prs.slides),
                      "ops_applied": record["ops_applied"], "ops_failed": len(record["ops_failed"]),
                      "slides_without_evidence": unresolved}, ensure_ascii=False))


if __name__ == "__main__":
    main()
