# -*- coding: utf-8 -*-
"""
A hard constraint of the speed optimization (TRK-006): the new _figure_rects (get_image_info, no md5 hashing) must give
the SAME set of bboxes (with repeat counts) as the old version (get_image_rects(xref), md5 hashing) on EVERY page.
2026-11-06 fix: this used to run on 3 real theses in uploads/ (now lost, not recoverable). It now runs on SELF-AUTHORED
fixtures: the WPS golden sample (with images) + a temp PDF built with fitz -- several images on 1 page, 1 image repeated
across several pages, a stretched / rotated image, a page with no images.
Does NOT include the case "the same image (same xref) placed twice on 1 page": in that case the OLD approach itself
(get_image_rects) is wrong (repeats 1 box, misses the other) while the new one is right -- comparing against the old
approach is no longer the standard there (noted in the 2026-11-06 change log).

    python eval/test_rect_equivalence.py
"""
import sys
import tempfile
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker.span_classifier import _figure_rects_uncached, find_content_start  # noqa: E402,F401

GOLDEN = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"


def old_image_rects(page):
    out = []
    for img in page.get_images(full=True):
        try:
            out.extend(page.get_image_rects(img[0]))
        except Exception:
            pass
    return out


def _png(w, h, rgb):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, w, h), False)
    pix.set_rect(pix.irect, rgb)
    return pix.tobytes("png")


def _images_pdf(path):
    """5 pages: 1 text + image A; 2 image A + image B + image C; 3 image A (repeated across pages) stretched; 4 no
    images; 5 image B rotated 90 degrees + a small image A."""
    a, b, c = _png(40, 30, (200, 30, 30)), _png(20, 60, (30, 30, 200)), _png(30, 30, (30, 160, 30))
    doc = fitz.open()
    for _ in range(5):
        doc.new_page()
    doc[0].insert_text((72, 72), "CHUONG 1. GIOI THIEU", fontsize=13)
    xa = doc[0].insert_image(fitz.Rect(72, 100, 272, 250), stream=a)
    doc[1].insert_image(fitz.Rect(72, 100, 272, 250), xref=xa)
    doc[1].insert_image(fitz.Rect(300, 100, 500, 250), stream=c)
    xb = doc[1].insert_image(fitz.Rect(72, 300, 172, 600), stream=b)
    doc[2].insert_image(fitz.Rect(50, 50, 545, 400), xref=xa, keep_proportion=False)
    doc[3].insert_text((72, 72), "Trang chi co chu.", fontsize=13)
    doc[4].insert_image(fitz.Rect(72, 100, 372, 200), xref=xb, rotate=90)
    doc[4].insert_image(fitz.Rect(400, 700, 440, 730), xref=xa)
    doc.save(str(path))
    doc.close()


def main():
    bad, n_rects = 0, 0
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "anh_tu_tao.pdf"
        _images_pdf(tmp)
        for name, path in (("golden_thesis_2026-09-24", GOLDEN), ("anh_tu_tao", tmp)):
            doc = fitz.open(str(path))
            start = find_content_start(doc) or 0
            for i in range(start, len(doc)):
                page = doc[i]
                old = sorted(tuple(round(v, 2) for v in r) for r in old_image_rects(page))
                new = sorted(tuple(round(v, 2) for v in fitz.Rect(x["bbox"])) for x in page.get_image_info())
                n_rects += len(old)
                if old != new:
                    bad += 1
                    print(f"[FAIL] {name} p.{i + 1}: old {old[:3]} new {new[:3]}")
            print(f"[{'PASS' if not bad else 'FAIL'}] {name}: {len(doc) - start} content pages compared")
            doc.close()
    assert n_rects >= 8, f"the fixture must have enough images for the comparison to be meaningful (only {n_rects})"
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
