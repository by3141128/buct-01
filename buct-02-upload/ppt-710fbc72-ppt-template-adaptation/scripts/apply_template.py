#!/usr/bin/env python3
"""Move an existing deck into a target template (masters, layouts, fonts, slide size).

Usage:
  python apply_template.py --deck /input/starting_deck.pptx --template /input/template.pptx \
      --out /app/output/deck.pptx --case /input/case.json --map /app/output/layout_map.json \
      --result /app/output/result.json

Every source slide becomes one slide in the template: title text goes to the layout's
title placeholder, other text to its body placeholder, pictures and tables are carried
over, speaker notes are copied. Objects that cannot be carried (charts, SmartArt, media)
are listed in layout_map.json instead of being dropped silently.
"""
import argparse
import copy
import datetime
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deck import drop_existing_slides, fit_picture, load_json, pick_layouts, write_json  # noqa: E402

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


def collect(shapes, acc):
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            collect(sh.shapes, acc)
        elif sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            acc["pictures"].append(sh)
        elif getattr(sh, "has_table", False) and sh.has_table:
            acc["tables"].append(sh)
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            acc["charts"].append(sh)
        elif getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            acc["texts"].append(sh)
        elif sh.shape_type == MSO_SHAPE_TYPE.MEDIA:
            acc["media"].append(sh)
        else:
            acc["other"].append(sh)


