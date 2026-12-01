# -*- coding: utf-8 -*-
"""
Tests the formula fixtures (rounds 27/28, tasks 2/4). Generates the fixture into a TEMP FOLDER (never uses
eval/fixtures/formula when running the test -- round 26, task 5's rule). Checked against FORMULAS (the expected
answers) in eval/build_formula_fixtures.py.

THREE text-layer behaviors are STILL BROKEN (round 27's task 3 wasn't done; round 28 decided to move to the paper
pipeline design instead -- see eval/paper_pipeline_design.md): marked XFAIL with a reason via the `xfail()` function
below -- the test asserts the CORRECT (desired) behavior, which currently FAILS (as already known), so the failure
is caught and reported as "XFAIL". If pymupdf4llm (or task 3) ever fixes this, the assertion will PASS and
`xfail()` will itself report "XPASS -- FIXED, update known_limits/the test" and fail the test run so nobody misses it.

Image-form FORMULAS (task 4, round 27, FIXED): checked normally (not xfail) -- detection + a placeholder when a
clause number is present, and confirms the design boundary: an image with NO adjacent number is NEVER flagged
(deliberate, not a bug).
    python eval/test_formula_scan.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pdf_to_md  # noqa: E402
from tests.build_formula_fixtures import FORMULAS, build_all  # noqa: E402


def xfail(name, reason, check_fn):
    """check_fn() must raise AssertionError if the CORRECT (desired) behavior is NOT YET achieved (as already known
    -> XFAIL, doesn't fail the test run). If check_fn() does NOT raise (the correct behavior has been achieved --
    fixed unexpectedly) -> XPASS, prints a warning AND returns False so main() fails the test run (so nobody misses
    this fix without also updating known_limits/the test)."""
    try:
        check_fn()
    except AssertionError as e:
        print(f"  XFAIL (known to be broken) [{name}]: {reason} (detail: {e})")
        return True
    print(f"  !! XPASS [{name}]: the CORRECT behavior was achieved unexpectedly -- FIXED, update known_limits section F and this test. Old reason: {reason}")
    return False


def main():
    out = build_all(Path(tempfile.mkdtemp()))
    md = {}
    for name in FORMULAS:
        p = out / f"{name}.md"
        pdf_to_md.pdf_to_markdown(str(out / f"{name}.pdf"), str(p))
        md[name] = p.read_text(encoding="utf-8")

    def present(name):
        return FORMULAS[name]["before"] in md[name] and FORMULAS[name]["after"] in md[name]

    ok = True

    # --- 1. superscript/subscript: the sentences before/after must remain (not xfail -- always correct) ---
    m = md["formula_superscript_subscript"]
    assert present("formula_superscript_subscript"), "the before/after sentences must remain (the formula line is kept separate)"

    def _sub_distinct():
        assert "<sub>0</sub>" in m or "y₀" in m, "a SUBSCRIPT must be marked separately, not flattened into the adjacent text ('y0')"
    ok &= xfail("superscript_subscript", "the superscript survives (a <sup> tag), but the SUBSCRIPT is currently flattened to 'y0' -- loses the super/subscript distinction", _sub_distinct)

    # --- 2. a two-line fraction: correct order (not scrambled) ---
    m = md["formula_fraction_twolines"]
    assert present("formula_fraction_twolines")

    def _fraction_order():
        assert "c a x + b" not in m, "the numerator 'c' must NOT come BEFORE the main expression 'a x + b =' (measured: order gets scrambled)"
    ok &= xfail("fraction_twolines", "the fraction survives but gets SCRAMBLED ('c a x + b = d' instead of 'a x + b = c/d') -- more dangerous than losing it entirely", _fraction_order)

    # --- 3. a formula with a right-margin clause number: must not be lost ---
    m = md["formula_numbered_margin"]
    assert present("formula_numbered_margin")

    def _numbered_survives():
        assert "a x + b" in m and "(2.1)" in m, "a formula with a right-margin clause number must stay intact in the markdown"
    ok &= xfail("numbered_margin", "a formula with a right-margin clause number is COMPLETELY LOST from the markdown (sometimes taking the following sentence with it)", _numbered_survives)

    # --- 4. an IMAGE-form formula: task 4 (fixed) -- detection + placeholder, does NOT read the content (not xfail) ---
    m = md["formula_image_numbered"]
    assert "[công thức dạng ảnh, trang 2, số hiệu (3.1) — hệ thống không đọc được]" in m
    assert present("formula_image_numbered")
    b_pos = m.find(FORMULAS["formula_image_numbered"]["before"])
    ph_pos = m.find("[công thức dạng ảnh")
    a_pos = m.find(FORMULAS["formula_image_numbered"]["after"])
    assert b_pos != -1 and ph_pos != -1 and a_pos != -1 and b_pos < ph_pos < a_pos, "the order must be: before-sentence -> placeholder -> after-sentence"
    assert "E = m" not in m, "task 4 does NOT read the image-formula's content (detection only) -- no real formula characters may appear in the markdown"
    stray = m.replace("[công thức dạng ảnh, trang 2, số hiệu (3.1) — hệ thống không đọc được]", "")
    assert "(3.1)" not in stray, "the clause number (3.1) must not leak outside the placeholder (it would stick to the next sentence, breaking the sentence boundary)"

    # --- 4b. a design boundary: an image is ONLY flagged when it HAS an adjacent clause number (deliberate, not a bug -- not xfail) ---
    from checker import formula_scan as fs
    import fitz
    from checker.compliance_checks_v1 import _classified
    doc = fitz.open(str(out / "formula_image_numbered.pdf"))
    _, meta = _classified(doc)
    dets = fs.scan_formula_images(doc, meta["content_start"])
    assert len(dets) == 1 and dets[0]["number"] == "3.1", "an image WITH an adjacent number (3.1) must be detected exactly once"
    doc.close()
    from tests.build_formula_fixtures import Doc, BASE_LAYOUT
    no_num_dir = Path(tempfile.mkdtemp())
    d = Doc(no_num_dir / "no_number.pdf", BASE_LAYOUT)
    d.start_content()
    d.heading("CHƯƠNG 1. MỞ ĐẦU", 16, center=True)
    d.paragraph(FORMULAS["formula_image_numbered"]["before"])
    d._need(24)
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    d.c.drawImage(ImageReader(str(out / "_eq_image.png")), d.ml, d.y - 0.8 * cm + 4, width=3.7 * cm, height=0.8 * cm, preserveAspectRatio=True, mask="auto")
    d.y -= 0.8 * cm + d.leading   # the SAME image but WITHOUT drawing an adjacent clause number
    d.paragraph(FORMULAS["formula_image_numbered"]["after"])
    d.c.save()
    doc2 = fitz.open(str(no_num_dir / "no_number.pdf"))
    _, meta2 = _classified(doc2)
    dets2 = fs.scan_formula_images(doc2, meta2["content_start"])
    assert dets2 == [], "an image with NO adjacent number must NEVER be flagged (deliberate -- there's no independent signal to tell it apart from a decorative image)"
    doc2.close()

    # --- a TEXT formula must never be touched by task 4 (image-only processing) ---
    for name in ("formula_superscript_subscript", "formula_fraction_twolines", "formula_numbered_margin"):
        assert "công thức dạng ảnh" not in md[name], f"{name}: not an image formula, must not get an image placeholder"

    if not ok:
        print("\ntest_formula_scan: FAILED (an XPASS occurred -- see the warning above)")
        sys.exit(1)
    print("\ntest_formula_scan: pass (3 text-layer behaviors are broken as already known [XFAIL]; the image was detected + placeholder added)")


if __name__ == "__main__":
    main()
