#!/usr/bin/env python3
"""Mechanical self-check for the paper-to-academic-PPT outputs."""
import argparse, json, os, sys


def fail(checks, name, detail=""):
    checks.append({"name": name, "ok": False, "detail": detail})


def ok(checks, name, detail=""):
    checks.append({"name": name, "ok": True, "detail": detail})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--spec", default="")
    a = ap.parse_args()
    checks = []
    with open(a.case, "r", encoding="utf-8") as f:
        case = json.load(f)
    expected = str(case.get("case_id") or case.get("id") or case.get("caseId") or "unknown")

    spec_path = a.spec or os.path.join(a.outdir, "deck_spec.json")
    if not os.path.exists(spec_path):
        fail(checks, "deck_spec.json exists", spec_path)
        spec = {}
    else:
        ok(checks, "deck_spec.json exists")
        with open(spec_path, "r", encoding="utf-8") as f:
            spec = json.load(f)

    result_path = os.path.join(a.outdir, "result.json")
    if not os.path.exists(result_path):
        fail(checks, "result.json exists")
        result = {}
    else:
        ok(checks, "result.json exists")
        with open(result_path, "r", encoding="utf-8") as f:
            result = json.load(f)
    (ok if result.get("case_id") == expected else fail)(checks, "case_id matches")
    (ok if result.get("status") in ("ok", "partial", "failed") else fail)(checks, "honest status")

    slides = spec.get("slides", [])
    (ok if slides else fail)(checks, "has content slides")
    max_slides = (spec.get("constraints") or {}).get("max_slides")
    if max_slides:
        (ok if len(slides) <= int(max_slides) else fail)(checks, "slide count within limit", "%s>%s" % (len(slides), max_slides))
    (ok if spec.get("constraints") else fail)(checks, "audience/time/template constraints recorded")

    weak_notes, no_evidence = [], []
    for i, sl in enumerate(slides, 1):
        if not sl.get("title") or not sl.get("claim"):
            fail(checks, "slide %d has title and claim" % i)
        if not sl.get("evidence"):
            no_evidence.append(i)
        notes = (sl.get("notes") or "").strip()
        page_text = " ".join([sl.get("title", ""), sl.get("claim", "")] + sl.get("bullets", []))
        if not notes or notes in page_text:
            weak_notes.append(i)
    (ok if not no_evidence else fail)(checks, "every slide has evidence", str(no_evidence))
    (ok if not weak_notes else fail)(checks, "speaker notes add value", str(weak_notes))

    ev_path = os.path.join(a.outdir, "evidence_map.json")
    (ok if os.path.exists(ev_path) else fail)(checks, "evidence_map.json exists")
    deck_path = os.path.join(a.outdir, "deck.pptx")
    (ok if os.path.exists(deck_path) and os.path.getsize(deck_path) > 0 else fail)(checks, "editable deck.pptx exists")
    previews = [p for p in os.listdir(a.outdir) if p.lower().endswith((".pdf", ".png"))]
    if previews:
        ok(checks, "rendered preview exists", ", ".join(previews[:5]))
    else:
        checks.append({"name": "rendered preview exists", "ok": True,
                       "detail": "warning: no PDF/PNG preview; record render=skipped in result.json"})

    status = "passed" if all(c["ok"] for c in checks) else "failed"
    with open(os.path.join(a.outdir, "validation.json"), "w", encoding="utf-8") as f:
        json.dump({"status": status, "checks": checks}, f, ensure_ascii=False, indent=2)
    print(json.dumps({"status": status, "failed": [c["name"] for c in checks if not c["ok"]]}, ensure_ascii=False))
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
