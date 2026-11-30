#!/usr/bin/env python3
"""Render a .pptx to PDF (and optional PNG) via LibreOffice, if present."""
import argparse, os, shutil, subprocess, sys


def find_soffice():
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pptx", required=True)
    ap.add_argument("--outdir", required=True)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    soffice = find_soffice()
    if not soffice:
        print("render=skipped (LibreOffice/soffice not found); deliver .pptx + evidence_map.json only")
        return 0
    subprocess.run([soffice, "--headless", "--convert-to", "pdf",
                    "--outdir", a.outdir, a.pptx], check=False)
    base = os.path.splitext(os.path.basename(a.pptx))[0]
    pdf = os.path.join(a.outdir, base + ".pdf")
    if shutil.which("pdftoppm") and os.path.exists(pdf):
        subprocess.run(["pdftoppm", "-png", "-r", "110", pdf,
                        os.path.join(a.outdir, "slide")], check=False)
    print("render done:", pdf if os.path.exists(pdf) else "pdf not produced")
    return 0


if __name__ == "__main__":
    sys.exit(main())
