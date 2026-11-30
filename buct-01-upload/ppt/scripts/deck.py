#!/usr/bin/env python3
"""Build an editable academic .pptx deck from deck_spec.json.

Usage:
  python deck.py --spec deck_spec.json --out /app/output/deck.pptx \
      --evidence /app/output/evidence_map.json \
      --result /app/output/result.json --case-id CASE-001

Requires python-pptx (pip install python-pptx).
"""
import argparse, json, os, sys, datetime


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def build_pptx(spec, out_path):
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
    except Exception as e:
        return False, "python-pptx unavailable: %s" % e

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- title slide ----
    s = prs.slides.add_slide(blank)
    box = s.shapes.add_textbox(Inches(0.8), Inches(2.4), Inches(11.8), Inches(1.3))
    tf = box.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]; p.text = spec.get("title", "")
    p.font.size = Pt(34); p.font.bold = True
    box2 = s.shapes.add_textbox(Inches(0.8), Inches(3.8), Inches(11.8), Inches(1.0))
    tf2 = box2.text_frame; tf2.word_wrap = True
    p2 = tf2.paragraphs[0]; p2.text = spec.get("subtitle", "")
    p2.font.size = Pt(18)

    # ---- content slides ----
    for idx, sl in enumerate(spec.get("slides", []), 1):
        s = prs.slides.add_slide(blank)
        t = s.shapes.add_textbox(Inches(0.6), Inches(0.35), Inches(12.1), Inches(0.8))
        tp = t.text_frame; tp.word_wrap = True
        tp.paragraphs[0].text = sl.get("title", "Slide %d" % idx)
        tp.paragraphs[0].font.size = Pt(26); tp.paragraphs[0].font.bold = True

        if sl.get("claim"):
            c = s.shapes.add_textbox(Inches(0.6), Inches(1.15), Inches(12.1), Inches(0.7))
            cp = c.text_frame; cp.word_wrap = True
            cp.paragraphs[0].text = sl["claim"]
            cp.paragraphs[0].font.size = Pt(18); cp.paragraphs[0].font.italic = True

        b = s.shapes.add_textbox(Inches(0.8), Inches(2.0), Inches(11.9), Inches(3.9))
        bf = b.text_frame; bf.word_wrap = True
        bullets = sl.get("bullets", [])
        for j, item in enumerate(bullets):
            p = bf.paragraphs[0] if j == 0 else bf.add_paragraph()
            p.text = "\u2022 " + str(item)
            n = len(str(item))
            p.font.size = Pt(16 if n < 60 else 14 if n < 100 else 12)

        ev = sl.get("evidence", [])
        if ev:
            ev_txt = "\u8bc1\u636e\uff1a" + "\uff1b".join(
                "%s %s" % (e.get("type", ""), e.get("locator", "")) for e in ev)
            e_box = s.shapes.add_textbox(Inches(0.6), Inches(6.35), Inches(12.1), Inches(0.8))
            ef = e_box.text_frame; ef.word_wrap = True
            ef.paragraphs[0].text = ev_txt
            ef.paragraphs[0].font.size = Pt(11)

        if sl.get("notes"):
            s.notes_slide.notes_text_frame.text = sl["notes"]

    d = os.path.dirname(out_path)
    if d:
        os.makedirs(d, exist_ok=True)
    prs.save(out_path)
    return True, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--evidence", default="")
    ap.add_argument("--result", default="")
    ap.add_argument("--case-id", default="")
    a = ap.parse_args()

    spec = load_json(a.spec)
    ok, msg = build_pptx(spec, a.out)
    slides = spec.get("slides", [])
    evidence_map = {
        "case_id": a.case_id,
        "source": a.spec,
        "slides": [
            {
                "index": i,
                "title": sl.get("title", ""),
                "claim": sl.get("claim", ""),
                "evidence": sl.get("evidence", []),
            }
            for i, sl in enumerate(slides, 1)
        ],
        "summary": {
            "slide_count": len(slides),
            "slides_with_evidence": sum(1 for sl in slides if sl.get("evidence")),
        },
    }
    if a.evidence:
        write_json(a.evidence, evidence_map)

    result = {
        "case_id": a.case_id,
        "status": "ok" if ok else "failed",
        "deck": a.out,
        "slides": len(slides) + 1,
        "evidence_map": a.evidence or None,
        "render": "pending",
        "sources": [spec.get("title", "")],
        "uncertainty": [] if ok else [msg],
        "change_records": [
            {"at": datetime.datetime.now().isoformat(timespec="seconds"),
             "change": "generated deck from deck_spec.json"}
        ],
    }
    if a.result:
        write_json(a.result, result)
    if not ok:
        print(msg, file=sys.stderr)
        sys.exit(2)
    print("deck written:", a.out)


if __name__ == "__main__":
    main()
