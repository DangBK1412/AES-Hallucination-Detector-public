# -*- coding: utf-8 -*-
"""
FORMULA fixtures (round 27, Task 2): to measure, and later regression-test, whether pymupdf4llm loses/breaks formulas when
converting PDF->markdown. The real corpus (bai_B, baocao2, P2P) has no formulas (see eval/formula_scan_2026-09-30.md), so
fixtures are needed to measure it.

4 fixtures, each = 1 sentence BEFORE + 1 FORMULA + 1 sentence AFTER, with the answer key written in (the FORMULAS dict) for
the test to compare against:
  formula_superscript_subscript : a text-layer formula with super/subscripts (x^2, y_0) drawn with textRise -- NOT numbered.
  formula_fraction_twolines     : a fraction drawn on two lines + a bar (how real PDFs store fractions) -- NOT numbered.
  formula_numbered_margin       : a formula numbered "(2.1)" in the right margin (reuses the existing Doc.equation()).
  formula_image_numbered        : an IMAGE formula (embedded PNG), numbered "(3.1)" in the right margin.

Uses reportlab invariant=1 (deterministic), writes into out_dir (default eval/fixtures/formula; tests MUST pass a temp
folder -- round 26, task 5: running tests must not overwrite the committed fixtures).
    python eval/build_formula_fixtures.py   -> eval/fixtures/formula/*.pdf
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_seeded_fixtures import BASE_LAYOUT, Doc  # noqa: E402

OUT = Path(__file__).resolve().parent / "fixtures" / "formula"

BEFORE = "Phương trình chuyển động của hệ được xác định bởi biểu thức sau."
AFTER = "Kết quả này được dùng để tính toán ở mục tiếp theo."

# Answer key (for the test/gate check, NOT a verdict): each formula -> type, numbered or not, the verbatim sentence before/after.
FORMULAS = {
    "formula_superscript_subscript": {"type": "text", "numbered": False, "before": BEFORE, "after": AFTER,
                                       "must_contain_any": ["x", "y"]},   # the formula's main characters must remain in the markdown if it's recovered
    "formula_fraction_twolines": {"type": "text", "numbered": False, "before": BEFORE, "after": AFTER,
                                   "must_contain_any": ["a", "b", "c"]},
    "formula_numbered_margin": {"type": "text", "numbered": True, "number": "2.1", "before": BEFORE, "after": AFTER,
                                 "must_contain_any": ["y", "a", "x", "b"]},
    "formula_image_numbered": {"type": "image", "numbered": True, "number": "3.1", "before": BEFORE, "after": AFTER},
}


def _formula_image(png_path):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (420, 90), "white")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    d.text((10, 30), "E = m c²", fill="black", font=font)
    im.save(png_path)


def _superscript_subscript(d):
    """x^2 + y_0 = z  -- drawn with textRise (the real way super/subscripts are typeset in a PDF)."""
    d._need(d.leading)
    y = d.y
    x = d.ml
    c = d.c

    def put(txt, rise=0, size=14):
        nonlocal x
        c.setFont("TNR", size)
        c.drawString(x, y + rise, txt)
        x += c.stringWidth(txt, "TNR", size)
    put("x")
    put("2", rise=5, size=9)
    put(" + y")
    put("0", rise=-3, size=9)
    put(" = z")
    d.y -= d.leading


def _fraction_twolines(d):
    """a x + b = c / (d) -- a fraction drawn ON TWO LINES + a bar (how real PDFs store fractions)."""
    d._need(d.leading * 2 + 8)
    y = d.y
    c = d.c
    c.setFont("TNR", 14)
    lhs = "a x + b = "
    c.drawString(d.ml, y, lhs)
    x0 = d.ml + c.stringWidth(lhs, "TNR", 14)
    c.drawCentredString(x0 + 18, y + 8, "c")
    c.line(x0, y + 4, x0 + 36, y + 4)
    c.drawCentredString(x0 + 18, y - 8, "d")
    d.y -= d.leading + 8


def _numbered_margin(d, number):
    d.equation("y = a x + b", f"({number})")


def _image_numbered(d, png_path, number):
    """NOTE: drawImage with a FILE PATH (str) makes reportlab's XObject name depend on that very path (canvas.py:
    `s = '%s%s' % (image, mask)`), so the PDF isn't deterministic when build_all() is called with a different temp folder
    each time (the round 26 task 5 test always uses a temp folder). ImageReader (the image content) is used so the XObject
    name follows the image CONTENT, deterministic regardless of the path."""
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    d._need(24)
    c = d.c
    w, h = 3.7 * cm, 0.8 * cm
    c.drawImage(ImageReader(str(png_path)), d.ml, d.y - h + 4, width=w, height=h, preserveAspectRatio=True, mask="auto")
    c.setFont("TNR", 12)
    c.drawRightString(d.W - d.mr, d.y - h / 2, f"({number})")
    d.y -= h + d.leading


def build_all(out_dir=None):
    """out_dir=None OVERWRITES eval/fixtures/formula (only when deliberately regenerating). Tests MUST pass a temp folder
    (round 26, task 5)."""
    out = Path(out_dir) if out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    png = out / "_eq_image.png"
    _formula_image(png)

    for name in FORMULAS:
        d = Doc(out / f"{name}.pdf", BASE_LAYOUT)
        d.start_content()
        d.heading("CHƯƠNG 1. MỞ ĐẦU", 16, center=True)   # needed so find_content_start() recognizes the content (span_classifier.py:81)
        d.paragraph(BEFORE)
        if name == "formula_superscript_subscript":
            _superscript_subscript(d)
        elif name == "formula_fraction_twolines":
            _fraction_twolines(d)
        elif name == "formula_numbered_margin":
            _numbered_margin(d, FORMULAS[name]["number"])
        elif name == "formula_image_numbered":
            _image_numbered(d, png, FORMULAS[name]["number"])
        d.paragraph(AFTER)
        d.c.save()
    return out


if __name__ == "__main__":
    print("Wrote", build_all())
