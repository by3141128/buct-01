#!/usr/bin/env python3
"""Extract multi-column PDF text with deterministic page/block evidence IDs."""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys


def dump_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def case_id(case):
    return str(case.get("case_id") or case.get("id") or case.get("caseId") or "unknown")


def role_of(text):
    s = text.strip()
    if re.match(r"^\d+(?:\.\d+)*[.、]?\s+\S", s) and len(s) < 160:
        return "heading"
    if re.match(r"^(Fig(?:ure)?|Table|图|表)\s*[.：:]?\s*\d+", s, re.I):
        return "caption"
    if re.search(r"\(\d+\)\s*$", s) and len(s) < 500:
        return "formula_candidate"
    return "body"


def column_sort(blocks, width):
    mid = width / 2.0
    left = [b for b in blocks if (b["bbox"][0] + b["bbox"][2]) / 2 < mid]
    right = [b for b in blocks if (b["bbox"][0] + b["bbox"][2]) / 2 >= mid]
    if not left or not right:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    return (sorted(left, key=lambda b: (b["bbox"][1], b["bbox"][0])) +
            sorted(right, key=lambda b: (b["bbox"][1], b["bbox"][0])))


def reading_order(blocks, width):
    body = [b for b in blocks if b["role"] not in ("header", "footer")]
    wide = sorted([b for b in body if (b["bbox"][2] - b["bbox"][0]) > width * 0.68],
                  key=lambda b: b["bbox"][1])
    narrow = [b for b in body if b not in wide]
    out, used = [], set()
    for w in wide:
        band = [b for b in narrow if id(b) not in used and b["bbox"][1] < w["bbox"][1]]
        out.extend(column_sort(band, width))
        used.update(id(b) for b in band)
        out.append(w)
    out.extend(column_sort([b for b in narrow if id(b) not in used], width))
    heads = sorted([b for b in blocks if b["role"] == "header"], key=lambda b: b["bbox"][1])
    feet = sorted([b for b in blocks if b["role"] == "footer"], key=lambda b: b["bbox"][1])
    return heads + out + feet


def extract_fitz(pdf, outdir, result):
    import fitz
    doc = fitz.open(pdf)
    all_pages, uncertain = [], []
    for pno, page in enumerate(doc, 1):
        w, h = float(page.rect.width), float(page.rect.height)
        blocks = []
        for raw in page.get_text("blocks"):
            if len(raw) < 5 or not str(raw[4]).strip():
                continue
            text = re.sub(r"[ \t]+", " ", str(raw[4])).strip()
            y0, y1 = float(raw[1]), float(raw[3])
            role = "header" if y1 < h * 0.08 else "footer" if y0 > h * 0.92 else role_of(text)
            blocks.append({"page": pno, "bbox": [float(raw[0]), y0, float(raw[2]), y1],
                           "role": role, "text": text})
        # Repeated marginal text is retained but excluded from the main narrative.
        all_pages.append((w, blocks))
        if sum(len(b["text"]) for b in blocks if b["role"] == "body") < 20:
            uncertain.append("p%02d: little/no text layer; possible scan" % pno)
    seen = {}
    for _, blocks in all_pages:
        for b in blocks:
            if b["role"] in ("header", "footer"):
                key = re.sub(r"\s+", " ", b["text"]).strip().lower()
                seen[key] = seen.get(key, 0) + 1
    ordered_all, md = [], []
    for pno, (w, blocks) in enumerate(all_pages, 1):
        for b in blocks:
            key = re.sub(r"\s+", " ", b["text"]).strip().lower()
            b["repeated_margin"] = b["role"] in ("header", "footer") and seen.get(key, 0) >= 2
        for i, b in enumerate(reading_order(blocks, w), 1):
            b["id"] = "p%02d-b%03d" % (pno, i)
            b["role"] = b["role"] if b["role"] != "body" else role_of(b["text"])
            ordered_all.append(b)
            if b["role"] not in ("header", "footer") and not b["repeated_margin"]:
                prefix = "## " if b["role"] == "heading" else ""
                md.append(prefix + b["text"] + "\n\n<!-- %s -->" % b["id"])
    with open(os.path.join(outdir, "blocks.jsonl"), "w", encoding="utf-8") as f:
        for b in ordered_all:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")
    with open(os.path.join(outdir, "document.md"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(md) + "\n")
    result["status"] = "partial" if uncertain else "ok"
    result["uncertainty"].extend(uncertain)
    result["stats"] = {"pages": len(all_pages), "blocks": len(ordered_all),
                       "narrative_blocks": len(md)}
    result["change_records"].append("PyMuPDF blocks; wide-block bands; left-to-right column ordering")


def extract_pdftotext(pdf, outdir, result):
    exe = shutil.which("pdftotext")
    if not exe:
        return False
    proc = subprocess.run([exe, "-layout", pdf, "-"], capture_output=True)
    if proc.returncode != 0:
        return False
    text = proc.stdout.decode("utf-8", errors="replace")
    md = []
    with open(os.path.join(outdir, "blocks.jsonl"), "w", encoding="utf-8") as f:
        for pno, page in enumerate(text.split("\f"), 1):
            if not page.strip():
                continue
            b = {"id": "p%02d-b001" % pno, "page": pno, "bbox": None,
                 "role": "body", "text": page.strip()}
            f.write(json.dumps(b, ensure_ascii=False) + "\n")
            md.append(page.strip() + "\n\n<!-- %s -->" % b["id"])
    with open(os.path.join(outdir, "document.md"), "w", encoding="utf-8") as f:
        f.write("\n\n".join(md) + "\n")
    result["status"] = "partial"
    result["uncertainty"].append("PyMuPDF unavailable; pdftotext fallback gives page-level evidence only")
    result["stats"] = {"pages": len(md), "blocks": len(md), "narrative_blocks": len(md)}
    result["change_records"].append("pdftotext -layout fallback; no geometric column reconstruction")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    with open(a.case, "r", encoding="utf-8") as f:
        case = json.load(f)
    contract = case.get("output_contract", {})
    fields = list(contract) if isinstance(contract, dict) else contract
    result = {"case_id": case_id(case), "status": "failed",
              "sources": [{"path": a.pdf, "sha256": file_hash(a.pdf)}],
              "uncertainty": [], "change_records": [],
              "artifacts": {"document": "document.md", "blocks": "blocks.jsonl"},
              "output_contract_fields": fields}
    try:
        extract_fitz(a.pdf, a.outdir, result)
    except ImportError:
        if not extract_pdftotext(a.pdf, a.outdir, result):
            result["uncertainty"].append("Neither PyMuPDF nor pdftotext is available")
    except Exception as e:
        result["status"] = "partial"
        result["uncertainty"].append("Extraction interrupted: %s: %s" % (type(e).__name__, str(e)))
    dump_json(os.path.join(a.outdir, "result.json"), result)
    print(json.dumps({"status": result["status"], "stats": result.get("stats", {})}, ensure_ascii=False))
    return 0 if result["status"] in ("ok", "partial") else 2


if __name__ == "__main__":
    sys.exit(main())