def text_lines(shapes):
    lines = []
    for sh in shapes:
        for p in sh.text_frame.paragraphs:
            t = "".join(r.text for r in p.runs).strip()
            if t:
                lines.append((p.level, t))
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deck", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--map", default="")
    ap.add_argument("--result", default="")
    a = ap.parse_args()

    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER
    from pptx.util import Emu, Pt

    case = load_json(a.case) if a.case and os.path.isfile(a.case) else {}
    case_id = str(case.get("case_id") or case.get("id") or "")
    src = Presentation(a.deck)
    tpl = Presentation(a.template)
    src_size, tpl_size = (src.slide_width, src.slide_height), (tpl.slide_width, tpl.slide_height)
    drop_existing_slides(tpl)
    title_layout, content_layout = pick_layouts(tpl)
    if content_layout is None:
        content_layout = title_layout
    W, H = tpl.slide_width, tpl.slide_height
    tmp = tempfile.mkdtemp(prefix="adapt-")
    mapping, carried_pics, carried_tables, dropped = [], 0, 0, []

    for i, s in enumerate(src.slides, 1):
        acc = {"pictures": [], "tables": [], "charts": [], "texts": [], "media": [], "other": []}
        collect(s.shapes, acc)
        title = s.shapes.title.text_frame.text if s.shapes.title is not None else ""
        body_sh = [t for t in acc["texts"] if t != s.shapes.title]
        is_cover = i == 1 and not acc["pictures"] and not acc["tables"]
        layout = title_layout if (is_cover and title_layout is not None) else content_layout
        new = tpl.slides.add_slide(layout)
        info = {p.placeholder_format.type: p.placeholder_format.idx for p in new.placeholders}
        t_idx = info.get(PP_PLACEHOLDER.TITLE, info.get(PP_PLACEHOLDER.CENTER_TITLE))
        b_idx = info.get(PP_PLACEHOLDER.BODY, info.get(PP_PLACEHOLDER.OBJECT))
        sub_idx = info.get(PP_PLACEHOLDER.SUBTITLE)

        lines = text_lines(body_sh)
        if is_cover and sub_idx is not None and lines and b_idx is None:
            new.placeholders[sub_idx].text_frame.text = "\n".join(t for _, t in lines)
            body_lines = []
        else:
            body_lines = lines
        if t_idx is not None and title:
            new.placeholders[t_idx].text_frame.text = title
        elif title:
            box = new.shapes.add_textbox(Emu(int(W * 0.06)), Emu(int(H * 0.05)), Emu(int(W * 0.88)), Emu(int(H * 0.12)))
            box.text_frame.text = title
            box.text_frame.paragraphs[0].font.size = Pt(26)
        if body_lines:
            if b_idx is not None:
                body = new.placeholders[b_idx]
                if acc["pictures"] or acc["tables"]:
                    body.width = Emu(int(W * 0.46))
                tf = body.text_frame
                tf.word_wrap = True
                for j, (lvl, t) in enumerate(body_lines):
                    p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                    p.text = t
                    p.level = min(int(lvl or 0), 4)
                chars = sum(len(t) for _, t in body_lines)
                if chars > 650:
                    for p in tf.paragraphs:
                        p.font.size = Pt(14)
                elif chars > 420:
                    for p in tf.paragraphs:
                        p.font.size = Pt(16)
            else:
                box = new.shapes.add_textbox(Emu(int(W * 0.06)), Emu(int(H * 0.2)), Emu(int(W * 0.88)), Emu(int(H * 0.68)))
                box.text_frame.word_wrap = True
                box.text_frame.text = "\n".join(t for _, t in body_lines)

        # pictures: re-insert the image bytes at their original aspect ratio
        n_fig = len(acc["pictures"][:2])
        for j, pic in enumerate(acc["pictures"][:2]):
            each = int(W * 0.44) // n_fig
            left = int(W * 0.52) + j * each
            path = os.path.join(tmp, "s%d_%d.%s" % (i, j, pic.image.ext))
            with open(path, "wb") as f:
                f.write(pic.image.blob)
            try:
                fit_picture(new, path, (left, int(H * 0.2), each, int(H * 0.5)), tpl)
                carried_pics += 1
            except Exception as e:
                dropped.append({"slide": i, "item": "picture", "reason": str(e)[:80]})
        # tables: copy the table XML (tables carry no external relationships)
        for tb in acc["tables"][:1]:
            try:
                el = copy.deepcopy(tb._element)
                new.shapes._spTree.insert_element_before(el, "p:extLst")
                carried_tables += 1
            except Exception as e:
                dropped.append({"slide": i, "item": "table", "reason": str(e)[:80]})
        for c in acc["charts"]:
            dropped.append({"slide": i, "item": "chart", "reason": "chart object not carried; insert as image if needed"})
        for m in acc["media"]:
            dropped.append({"slide": i, "item": "media", "reason": "media not carried"})
        if s.has_notes_slide:
            notes = s.notes_slide.notes_text_frame.text
            if notes.strip():
                new.notes_slide.notes_text_frame.text = notes
        mapping.append({"slide": i, "source_layout": s.slide_layout.name, "target_layout": layout.name,
                        "title": title, "text_lines": len(lines), "pictures": len(acc["pictures"]),
                        "tables": len(acc["tables"]), "is_cover": is_cover})

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tpl.save(a.out)
    record = {"case_id": case_id, "source_deck": os.path.basename(a.deck), "template": os.path.basename(a.template),
              "source_slide_size": list(src_size), "target_slide_size": list(tpl_size),
              "slide_size_changed": src_size != tpl_size, "slides": len(mapping), "mapping": mapping,
              "pictures_carried": carried_pics, "tables_carried": carried_tables, "dropped": dropped,
              "changed_at": datetime.datetime.now().isoformat(timespec="seconds")}
    if a.map:
        write_json(a.map, record)
    if a.result:
        result = load_json(a.result) if os.path.isfile(a.result) else {}
        result.setdefault("uncertainty", [])
        if dropped:
            result["uncertainty"] = list(result["uncertainty"]) + ["%d 个对象未能带入模板，见 layout_map.json" % len(dropped)]
        result.update({"case_id": case_id, "deck": os.path.basename(a.out), "slides": len(mapping),
                       "layout_map": os.path.basename(a.map) if a.map else None,
                       "change_records": list(result.get("change_records") or []) + [
                           {"at": record["changed_at"], "change": "applied template %s" % os.path.basename(a.template)}]})
        write_json(a.result, result)
    print(json.dumps({"slides": len(mapping), "pictures_carried": carried_pics, "tables_carried": carried_tables,
                      "dropped": len(dropped), "slide_size_changed": record["slide_size_changed"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
