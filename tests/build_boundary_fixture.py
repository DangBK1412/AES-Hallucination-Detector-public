# -*- coding: utf-8 -*-
"""
A fixture that REPRODUCES the sentence-boundary bug in the content lane's highlight (round 28, task 2 -- INVESTIGATION ONLY,
NOT FIXED YET).

Cause (from reading the code, confirmed by 2 real cases from the P2P grader, pages 15/17): `checker/evidence.py:_build()` builds
`match` (the highlight) from WHOLE PDF LINES `lines[first:last+1]`, not cut at the claim's exact CHARACTER POSITION in the
boundary lines. When a sentence boundary (the claim's start/end) falls in the MIDDLE of a word-wrapped PDF line (wrapped by
page width, unrelated to sentences), the REMAINING TEXT of that line (belonging to ANOTHER sentence) sticks to `match`
instead of going into `before`/`after`. NOT related to the "•" bullet or any particular section heading -- that's just where
the grader happened to meet it; the mechanism occurs in ANY paragraph where 2 sentences share a PDF line after wrapping.

Builds ONE 2-sentence paragraph, with lengths chosen deliberately so the wrapping (Doc.paragraph, see
eval/build_seeded_fixtures.py) puts the sentence boundary in the MIDDLE of a PDF line -- not at the start/end of a line.
    python eval/build_boundary_fixture.py -> eval/fixtures/boundary/*.pdf
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_seeded_fixtures import BASE_LAYOUT, Doc  # noqa: E402

OUT = Path(__file__).resolve().parent / "fixtures" / "boundary"

# Sentence 1 is just long enough for its END to fall on the second wrapped line, and sentence 2 starts ON THAT SAME line (no
# new line) -- this is exactly the triggering condition (checked by eye on the rendered page).
# 3D (2026-11-11): SELF-AUTHORED sentences, replacing sentences taken from a real essay (same shape: ~130 characters, ending
# with a phrase after a comma, the sentence boundary still falls in the MIDDLE of the second PDF line and sentence 2 starts on
# the same line -- re-measured). The fixture PDF was regenerated and its byte baseline updated.
SENT1 = "The inventory service is designed to operate as the single trusted record for every stock movement in the warehouse, strict counts"
SENT2 = "The schema enforces referential integrity through strict foreign key constraints across every table in the system."
CLAIM1 = SENT1
CLAIM2 = SENT2


def build_all(out_dir=None):
    out = Path(out_dir) if out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    d = Doc(out / "two_sentences_share_line.pdf", BASE_LAYOUT)
    d.start_content()
    d.heading("CHƯƠNG 1. MỞ ĐẦU", 16, center=True)
    d.paragraph(SENT1 + ". " + SENT2)
    d.c.save()
    return out


if __name__ == "__main__":
    print("Wrote", build_all())
