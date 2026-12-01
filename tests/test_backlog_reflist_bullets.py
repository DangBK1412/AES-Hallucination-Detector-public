# -*- coding: utf-8 -*-
"""KNOWN ISSUE characterization (docs/changes/BACKLOG.md item 12), found in 3F round 1: the reference splitter mishandles
entries that pdf_to_md (pymupdf4llm) writes as list items «- Author, X. …». NOT fixed: the splitter code is frozen for
3A-7 round 3. This test asserts the CURRENT (wrong) output, so it fails as soon as the splitter changes — then replace
each `KNOWN` assertion with the correct one.
Fixtures (self-authored, in the exact Markdown shape pdf_to_md produces):
  tests/fixtures/backlog/oneil_bullet.md                       «- O'Neil, C.» -> «Neil, C.», and the «-» glued to the
                                                               end of the previous entry
  tests/fixtures/backlog/entry_lost_after_bullet_ampersand.md  after «- Lee, D., & Park, S. …» the next entry (Taylor)
                                                               is lost
  tests/fixtures/in_text/apa_en.pdf (PDF)                      two consecutive list items «- Okafor …» «- Lee & Park …»
                                                               merged into one entry
  tests/fixtures/backlog/econ_same_author_years.md             economics style «Author (1989): “…” … (1999): “…”»: the
                                                               second work of the same author (name left out) stays
                                                               inside the first entry (Geweke, Creal in 2610.34629)
  tests/fixtures/backlog/van_prefix_entries.md                 an entry starting with a lowercase prefix «- van Bork, R.»,
                                                               «- van de Geer, S.», «- van Ham M.» is merged into the
                                                               entry before it
  tests/fixtures/backlog/entry_head_cut_mixed_name_order.md    «Chernov, M., A. R. Gallant, …» (first author «Surname,
                                                               I.», the others «I. Surname») loses its head: the entry
                                                               starts at «Gallant, E. Ghysels, …»
Both parse_references_from_sections (main flow) and parse_references behave the same on the Markdown cases.
    python tests/test_backlog_reflist_bullets.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from citation_extractor import parse_references, parse_references_from_sections  # noqa: E402
from step01_parse_sections import attach_full_text, parse_sections  # noqa: E402

BACKLOG = ROOT / "tests" / "fixtures" / "backlog"


def _both(name):
    md = (BACKLOG / name).read_text(encoding="utf-8")
    secs = parse_sections(md)
    attach_full_text(secs)
    return ([r["raw"] for r in parse_references_from_sections(secs, repair=True)],
            [r["raw"] for r in parse_references(md, repair=True)])


def test_oneil_bullet():
    for raws in _both("oneil_bullet.md"):
        # KNOWN: should be 3 entries «Garcia … 61-70.», «O'Neil, C. (2016) …», «Taylor …»
        assert raws[0].endswith("61-70. -"), raws          # KNOWN: the bullet glued to the previous entry
        assert raws[1].startswith("Neil, C. (2016)"), raws  # KNOWN: «O'» lost
        assert len(raws) == 3 and raws[2].startswith("Taylor"), raws
    print("KNOWN ISSUE oneil_bullet: «- O'Neil, C.» -> «Neil, C.», «-» glued to the previous entry (both splitters)")


def test_entry_lost_after_bullet_ampersand():
    for raws in _both("entry_lost_after_bullet_ampersand.md"):
        # KNOWN: should be 3 entries; «Taylor, R. (2015a) …» is missing and not merged into the «Lee» entry either
        assert len(raws) == 2 and raws[1].startswith("Lee, D., & Park, S. (2022)"), raws
        assert not any("Taylor" in r for r in raws), raws
    print("KNOWN ISSUE entry_lost_after_bullet_ampersand: the entry after «- Lee, D., & Park, S.» is lost (both splitters)")


def test_econ_same_author_years():
    for raws in _both("econ_same_author_years.md"):
        # KNOWN: should be 5 entries (Creal 2012, Creal 2017, Geweke 1989, Geweke 1999, Taylor 2015)
        assert len(raws) == 3, raws
        assert raws[0].startswith("Creal, D. (2012)") and "(2017):" in raws[0], raws
        assert raws[1].startswith("Geweke, J. (1989)") and "(1999):" in raws[1], raws
    print("KNOWN ISSUE econ_same_author_years: «… (2017): “…”» (same author, name left out) stays in the previous entry "
          "(both splitters)")


def test_van_prefix_entries_merged():
    for raws in _both("van_prefix_entries.md"):
        # KNOWN: should be 7 entries; the 3 «van …» entries are each glued to the entry before them
        assert len(raws) == 4, raws
        assert raws[0].startswith("Tyler, T. R. (2006)") and "van Bork, R." in raws[0] and "van de Geer, S." in raws[0], raws
        assert raws[2].startswith("Taylor H. (1984)") and "van Ham M." in raws[2], raws
        assert not any(r.startswith("van ") for r in raws), raws
    print("KNOWN ISSUE van_prefix_entries: «- van Bork …», «- van de Geer …», «- van Ham …» merged into the entry before "
          "(both splitters)")


def test_entry_head_cut_mixed_name_order():
    for raws in _both("entry_head_cut_mixed_name_order.md"):
        # KNOWN: the second entry should start «Chernov, M., A. R. Gallant, …»; its head «Chernov, M., A. R.» is lost
        assert len(raws) == 3, raws
        assert raws[1].startswith("Gallant, E. Ghysels, and G. Tauchen (2003)"), raws
        assert not any("Chernov" in r for r in raws), raws
    print("KNOWN ISSUE entry_head_cut_mixed_name_order: «Chernov, M., A. R. Gallant, …» -> «Gallant, E. Ghysels, …» "
          "(both splitters)")


def test_consecutive_bullets_merged_pdf():
    from checker import one_step_check as osc
    from checker.run_context import RunContext
    ctx = RunContext(str(ROOT / "tests" / "fixtures" / "in_text" / "apa_en.pdf"))
    raws = [r["raw"] for r in osc.references(ctx, fallback=False)]
    # KNOWN: should be 10 entries; «Okafor, C. (2016) …» and «Lee, D., & Park, S. (2022) …» come out as one
    assert len(raws) == 9, len(raws)
    merged = [r for r in raws if r.startswith("Okafor, C. (2016)")]
    assert len(merged) == 1 and "Lee, D., & Park, S. (2022)" in merged[0], raws
    print("KNOWN ISSUE apa_en.pdf: «- Okafor …» + «- Lee & Park …» merged into one entry (main-flow splitter)")


if __name__ == "__main__":
    test_oneil_bullet()
    test_entry_lost_after_bullet_ampersand()
    test_econ_same_author_years()
    test_van_prefix_entries_merged()
    test_entry_head_cut_mixed_name_order()
    test_consecutive_bullets_merged_pdf()
    print("\nAll test_backlog_reflist_bullets.py checks passed (6 known issues still present).")
