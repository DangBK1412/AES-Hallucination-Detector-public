# -*- coding: utf-8 -*-
"""
The COMMITTED fixtures must match the builder (round 26, task 4). Generates everything into a temp folder, then compares with eval/fixtures.

PDFs: compared BYTE for byte. The builder creates its Canvas with invariant=1 (reportlab embeds no timestamp/random ID) so the
output is deterministic — checked: two consecutive builds give 72 byte-identical PDFs. DOCX (python-docx embeds a timestamp in
docProps and the zip order) is NOT deterministic, so it's compared by CONTENT: the list of paragraph + table text.
Also compares the set of file names: no PDF may be missing/extra compared with the builder.
    python eval/test_fixtures_match_builder.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import build_boundary_fixture as bbound  # noqa: E402
from tests import build_formula_fixtures as bform  # noqa: E402
from tests import build_semantic_fixtures as bsem  # noqa: E402
from tests import build_seeded_fixtures as bseed  # noqa: E402


def _docx_text(p):
    import docx
    d = docx.Document(str(p))
    return [para.text for para in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells]


def compare(gen_dir, committed_dir, label):
    gen = {p.name for p in Path(gen_dir).glob("*.pdf")}
    com = {p.name for p in Path(committed_dir).glob("*.pdf")}
    problems = []
    if gen - com:
        problems.append(f"{label}: bộ sinh có mà chưa commit: {sorted(gen - com)[:5]}")
    if com - gen:
        problems.append(f"{label}: đã commit mà bộ sinh không còn sinh: {sorted(com - gen)[:5]}")
    for name in sorted(gen & com):
        if (Path(gen_dir) / name).read_bytes() != (Path(committed_dir) / name).read_bytes():
            problems.append(f"{label}/{name}: nội dung khác bộ sinh (chưa build lại?)")
    return problems


FONT_HASHES = ROOT / "tests" / "fixtures" / "font_sha256.json"


def changed_fonts():
    """2026-10-30: the system fonts the builder uses (C:\\Windows\\Fonts) are embedded into the fixture PDFs; if Windows
    updates a font, the PDFs differ byte-wise even though the text and the /compliance result don't change. Compares the
    current sha256 with the sha256 recorded when the fixtures were built."""
    import hashlib
    import json
    rec = json.loads(FONT_HASHES.read_text(encoding="utf-8"))
    out = []
    for path, h in rec["fonts"].items():
        p = Path(path)
        cur = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "(không có tệp)"
        if cur != h:
            out.append(p.name)
    return out


def main():
    import reportlab
    if not bseed.REFERENCE_FONTS:
        # 1.0.0: a BYTE-FOR-BYTE compare only makes sense with exactly the fonts embedded when the fixtures were built
        # (Windows' Times New Roman / Arial). Another machine (e.g. Docker Linux, using Liberation) can build fixtures for
        # other tests to use, but can never match byte for byte.
        print("test_fixtures_match_builder: SKIPPED — this machine lacks the fixture's original fonts (Times New Roman / Arial, "
              "C:\\Windows\\Fonts or CITATION_FIXTURE_FONTS); the byte-for-byte compare only runs on a machine with those exact fonts.")
        sys.exit(0)
    fonts = changed_fonts()
    if fonts:
        print(f"FAILED: system fonts changed: {', '.join(fonts)} — sha256 differs from the record in {FONT_HASHES.name} (from when "
              "the fixtures were built). The fixture PDFs embed fonts, so they'll differ byte-wise. Check equivalence "
              "(`python eval/fixture_equivalence.py`: text + /compliance), then rebuild the fixtures and update "
              "font_sha256.json in a separate commit.")
        sys.exit(1)
    if reportlab.Version != bseed.PINNED_REPORTLAB_VERSION:
        print(f"FAILED: wrong reportlab version — this machine has {reportlab.Version} installed, the committed fixtures are only "
              f"deterministic (byte-for-byte) with the pinned version {bseed.PINNED_REPORTLAB_VERSION} (see requirements.txt). Install "
              f"the right version (`pip install reportlab=={bseed.PINNED_REPORTLAB_VERSION}`) and rerun; the fixtures are NOT broken.")
        sys.exit(1)
    tmp = Path(tempfile.mkdtemp())
    seeded = bseed.build_all(tmp / "seeded")
    semantic = bsem.build_all(tmp / "semantic")
    formula = bform.build_all(tmp / "formula")
    boundary = bbound.build_all(tmp / "boundary")
    problems = (compare(seeded, bseed.OUT_DIR, "seeded") + compare(semantic, bsem.OUT, "semantic") + compare(formula, bform.OUT, "formula")
                + compare(boundary, bbound.OUT, "boundary"))
    gd, cd = seeded / "golden_thesis_2026-09-24.docx", bseed.OUT_DIR.parent / "golden_thesis_2026-09-24.docx"
    if _docx_text(gd) != _docx_text(cd):
        problems.append("golden_thesis_2026-09-24.docx: văn bản khác bộ sinh")
    n = len(list(seeded.glob("*.pdf"))) + len(list(semantic.glob("*.pdf"))) + len(list(formula.glob("*.pdf"))) + len(list(boundary.glob("*.pdf")))
    if problems:
        print("FAILED:\n  " + "\n  ".join(problems[:15]) + (f"\n  ... and {len(problems) - 15} more" if len(problems) > 15 else ""))
        print("Fix: run `PYTHONPATH=. python eval/build_seeded_fixtures.py`, `python eval/build_semantic_fixtures.py` and `python eval/build_formula_fixtures.py`, then commit the fixtures (don't commit a docx that only differs by timestamp).")
        sys.exit(1)
    print(f"test_fixtures_match_builder: {n} PDFs match byte for byte, docx content matches: pass")


if __name__ == "__main__":
    main()
