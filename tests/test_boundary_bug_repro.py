# -*- coding: utf-8 -*-
"""
A regression test for a sentence-boundary bug in the content-lane highlight (round 28 found + INVESTIGATED;
round 29 FIXED in `checker/evidence.py`).
See `eval/sentence_boundary_bug_2026-09-30.md` for the full report (measured on 3 real essays + the fix).

BEFORE round 29: the 2 assertions below XFAIL (the highlight took the whole boundary PDF line, sticking to
another sentence's text).
FROM round 29 (`_build()` fixed to cut by character position within the boundary line): MUST PASS. If someone
ever breaks it again by accident (`_build()` reverting to taking the whole line), this test FAILS immediately to catch it.
    python eval/test_boundary_bug_repro.py
"""
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fitz  # noqa: E402
from checker import evidence as ev  # noqa: E402
from tests.build_boundary_fixture import CLAIM1, CLAIM2, build_all  # noqa: E402


def norm(t):
    return re.sub(r"\s+", " ", (t or "")).strip()


def has_extra_word(match, claim):
    """A REAL 'wrong boundary' (as measured in eval/sentence_boundary_bug_2026-09-30.md): the match has EXTRA WORDS
    (≥3 letters) outside the claim, at the start or end -- an excess that's only punctuation/whitespace does NOT count
    (e.g. a sentence-final period glued on with no letters)."""
    nm, nc = norm(match), norm(claim)
    if nc not in nm:
        return True   # doesn't contain the whole claim -> treated as wrong (no other way to judge it)
    i = nm.find(nc)
    extra_before, extra_after = nm[:i], nm[i + len(nc):]
    return bool(re.search(r"[A-Za-zÀ-ỹ]{3,}", extra_before) or re.search(r"[A-Za-zÀ-ỹ]{3,}", extra_after))


def main():
    out = build_all(Path(tempfile.mkdtemp()))
    doc = fitz.open(str(out / "two_sentences_share_line.pdf"))
    for claim in (CLAIM1, CLAIM2):
        r = ev.locate_claim(doc, claim)
        assert r is not None and r["method"] == "exact"
        assert not has_extra_word(r["match"], claim), f"the highlight picked up another sentence's words: match={r['match']!r} claim={claim!r}"
    print("test_boundary_bug_repro: pass (the highlight no longer picks up another sentence's words when 2 sentences share a PDF line -- fixed in round 29)")


if __name__ == "__main__":
    main()
