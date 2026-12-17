#!/usr/bin/env python3
"""Build an editable academic .pptx deck from deck_spec.json, inside the case template.

Usage:
  python deck.py --spec deck_spec.json --out /app/output/deck.pptx \
      --case /input/case.json [--template /input/template.pptx] \
      --evidence /app/output/evidence_map.json --result /app/output/result.json

Requires python-pptx. Without --template, or when the template has no usable
layout, the deck falls back to blank layouts and records that in the result.
"""
import argparse
import datetime
import json
import os
import sys

R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def find_template(case, explicit):
    """Locate the template: --template wins, then paths named in case.json, then /input."""
    if explicit and os.path.isfile(explicit):
        return explicit
    keys = ("template", "template_path", "template_file", "pptx_template", "master")

    def rec(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and str(k).lower() in keys and v.lower().endswith((".pptx", ".potx")) and os.path.isfile(v):
                    return v
                r = rec(v)
                if r:
                    return r
        elif isinstance(o, list):
            for x in o:
                r = rec(x)
                if r:
                    return r
        return None

    found = rec(case)
    if found:
        return found
    for root in ("/input", os.path.dirname(case.get("__case_path__", "")) if isinstance(case, dict) else ""):
        if root and os.path.isdir(root):
            for dp, _, fns in os.walk(root):
                for fn in sorted(fns):
                    if fn.lower().endswith((".pptx", ".potx")) and not fn.lower().startswith(("deck", "output", "result")):
                        return os.path.join(dp, fn)
    return None


def drop_existing_slides(prs):
    xml_slides = prs.slides._sldIdLst
    for sld in list(xml_slides):
        prs.part.drop_rel(sld.get(R_NS))
        xml_slides.remove(sld)


def pick_layouts(prs):
    from pptx.enum.shapes import PP_PLACEHOLDER
    title = content = None
    for layout in prs.slide_layouts:
        info = {p.placeholder_format.type: p.placeholder_format.idx for p in layout.placeholders}
        has_title = PP_PLACEHOLDER.TITLE in info or PP_PLACEHOLDER.CENTER_TITLE in info
        has_body = PP_PLACEHOLDER.BODY in info or PP_PLACEHOLDER.OBJECT in info
        if title is None and has_title:
            title = layout
        if content is None and has_title and has_body:
            content = layout
    return title, content


def fit_picture(slide, image, box, prs):
    """Place image inside box=(left, top, width, height) keeping its aspect ratio."""
    from PIL import Image
    from pptx.util import Emu
    with Image.open(image) as im:
        iw, ih = im.size
    left, top, width, height = box
    scale = min(width / iw, height / ih)
    w, h = int(iw * scale), int(ih * scale)
    return slide.shapes.add_picture(image, Emu(left + (width - w) // 2), Emu(top + (height - h) // 2), Emu(w), Emu(h))


def set_notes(slide, text):
    if not text:
        return
    try:
        slide.notes_slide.notes_text_frame.text = text
    except Exception:
        pass


def build_pptx(spec, out_path, template, records):
    try:
        from pptx import Presentation
        from pptx.util import Emu, Inches, Pt
    except Exception as e:
        return False, "python-pptx unavailable: %s" % e, {}

    template_used = False
    if template:
        try:
            prs = Presentation(template)
            drop_existing_slides(prs)
            template_used = True
        except Exception as e:
            records.append({"change": "template unusable (%s); fell back to blank layout" % e})
            prs = Presentation()
    else:
        prs = Presentation()
    W, H = prs.slide_width, prs.slide_height
    emu_in = 914400

    title_layout, content_layout = pick_layouts(prs) if template_used else (None, None)
    blank = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[0]
    if template_used and content_layout is None:
        records.append({"change": "template has no title+body layout; used blank layout with template theme"})

    def add_text(slide, left, top, width, height, text, size=None, italic=False, bold=False):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = text
        if size:
            p.font.size = Pt(size)
        p.font.italic = italic
        p.font.bold = bold
        return box

    # ---- title slide ----
    if template_used and title_layout is not None:
        s = prs.slides.add_slide(title_layout)
        done = set()
        for ph in s.placeholders:
            t = ph.placeholder_format.type
            if str(t).startswith(("TITLE", "CENTER_TITLE")) and "title" not in done:
                ph.text_frame.text = spec.get("title", "")
                done.add("title")
            elif "SUBTITLE" in str(t) and "subtitle" not in done:
                ph.text_frame.text = spec.get("subtitle", "")
                done.add("subtitle")
        if "title" not in done:
            add_text(s, Emu(W * 0.08), Emu(H * 0.35), Emu(W * 0.84), Emu(H * 0.2), spec.get("title", ""), 32, True)
        if "subtitle" not in done:
            add_text(s, Emu(W * 0.08), Emu(H * 0.58), Emu(W * 0.84), Emu(H * 0.12), spec.get("subtitle", ""), 18)
    else:
        s = prs.slides.add_slide(blank)
        add_text(s, Emu(W * 0.06), Emu(H * 0.32), Emu(W * 0.88), Emu(H * 0.2), spec.get("title", ""), 34, False, True)
        add_text(s, Emu(W * 0.06), Emu(H * 0.55), Emu(W * 0.88), Emu(H * 0.12), spec.get("subtitle", ""), 18)

    # ---- content slides ----
    figures_total = 0
    for idx, sl in enumerate(spec.get("slides", []), 2):
        figures = [f for f in (sl.get("figures") or []) if isinstance(f, dict) and f.get("image") and os.path.isfile(f["image"])]
        s = prs.slides.add_slide(content_layout) if (template_used and content_layout is not None) else prs.slides.add_slide(blank)
        title = sl.get("title", "Slide %d" % idx)
        claim = sl.get("claim", "")
        bullets = [str(b) for b in (sl.get("bullets") or [])]
        body_left, body_top, body_width, body_height = Emu(W * 0.06), Emu(H * 0.2), Emu(W * 0.88), Emu(H * 0.68)

        if template_used and content_layout is not None:
            from pptx.enum.shapes import PP_PLACEHOLDER
            info = {p.placeholder_format.type: p.placeholder_format.idx for p in s.placeholders}
            t_idx = info.get(PP_PLACEHOLDER.TITLE, info.get(PP_PLACEHOLDER.CENTER_TITLE))
            b_idx = info.get(PP_PLACEHOLDER.BODY, info.get(PP_PLACEHOLDER.OBJECT))
            if t_idx is not None:
                s.placeholders[t_idx].text_frame.text = title
            else:
                add_text(s, Emu(W * 0.06), Emu(H * 0.05), Emu(W * 0.88), Emu(H * 0.12), title, 26, False, True)
            if b_idx is not None:
                body = s.placeholders[b_idx]
                body.width, body.height = body_width, body_height
                tf = body.text_frame
                tf.word_wrap = True
                first = True
                if claim:
                    p = tf.paragraphs[0]
                    p.text = claim
                    p.font.italic = True
                    first = False
                for item in bullets:
                    p = tf.paragraphs[0] if first else tf.add_paragraph()
                    first = False
                    p.text = item  # bullets come from the layout; do not override the template
                total = sum(len(b) for b in bullets) + len(claim)
                if total > 650:
                    for p in tf.paragraphs:
                        p.font.size = Pt(14)
                elif total > 420:
                    for p in tf.paragraphs:
                        p.font.size = Pt(16)
            else:
                lines = ([claim] if claim else []) + ["• " + b for b in bullets]
                add_text(s, body_left, body_top, body_width, body_height, "\n".join(lines), 16)
        else:
            add_text(s, Emu(W * 0.06), Emu(H * 0.05), Emu(W * 0.88), Emu(H * 0.12), title, 26, False, True)
            if claim:
                add_text(s, Emu(W * 0.06), Emu(H * 0.17), Emu(W * 0.88), Emu(H * 0.1), claim, 18, True)
            sizes = [(16 if len(b) < 60 else 14 if len(b) < 100 else 12) for b in bullets]
            top = Emu(H * 0.29)
            for item, size in zip(bullets, sizes):
                add_text(s, body_left, top, body_width, Emu(int(H * 0.09)), "• " + item, size)
                top = Emu(top + int(H * 0.075))

        # ---- paper figures on the right, text on the left ----
        if figures:
            figures_total += len(figures)
            body.width = Emu(int(W * 0.46))
            n = len(figures)
            box_w = int(W * 0.44)
            each_w = box_w // n
            box_h = int(H * 0.5)
            for j, fg in enumerate(figures[:2]):
                left = int(W * 0.52) + j * each_w
                try:
                    fit_picture(s, fg["image"], (left, int(H * 0.2), each_w, box_h), prs)
                except Exception as e:
                    records.append({"change": "figure not placed (%s): %s" % (fg.get("image"), e)})
                    continue
                cap = " ".join(x for x in [fg.get("caption", ""), fg.get("source", "")] if x)
                if cap:
                    add_text(s, Emu(left), Emu(int(H * 0.2) + box_h), Emu(each_w), Emu(int(H * 0.16)), cap, 11)

        ev = sl.get("evidence") or []
        ev_txt = "；".join("%s %s" % (e.get("type", ""), e.get("locator", "")) for e in ev if isinstance(e, dict))
        if ev_txt:
            add_text(s, Emu(W * 0.06), Emu(int(H * 0.93)), Emu(W * 0.88), Emu(int(H * 0.055)), "证据：" + ev_txt, 11)
        set_notes(s, sl.get("notes", ""))

    d = os.path.dirname(out_path)
    if d:
        os.makedirs(d, exist_ok=True)
    prs.save(out_path)
    return True, "ok", {"template_used": template_used, "figures_placed": figures_total,
                        "slide_size": [W, H], "deck_path": out_path}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", default="")
    ap.add_argument("--template", default="")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--result", default="")
    a = ap.parse_args()

    spec = load_json(a.spec)
    case = load_json(a.case) if a.case and os.path.isfile(a.case) else {}
    case_id = str(case.get("case_id") or case.get("id") or spec.get("case_id") or "")
    records = [r for r in (spec.get("change_records") or []) if isinstance(r, dict)]

    # ---- slide-count limit: total deck size (title slide included) ----
    limit = (spec.get("constraints") or {}).get("max_slides")
    slides = list(spec.get("slides", []))
    if limit:
        limit = int(limit)
        while len(slides) + 1 > limit and any(sl.get("optional") for sl in slides):
            slides.pop(max(i for i, sl in enumerate(slides) if sl.get("optional")))
        while len(slides) + 1 > limit and len(slides) > 1:
            dropped = slides.pop()
            records.append({"change": "dropped slide to meet max_slides=%d" % limit, "slide": dropped.get("title")})
    spec["slides"] = slides

    template = find_template(case, a.template) if (case or a.template) else None
    ok, msg, info = build_pptx(spec, a.out, template, records)
    if info.get("template_used"):
        records.append({"change": "built inside template %s" % os.path.basename(template)})
    else:
        records.append({"change": "no usable template; built on default theme"})

    evidence_map = {
        "case_id": case_id,
        "source": a.spec,
        "template": template,
        "slides": [{
            "slide": i,
            "index": i,
            "title": sl.get("title", ""),
            "claim": sl.get("claim", ""),
            "evidence": sl.get("evidence", []),
            "figures": [{"image": f.get("image"), "caption": f.get("caption", ""), "source": f.get("source", "")}
                        for f in (sl.get("figures") or []) if isinstance(f, dict)],
        } for i, sl in enumerate([{"title": spec.get("title", ""), "evidence": [{"type": "title", "locator": spec.get("source", "论文标题页")}]}] + slides, 1)],
        "summary": {
            "slide_count": len(slides) + 1,
            "slides_with_evidence": sum(1 for sl in slides if sl.get("evidence")) + 1,
            "max_slides": limit,
        },
    }
    if a.evidence:
        write_json(a.evidence, evidence_map)

    result = {}
    if a.result and os.path.isfile(a.result):
        try:
            result = load_json(a.result)
        except Exception:
            result = {}
    result.update({
        "case_id": case_id,
        "status": result.get("status") if result.get("status") not in (None, "", "pending") else ("ok" if ok else "failed"),
        "deck": os.path.relpath(a.out, os.path.dirname(a.out)) if a.out else None,
        "slides": len(slides) + 1,
        "evidence_map": os.path.basename(a.evidence) if a.evidence else None,
        "template_used": info.get("template_used", False),
        "figures_placed": info.get("figures_placed", 0),
        "sources": result.get("sources") or [spec.get("title", "")],
        "uncertainty": result.get("uncertainty") or [],
        "change_records": (result.get("change_records") or []) + records + [{
            "at": datetime.datetime.now().isoformat(timespec="seconds"), "change": "generated deck from deck_spec.json"}],
    })
    if not ok:
        result["status"] = "failed"
        result["uncertainty"] = list(result["uncertainty"]) + [msg]
    if a.result:
        write_json(a.result, result)
    if not ok:
        print(msg, file=sys.stderr)
        sys.exit(2)
    print(json.dumps({"deck": a.out, "slides": len(slides) + 1, "template_used": info.get("template_used"),
                      "figures_placed": info.get("figures_placed")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
