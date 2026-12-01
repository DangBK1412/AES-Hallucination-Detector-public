"""
Test suite for citation_extractor.py -- focused on parse_references() and
the cascade inside _parse_section() (runs all 3 fallback strategies --
_parse_by_paragraph / _parse_apa / parse_unknown -- and keeps the result with
the MOST ENTRIES).

Doesn't use pytest (this repo doesn't declare pytest in requirements.txt and
has no pytest.ini/pyproject.toml) -- follows the existing convention of
test_pipeline5_cache.py / test_pipeline5_classification.py: plain functions +
assert, run via __main__.

SPLIT INTO 2 GROUPS:
  1. PASS -- CORRECT behavior, hard asserts, a failure stops the whole script (like
     the other tests in the repo).
  2. KNOWN ISSUES -- WRONG behavior found while writing this suite, but the
     logic was NOT fixed here (as requested). These tests assert the CURRENT
     BEHAVIOR (including what's wrong) in order to:
       (a) act as a "characterization test" -- if someone accidentally changes
           the current behavior (whether fixing it or breaking it further),
           the test raises an alarm instead of it drifting silently;
       (b) not crash the whole test file (1 failing assert stops the whole
           script in test files of this kind, like test_pipeline5_cache.py).
     EVERY test in this group has a docstring explaining CLEARLY what the
     correct behavior should be, and why it's currently wrong -- see the
     baseline report at the end of that conversation for full details.

     UPDATE 1: the known issue "mixed APA+IEEE causes data corruption" (bug G)
     HAS BEEN FIXED in citation_extractor.py::_parse_ieee() -- see
     test_mixed_apa_and_ieee_styles_fixed() (moved from KNOWN_ISSUE to
     PASS) + 2 new tests (test_mixed_apa_and_ieee_two_ieee_markers_stay_
     bounded, test_pure_ieee_list_unaffected_by_fix) in the PASS group.

     UPDATE 2: the bug G fix above in turn caused a real REGRESSION (found on real
     data, arXiv 1706.00933v7.md) -- the character class "[A-ZÀ-Ỹ]" used
     throughout the file (not just where it was just fixed) doesn't limit itself to
     uppercase, so a LOWERCASE Nordic accented letter (e.g. "ø" in "Sjøberg") was
     mistaken for the start of a new citation, cutting a real citation apart. FIXED
     (bug H): added _UPPER_EXT/_UP (REAL uppercase, filtered with str.isupper(),
     limited to the 3 relevant Unicode blocks instead of the overly wide original
     range) and replaced ALL 7 uses of "[A-ZÀ-Ỹ]" in the file. See
     test_nordic_diacritic_author_not_mistaken_for_new_citation().

     UPDATE 3: fix for bug I (section end boundary) -- find_reference_section()
     used to only find the START of the References section, never its END,
     swallowing a following Appendix/Acknowledgments into the last citation.
     FIXED: added a 2-layer mechanism (a markdown heading at the same/higher
     level + fallback keywords). See the 5 test_references_section_* tests in
     the PASS group.

     UPDATE 4: fix for bug J -- swallow-detection (APA_ITEM_SPLIT_PATTERN,
     SHARED by both _parse_apa() and _parse_ieee()) mistook a surname with a
     lowercase PREFIX (Dutch "van", German "von", French "de"/"der"...) for the
     start of a new citation -- found for real on 1706.00933v7.md, citation
     [10] "van Buuren, S. (2007)..." was cut off at "van ". FIXED: added
     _SURNAME_PREFIX_LOOKBEHIND (a NON-EXHAUSTIVE prefix list, lowercase only
     -- "Van Rossum, G.", a capitalized main surname, is still recognized
     correctly). See the 4 test_surname_prefix_* tests in the PASS group.

     UPDATE 5: fix for bug K -- YEAR_LOOSE_PATTERN (the fallback year extraction
     when there's no "(Year)" form) took the FIRST 19xx/20xx MATCH in the
     citation, but an IEEE citation of the form "..., pp. X-Y, YEAR." has PAGE
     NUMBERS (e.g. "pp. 1921-1934") that also fall in the 1900-2099 range and
     come BEFORE the real year -- found for real on 2609.12292v1.md, citation [7]
     "...pp. 1921-1934, 2017." was parsed as year="1921" (WRONG, that's a page
     number; the real year is 2017). FIXED: switched from .search() (the first
     match) to taking the LAST ELEMENT of finditer() -- an IEEE year is almost
     always the LAST 4-digit number before the citation's final period. See
     test_ieee_page_number_not_mistaken_for_year* in the PASS group.

     UPDATE 6: fix for bug O -- title extraction failed on a citation with NO
     title in quotation marks AND NO "(Year)." in parentheses (common in modern
     IEEE citations of books/tools, which italicize "_Title_" instead of quoting
     it and write a bare ", 2025." instead of "(2025)."). Both
     TITLE_QUOTED_PATTERN and TITLE_AFTER_YEAR_PATTERN failed, dropping to the
     "longest sentence" fallback -- which wrongly picked a URL/"Accessed: date"
     instead of the real title. Found for real: 2609.12012v1.md [5] Beck
     "Test Driven Development" had its title parsed as a URL fragment;
     2609.12190v1.md [1] Anthropic "Claude code" had its title parsed as
     "Accessed: ...". FIXED: added TITLE_ITALIC_AFTER_AUTHOR_PATTERN (recognizes
     "Author, _Title_" -- ONLY matches when the comma+italics fall within the
     first 60 characters of the citation, safely distinguishing it from the far
     more common "Author. Real title. _Journal_" form -- verified 0 false matches
     across all of output/*.md) + _FALLBACK_JUNK_PATTERN (filters
     URL/"[Online]"/"Available:"/"Accessed:" out of the fallback) + a 2-tier
     fallback length threshold (>15 first, >=4 if the first tier is empty). See
     the 6 test_italic_title_*/test_fallback_* tests in the PASS group.

     UPDATE 7: fix for bug R -- the "longest sentence" fallback (the last branch
     when every main pattern fails) wrongly picked the journal/conference/venue
     name instead of the real title, since a venue is OFTEN LONGER than the real
     title in characters. Found for real across 4 files (~63 citations):
     1706.00933v7.md (10), 2407.04657v1.md (~45), 2609.11303v1.md (6),
     2609.12190v1.md (2) -- e.g. [100] Yap & Sim "Comparisons of various types of
     normality tests" (47 characters, CORRECT) was skipped in favor of
     "_Journal of Statistical Computation and Simulation_ , _81_ , 2141-2155" (70
     characters, which is the journal name). FIXED: _pick_best_fallback_candidate()
     sorts candidates into 3 groups (title_like/venue_like/author_list_like),
     prefers title_like first, and ONLY falls back to venue_like/author_list_like
     when no title_like candidate is left (protecting the case of citing a
     book/chapter with NO separate title, e.g. 2407.04657v1.md #P14 -- where the
     italicized book title IS still the best choice). 2 known limitations, NOT
     forced into a fix: (a) a candidate of the form "Leftover author surname,
     editors, _Venue_" (doesn't start with "_", so isn't recognized as venue_like)
     -- e.g. #P49 -- is still picked wrongly; (b) a title ending in "?" instead of
     "." gets MERGED with the venue into one single candidate (a sentence-splitting
     boundary bug, different in nature from picking the wrong candidate) -- e.g.
     #P30/#P8. See test_fallback_prefers_real_title_over_venue_* in the PASS group.

     3 known issues remain UNFIXED: multiword-organization-author-merges,
     ocr-corrupted-characters, numbered-or-suffixed-header.

USAGE:
    python test_citation_extractor.py
"""

from citation_extractor import find_reference_section, parse_references

# =====================================================================
# 1. PASS -- CORRECT behavior, verified through the real parse_references()
# =====================================================================


def test_glued_citations_on_one_line_regression():
    """Bug F (fixed earlier): 2 citations glued together on EXACTLY 1 PHYSICAL
    LINE (no line break, no blank line between them), the 2nd citation's author
    is a DOMAIN NAME (no initial). Must split correctly into 2, each citation
    with the right author/year/title -- not just the right count."""
    sample = (
        "References\n\n"
        'Farenas, "Building a RAG Pipeline," Medium, Feb. 10, 2024. [Online]. '
        'THCS.TOANMATH.com, "Tai lieu va de thi Toan THCS mien phi," [Online]. '
        "Available: https://thcs.toanmath.com. [Accessed: May, 2026].\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected 2 citations, got {len(result)}: {result}"

    c1, c2 = result
    assert c1["raw"].startswith("Farenas,"), f"citation 1 author wrong: {c1['raw']!r}"
    assert c1["year"] == "2024", f"citation 1 year wrong: {c1['year']!r}"
    assert c1["title"] == "Building a RAG Pipeline", f"citation 1 title wrong: {c1['title']!r}"

    assert c2["raw"].startswith("THCS.TOANMATH.com,"), f"citation 2 author wrong: {c2['raw']!r}"
    assert c2["year"] == "2026", f"citation 2 year wrong: {c2['year']!r}"
    assert c2["title"] == "Tai lieu va de thi Toan THCS mien phi", f"citation 2 title wrong: {c2['title']!r}"
    assert c2["url"] == "https://thcs.toanmath.com", f"citation 2 url wrong: {c2['url']!r}"
    print("test_glued_citations_on_one_line_regression -- passed")


def test_glued_citations_coauthor_list_not_split_regression():
    """Bug F guard (fixed earlier): a valid MULTI-author list (initial + surname
    joined by commas/'and') must NOT be wrongly split into several citations,
    even though the LAST author + the quoted title look exactly like a new
    'single-name author' (e.g. "K. Toutanova, "BERT...")."""
    sample = (
        "References\n\n"
        'J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, "BERT: Pre-training '
        'of Deep Bidirectional Transformers," in Proc. NAACL-HLT, 2019.\n'
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected 1 citation (not split at 'Toutanova,'), got {len(result)}: {result}"
    c = result[0]
    assert c["year"] == "2019"
    assert c["title"] == "BERT: Pre-training of Deep Bidirectional Transformers"
    assert "Toutanova" in c["raw"] and "Devlin" in c["raw"], "co-author list got truncated"
    print("test_glued_citations_coauthor_list_not_split_regression -- passed")


def test_multiline_wrapped_citation():
    """A citation spanning several lines because the PDF wraps text (no blank
    line IN THE MIDDLE, only a blank line AFTER this citation) -- must be joined
    into EXACTLY 1 citation, not split into pieces at each wrapped line."""
    sample = (
        "References\n\n"
        "Smith, J., Johnson, K., & Williams, R. (2021). A comprehensive study\n"
        "on distributed systems and their applications in modern cloud\n"
        "infrastructure. Journal of Computer Science, 45(2), 123-145.\n\n"
        "Tran, V. (2022). Machine learning basics. AI Press.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected 2 citations, got {len(result)}: {result}"
    wrapped, second = result
    assert wrapped["year"] == "2021"
    assert wrapped["title"] == (
        "A comprehensive study on distributed systems and their applications "
        "in modern cloud infrastructure"
    ), f"wrapped title not reassembled correctly: {wrapped['title']!r}"
    assert second["year"] == "2022"
    assert second["title"] == "Machine learning basics"
    print("test_multiline_wrapped_citation -- passed")


def test_internal_blank_lines_within_one_citation_reassembled():
    """An UNUSUAL blank line IN THE MIDDLE of the parts of ONE citation (e.g.
    author+year, title, and journal name split into 3 separate 'paragraphs' by
    blank lines, though they're really a single citation) -- must still be
    joined correctly into 1 citation, not split into 3 fake citations."""
    sample = (
        "References\n\n"
        "Smith, J. (2020).\n\n"
        "A study on microservices architecture.\n\n"
        "Tech Journal.\n\n"
        "Tran, V. (2021). Deep learning basics. AI Journal.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected 2 citations (not 3+ from internal blank lines), got {len(result)}: {result}"
    c1, c2 = result
    assert c1["year"] == "2020"
    assert c1["title"] == "A study on microservices architecture", f"title not reassembled: {c1['title']!r}"
    assert c2["year"] == "2021"
    assert c2["title"] == "Deep learning basics"
    print("test_internal_blank_lines_within_one_citation_reassembled -- passed")


def test_no_year_doi_url_only_citation():
    """A citation with no year, no DOI, only a URL (e.g. an organization's
    website) -- must STILL be kept in the result (year=None is valid, not a
    reason to drop it), as long as the author is a single TOKEN (see known
    issue #1 about multi-word authors)."""
    sample = (
        "References\n\n"
        "Smith, J. (2020). A study on microservices architecture. Tech Journal.\n\n"
        'OpenAI, "API Reference Guide," [Online]. '
        "Available: https://platform.openai.com/docs.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected 2 citations, got {len(result)}: {result}"
    c1, c2 = result
    assert c1["year"] == "2020"
    assert c2["year"] is None, f"no-year citation should have year=None, got {c2['year']!r}"
    assert c2["doi"] is None
    assert c2["url"] == "https://platform.openai.com/docs"
    assert c2["title"] == "API Reference Guide"
    print("test_no_year_doi_url_only_citation -- passed")


def test_header_case_and_punctuation_variations():
    """A 'References'/'Tài liệu tham khảo' header in varying upper/lower case,
    possibly followed by ':' -- must be recognized in BOTH languages,
    case-insensitively."""
    variants = [
        "REFERENCES",
        "references",
        "References:",
        "Tài liệu tham khảo",
        "TÀI LIỆU THAM KHẢO",
    ]
    for header in variants:
        text = f"Essay body text here.\n\n{header}\n\nSmith, J. (2020). A study. Tech Journal.\n"
        section = find_reference_section(text)
        assert section, f"header variant {header!r} should be recognized but find_reference_section() returned empty"
        result = parse_references(text)
        assert len(result) == 1, f"header variant {header!r}: expected 1 citation, got {len(result)}"
    print("test_header_case_and_punctuation_variations -- passed")


# =====================================================================
# 2. KNOWN ISSUES -- currently WRONG behavior, FOUND while writing this suite.
#    NOT fixed here (as requested) -- asserts the CURRENT BEHAVIOR (including
#    what's wrong) as a characterization test; see each function's docstring
#    for what's CORRECT. A full summary report is at the end of that conversation.
# =====================================================================


def test_KNOWN_ISSUE_multiword_organization_author_merges_into_previous():
    """WRONG: a MULTI-WORD organization author (e.g. "OpenAI Documentation," --
    with a space between the 2 words) isn't recognized by ANY of the 3
    strategies as the start of a new citation (the "bare name" branch of
    AUTHOR_START_PATTERN / AUTHOR_START_INLINE_PATTERN only allows 1 continuous
    TOKEN, no spaces) -- so it gets wrongly glued onto the PREVIOUS citation.

    CORRECT WOULD BE: 3 separate citations (Smith 2020, Tran 2021, OpenAI
    Documentation with no year).

    CURRENTLY: only 2 "citations" come out, and the 2nd is a WRONG MERGE of
    Tran(2021) + OpenAI Documentation (the year wrongly taken as '2021' though
    it belongs to the OpenAI citation, the title wrongly taken as 'API Reference
    Guide' -- close, but that title actually belongs to a DIFFERENT citation).
    This is a REAL BUG (not hypothetical), verified directly."""
    sample = (
        "References\n\n"
        "Smith, J. (2020). A study on microservices architecture. Tech Journal.\n"
        "Tran, V. (2021). Deep learning for text classification. AI Journal.\n"
        'OpenAI Documentation, "API Reference Guide," [Online]. '
        "Available: https://platform.openai.com/docs.\n"
    )
    result = parse_references(sample)
    # CURRENT BEHAVIOR (WRONG): only 2 entries instead of 3 -- the 2nd entry is
    # a wrong merge of Tran(2021) and OpenAI Documentation.
    assert len(result) == 2, (
        f"[KNOWN ISSUE re-characterized] expected CURRENT (buggy) count of 2, "
        f"got {len(result)} -- behavior changed, re-check if this is a fix or a new regression: {result}"
    )
    merged = result[1]
    assert merged["year"] == "2021", "merged entry's year signature changed -- re-check"
    assert "OpenAI Documentation" in merged["raw"] and "Tran" in merged["raw"], (
        "merged entry's raw content signature changed -- re-check"
    )
    print("test_KNOWN_ISSUE_multiword_organization_author_merges_into_previous "
          "-- reproduced as expected (bug confirmed still present)")


def test_KNOWN_ISSUE_ocr_corrupted_characters_break_all_three_strategies():
    """WRONG: OCR-error characters in an author name -- a digit substituted for a
    letter (e.g. "Sm1th" instead of "Smith", a common l/i <-> 1 OCR error) or a
    Unicode replacement character (U+FFFD "�", which pymupdf4llm often emits when
    a font can't be decoded) -- breaks ALL 3 citation-splitting strategies:
      - parse_unknown: "Sm1th," matches NO branch of AUTHOR_START_PATTERN (the
        character class has no digits) -> DOESN'T recognize the first citation,
        returns 0 RESULTS.
      - _parse_apa: "Nguy�n," (with the replacement character) means
        APA_ITEM_SPLIT_PATTERN can't find the split point before the 2nd
        citation (the character class has no U+FFFD) -> merges 2 citations into 1.
      - _parse_by_paragraph: there's no blank line between them, so it already
        treats both as 1 paragraph -> merges into 1 (same count as _parse_apa,
        but for a different reason).

    CORRECT WOULD BE: 2 separate citations.

    CURRENTLY: only 1 citation comes out, MERGING BOTH into one. This is a REAL
    BUG, verified directly (not speculation) -- it matters in practice because
    OCR/font errors are COMMON with older/scanned academic PDFs."""
    sample = (
        "References\n\n"
        "Sm1th, J. (2020). A study on m1croserv1ces architecture — dat□ analysis. Tech Journal.\n"
        "Nguy�n, T. (2021). Deep learning for text classification. AI Journal.\n"
    )
    result = parse_references(sample)
    # CURRENT BEHAVIOR (WRONG): 1 entry merging both citations, instead of 2 entries.
    assert len(result) == 1, (
        f"[KNOWN ISSUE re-characterized] expected CURRENT (buggy) count of 1, "
        f"got {len(result)} -- behavior changed, re-check if this is a fix or a new regression: {result}"
    )
    assert "Sm1th" in result[0]["raw"] and "Nguy" in result[0]["raw"], (
        "merged entry's raw content signature changed -- re-check"
    )
    print("test_KNOWN_ISSUE_ocr_corrupted_characters_break_all_three_strategies "
          "-- reproduced as expected (bug confirmed still present)")


def test_mixed_apa_and_ieee_styles_fixed():
    """FIXED (bug G, previously a KNOWN ISSUE): if a reference list MIXES an
    IEEE-style citation ("[1] ...") with other APA-style citations right after
    it, _parse_ieee() now DETECTS ON ITS OWN when the last/only IEEE item (not
    bounded by a following "[n+1]" marker) has "swallowed" content that ISN'T
    its own -- by looking for an "Author, X. (Year)" start point
    (APA_ITEM_SPLIT_PATTERN) at a NON-ZERO POSITION in the body -- cuts the body
    right there, then runs the leftover through the normal cascade to recover
    the swallowed APA citations.

    Before the fix: only 1 citation came out, its year wrongly taken from
    Tran(2021) instead of its own 2020. After the fix: all 3 citations split
    correctly, years/titles all right, no more data leaking between citations."""
    sample = (
        "References\n\n"
        '[1] J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.\n\n'
        "Tran, V. (2021). A study on microservices architecture. Tech Journal.\n\n"
        "Nguyen, H. (2022). Cloud computing fundamentals. CS Press.\n"
    )
    result = parse_references(sample)
    assert len(result) == 3, f"expected 3 citations (1 IEEE + 2 APA), got {len(result)}: {result}"

    ieee, apa1, apa2 = result
    assert ieee["style"] == "IEEE"
    assert ieee["year"] == "2020", f"IEEE item's own year got contaminated: {ieee['year']!r}"
    assert ieee["title"] == "Deep Learning for Text Classification", f"IEEE title wrong: {ieee['title']!r}"
    # (Doesn't use the substring "Tran" -- "IEEE Trans. NLP" in this very item's
    # raw already contains "Tran" as part of "Trans.", giving a false positive.
    # Uses the full "Tran," (with the comma, exactly as it appears in the real
    # Tran citation) to avoid that.)
    assert "Tran," not in ieee["raw"] and "Nguyen," not in ieee["raw"], (
        f"IEEE item still swallowed unrelated APA content: {ieee['raw']!r}"
    )
    assert ieee["raw"] == 'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.', (
        f"IEEE item raw text unexpectedly changed: {ieee['raw']!r}"
    )

    assert apa1["style"] == "APA"
    assert apa1["year"] == "2021"
    assert apa1["title"] == "A study on microservices architecture"

    assert apa2["style"] == "APA"
    assert apa2["year"] == "2022"
    assert apa2["title"] == "Cloud computing fundamentals"
    print("test_mixed_apa_and_ieee_styles_fixed -- passed")


def test_mixed_apa_and_ieee_two_ieee_markers_stay_bounded():
    """An IEEE item IN THE MIDDLE (genuinely bounded by an [n+1] marker, not the
    last/only item) must not be affected by the swallow-detection logic added
    in the test above -- it still splits correctly as before, never cut wrongly."""
    sample = (
        "References\n\n"
        '[1] J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.\n'
        '[2] A. Nguyen, "Quantum NLP," Journal of Nonexistent Science, 2023.\n\n'
        "Tran, V. (2021). A study on microservices architecture. Tech Journal.\n"
    )
    result = parse_references(sample)
    assert len(result) == 3, f"expected 3 citations, got {len(result)}: {result}"
    ieee1, ieee2, apa = result
    assert ieee1["style"] == "IEEE" and ieee1["year"] == "2020"
    assert ieee2["style"] == "IEEE" and ieee2["year"] == "2023"
    assert apa["style"] == "APA" and apa["year"] == "2021"
    print("test_mixed_apa_and_ieee_two_ieee_markers_stay_bounded -- passed")


def test_pure_ieee_list_unaffected_by_fix():
    """Regression guard: a PURE IEEE list (no APA mixed in, like the existing
    Test 1 inside citation_extractor.py itself) must NOT be affected at all by
    the newly added swallow-detection logic."""
    sample = (
        "References\n\n"
        '[1] J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.\n'
        '[2] A. Nguyen and B. Tran, "A Completely Fabricated Study on Quantum NLP," '
        "Journal of Nonexistent Science, 2023.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected 2 citations, got {len(result)}: {result}"
    assert all(c["style"] == "IEEE" for c in result)
    assert result[0]["year"] == "2020"
    assert result[1]["year"] == "2023"
    assert result[1]["title"] == "A Completely Fabricated Study on Quantum NLP"
    print("test_pure_ieee_list_unaffected_by_fix -- passed")


def test_nordic_diacritic_author_not_mistaken_for_new_citation():
    """FIXED (bug H, a regression from the bug G fix): the character class
    "[A-ZÀ-Ỹ]" (the Unicode range À-Ỹ mixes BOTH upper- and lowercase letters from
    many languages) made a LOWERCASE Nordic-style accented letter ("ø", "å"...)
    following "& " in an IEEE co-author list get MISTAKEN for the start of a new
    citation -- found on REAL DATA (1706.00933v7.md, arXiv): citation [21]
    "Dyb˚a, T., Kampenes, V. B., & Sjøberg, D. I. (2006)..." was cut off in the
    middle of "Sjøberg" (right at the "ø") because the bug-G swallow-detection
    logic mistook "øberg, D. I. (2006)" for a new "Name, X. (Year)".

    This test uses the VERBATIM real citation that triggered the bug (the tail
    shortened for brevity) to make sure it's NO longer cut off, year/title are
    correct, and NO fake citation (#P...) is produced in between."""
    sample = (
        "References\n\n"
        '[20] Some Author. Some other paper. _Nature Human Behaviour_, _2_, 6–10, 2017.\n\n'
        "> [21] Dyb˚a, T., Kampenes, V. B., & Sjøberg, D. I. (2006). A systematic review "
        "of statistical power in software engineering experiments. "
        "_Information and Software Technology_ , _48_ , 745–755. \n\n"
        "> [22] Ernst, N. A. (2018). Bayesian hierarchical modelling for tailoring "
        "metric thresholds. In _Proceedings of the 15th International Conference on "
        "Mining Software Repositories_ MSR '18 (p. pp). Piscataway, NJ, USA: IEEE Press.\n"
    )
    result = parse_references(sample)
    assert len(result) == 3, f"expected exactly 3 citations (no extra fragment), got {len(result)}: {result}"

    c20, c21, c22 = result
    assert c20["id"] == "[20]" and c21["id"] == "[21]" and c22["id"] == "[22]", (
        f"unexpected ids (extra non-IEEE fragment got mixed in?): {[c['id'] for c in result]}"
    )
    assert c21["year"] == "2006", f"citation [21] year got lost/corrupted: {c21['year']!r}"
    assert c21["title"] == "A systematic review of statistical power in software engineering experiments", (
        f"citation [21] title got truncated mid-word: {c21['title']!r}"
    )
    assert "Sjøberg" in c21["raw"], f"citation [21] raw text got cut before 'Sjøberg': {c21['raw']!r}"
    assert c22["year"] == "2018" and "Ernst" in c22["raw"], "citation [22] unaffected sanity check failed"
    print("test_nordic_diacritic_author_not_mistaken_for_new_citation -- passed")


def test_references_section_stops_before_appendix_regression():
    """FIXED (bug I): find_reference_section() used to NOT find the section's
    END -- it cut from the References header to the END of the text, swallowing
    a following Appendix (very common in arXiv papers). Found for real on
    2609.12190v1.md: citation [22] (the last one, with no [23] after it)
    swallowed Appendix A/B/C, and its title was wrongly parsed as
    "run_complete" (a JSON field name from a prompt example in Appendix A).

    This test uses a SHORTENED version of the real structure (References as
    "##", Appendix A also as "##" right after) to confirm the section stops
    CORRECTLY before the Appendix, no longer swallowing unrelated content."""
    sample = (
        "## References\n\n"
        '[1] J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.\n'
        '[2] A. Nguyen, "Quantum NLP," Journal of Nonexistent Science, 2023.\n\n'
        "## A Evaluation Protocol\n\n"
        "We used field run_complete to track completion status in our prompt "
        "template, shown below for reference.\n"
    )
    section = find_reference_section(sample)
    assert "run_complete" not in section, (
        f"Appendix content leaked into References section: {section!r}"
    )
    assert "Evaluation Protocol" not in section

    result = parse_references(sample)
    assert len(result) == 2, f"expected exactly 2 citations (no Appendix fragment), got {len(result)}: {result}"
    c1, c2 = result
    assert c1["year"] == "2020" and c2["year"] == "2023"
    assert c2["title"] == "Quantum NLP", f"citation [2] title got corrupted by Appendix leak: {c2['title']!r}"
    print("test_references_section_stops_before_appendix_regression -- passed")


def test_references_section_stops_at_appendix_heading_keyword_form():
    """CORRECT: a paper with an Appendix after References, titled "Appendix A"
    (not caught by a separate Roman-numeral/letter mechanism, but by the
    heading-level mechanism itself -- since "Appendix A" here is written as a
    markdown heading at the same level as References). Confirms the Appendix
    content is cut off, NOT leaking into the last citation."""
    sample = (
        "## References\n\n"
        '[1] B. Lee, "Graph Neural Networks," ICLR, 2021.\n\n'
        "## Appendix A\n\n"
        "Extra proofs and derivations not needed for the main results.\n"
    )
    section = find_reference_section(sample)
    assert "Extra proofs" not in section

    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2021"
    assert "Extra proofs" not in result[0]["raw"]
    print("test_references_section_stops_at_appendix_heading_keyword_form -- passed")


def test_references_section_stops_at_acknowledgments():
    """CORRECT: a paper with Acknowledgments (not an Appendix) after References
    -- the keyword "Acknowledgments" is in the fallback mechanism's list
    (_SECTION_END_KEYWORD_PATTERN), applied even when that line has NO real
    markdown '#' in front of it (simulating pdf_to_md.py not producing a
    markdown heading for this section)."""
    sample = (
        "## References\n\n"
        '[1] C. Diaz, "Transfer Learning Survey," JMLR, 2019.\n\n'
        "Acknowledgments\n\n"
        "We thank our reviewers for their helpful feedback and suggestions.\n"
    )
    section = find_reference_section(sample)
    assert "reviewers" not in section

    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2019"
    assert "reviewers" not in result[0]["raw"]
    print("test_references_section_stops_at_acknowledgments -- passed")


def test_references_section_no_trailing_content_not_truncated():
    """CORRECT: a paper with NOTHING after References (References is the LAST
    part of the document, a VERY COMMON case) -- must keep the OLD behavior,
    cutting to the end of the text, NEVER clipping the last citation. This is
    the most important "no regression" test for bug I: if the end-boundary
    mechanism were too aggressive, it would BREAK the most common case instead
    of ONLY fixing the rare one (with an Appendix)."""
    sample = (
        "## References\n\n"
        '[1] D. Kim, "Efficient Transformers," NeurIPS, 2022.\n'
        '[2] E. Wong, "Robust Optimization," ICML, 2023.\n'
    )
    section = find_reference_section(sample)
    assert "Robust Optimization" in section, (
        f"last citation content missing -- section wrongly truncated: {section!r}"
    )

    result = parse_references(sample)
    assert len(result) == 2, f"expected exactly 2 citations (last one NOT truncated), got {len(result)}: {result}"
    assert result[1]["year"] == "2023"
    assert result[1]["title"] == "Robust Optimization"
    print("test_references_section_no_trailing_content_not_truncated -- passed")


def test_references_section_stops_at_first_of_multiple_trailing_sections():
    """CORRECT: a paper with SEVERAL extra parts after References (e.g. an
    Appendix followed by yet another part, e.g. "Ethics Statement") -- must stop
    at the FIRST heading it meets (Appendix), NEVER "eat into" both parts before
    cutting (too eager), and certainly never skip both (too lazy)."""
    sample = (
        "## References\n\n"
        '[1] F. Zhao, "Diffusion Models," CVPR, 2024.\n\n'
        "## Appendix A Proofs\n\n"
        "Lemma 1 proof goes here, omitted from main text for space.\n\n"
        "## Ethics Statement\n\n"
        "This work does not raise any ethical concerns.\n"
    )
    section = find_reference_section(sample)
    assert "Lemma 1 proof" not in section, "should stop at the FIRST trailing heading (Appendix), not swallow it"
    assert "ethical concerns" not in section

    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2024"
    assert "Lemma 1" not in result[0]["raw"] and "ethical" not in result[0]["raw"]
    print("test_references_section_stops_at_first_of_multiple_trailing_sections -- passed")


def test_surname_prefix_van_buuren_regression():
    """FIXED (bug J): a regression using the VERBATIM real citation that triggered
    the bug (1706.00933v7.md, IEEE citation [10]) -- a surname with a lowercase
    Dutch prefix "van" ("van Buuren, S. (2007)...") RIGHT AT THE START of IEEE
    citation [10]'s body was mistaken by _parse_ieee()'s swallow-detection for
    another APA citation "swallowed" inside, cutting [10]'s body down to just
    "van" and splitting the rest "Buuren, S. (2007)..." off into a separate FAKE
    citation (#P1).

    CORRECT WOULD BE: [10] is ONE single citation, not cut off, year/title
    correct, NO fake citation produced in between."""
    sample = (
        "References\n\n"
        "[9] Briggs, W. M. (2017). The substitute for p-values. "
        "_Journal of the American Statistical Association_ , _112_ , 897-898.\n\n"
        "[10] van Buuren, S. (2007). Multiple imputation of discrete and "
        "continuous data by fully conditional specification. "
        "_Statistical Methods in Medical Research_ , _16_ , 219-242.\n\n"
        "[11] Carver, J. C., Juristo, N., Baldassarre, M. T., & Vegas, S. (2014). "
        "Replications of software engineering experiments. "
        "_Empirical Software Engineering_ , _19_ , 267-276.\n"
    )
    result = parse_references(sample)
    assert len(result) == 3, f"expected exactly 3 citations (no #P... fragment from 'van'), got {len(result)}: {result}"

    c9, c10, c11 = result
    assert c9["id"] == "[9]" and c10["id"] == "[10]" and c11["id"] == "[11]", (
        f"unexpected ids (extra fragment mixed in?): {[c['id'] for c in result]}"
    )
    assert c10["year"] == "2007", f"citation [10] year got lost/corrupted: {c10['year']!r}"
    # Only checks that the title STARTS correctly with "Multiple imputation" (not
    # cut off at the start / replaced by "van" or empty) -- does NOT assert the
    # full string, since TITLE_AFTER_YEAR_PATTERN's fallback ("longest sentence")
    # depends on what comes AFTER the last period in the body (whether or not
    # "junk" like real page numbers follows) -- that's a different instance of
    # the already-known title-extraction issue from round A/B, NOT related to bug
    # J, out of scope here.
    assert c10["title"].startswith("Multiple imputation"), (
        f"citation [10] title got truncated/corrupted: {c10['title']!r}"
    )
    assert c10["raw"].startswith("van Buuren, S. (2007)"), (
        f"citation [10] raw text got cut before 'Buuren': {c10['raw'][:60]!r}"
    )
    print("test_surname_prefix_van_buuren_regression -- passed")


def test_surname_prefix_von_der_and_de_not_mistaken_for_new_citation():
    """CORRECT: not just "van" (the case actually found) but ALSO the other
    common prefixes (German "von", French "de") must be recognized correctly --
    making sure the fix doesn't just fit 1 specific case but covers the whole
    prefix list. Uses 2 consecutive APA citations (not IEEE) to directly exercise
    _parse_apa()'s .split(), the 2nd usage of APA_ITEM_SPLIT_PATTERN outside
    _parse_ieee()."""
    sample = (
        "References\n\n"
        "Smith, J. A. (2019). A baseline study on citation parsing. Tech Journal.\n\n"
        "von Neumann, J. (1958). The computer and the brain. Yale University Press.\n\n"
        "de la Cruz, M. (2021). Notes on Iberian surname prefixes. Linguistics Review.\n"
    )
    result = parse_references(sample)
    assert len(result) == 3, f"expected exactly 3 citations, got {len(result)}: {result}"

    von_c = next((c for c in result if "Neumann" in c["raw"]), None)
    assert von_c is not None, f"'von Neumann' citation missing/mis-split: {result}"
    assert von_c["raw"].startswith("von Neumann, J. (1958)"), (
        f"'von Neumann' citation got truncated at prefix: {von_c['raw'][:60]!r}"
    )
    assert von_c["year"] == "1958"

    de_c = next((c for c in result if "Cruz" in c["raw"]), None)
    assert de_c is not None, f"'de la Cruz' citation missing/mis-split: {result}"
    assert de_c["raw"].startswith("de la Cruz, M. (2021)"), (
        f"'de la Cruz' citation got truncated at prefix: {de_c['raw'][:60]!r}"
    )
    assert de_c["year"] == "2021"
    print("test_surname_prefix_von_der_and_de_not_mistaken_for_new_citation -- passed")


def test_surname_prefix_capitalized_van_rossum_still_recognized():
    """CORRECT (guarding the reverse risk, requirement item 3): a CAPITALIZED
    "Van" is a MAIN surname (not a prefix -- e.g. Dutch/South African names
    capitalize "Van" at the start, or the surname doesn't really use a prefix)
    and MUST STILL be recognized as the start of a new citation as usual -- the
    bug J fix ONLY excludes LOWERCASE prefixes, it must not loosen things so
    much that a REAL citation gets missed."""
    sample = (
        "References\n\n"
        "Smith, J. A. (2019). A baseline study. Tech Journal.\n\n"
        "Van Rossum, G. (1991). Python programming language design. CWI Report.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, f"expected exactly 2 citations ('Van Rossum' must be its own citation), got {len(result)}: {result}"

    vr = next((c for c in result if "Rossum" in c["raw"]), None)
    assert vr is not None
    assert vr["raw"].startswith("Van Rossum, G. (1991)"), (
        f"'Van Rossum' citation got merged into previous one instead of starting new: {vr['raw'][:60]!r}"
    )
    assert vr["year"] == "1991"
    print("test_surname_prefix_capitalized_van_rossum_still_recognized -- passed")


def test_surname_prefix_unrelated_occurrence_does_not_disable_split():
    """CORRECT: a prefix (e.g. "van"/"de") appearing ANYWHERE INSIDE a citation's
    body (not RIGHT BEFORE a "Surname, Initial. (Year)" form) must NOT wrongly
    switch off swallow-detection for other cases -- the bug J lookbehind only
    excludes the EXACT POSITION right before a suspected split point, it must
    not affect the whole sentence."""
    sample = (
        "References\n\n"
        "Nguyen, T. (2020). A study conducted at the University of van der Waals forces. "
        "Physics Education Journal.\n\n"
        "Tran, V. (2022). A study on microservices. Tech Journal.\n"
    )
    result = parse_references(sample)
    assert len(result) == 2, (
        f"'van der' appearing mid-title must NOT suppress the real split point "
        f"before 'Tran, V. (2022)', got {len(result)}: {result}"
    )
    ids_raw = [c["raw"][:40] for c in result]
    assert any(r.startswith("Nguyen, T. (2020)") for r in ids_raw), ids_raw
    assert any(r.startswith("Tran, V. (2022)") for r in ids_raw), ids_raw
    print("test_surname_prefix_unrelated_occurrence_does_not_disable_split -- passed")


def test_ieee_page_number_not_mistaken_for_year_range_regression():
    """FIXED (bug K): a regression using the VERBATIM real citation that triggered
    the bug (2609.12292v1.md, IEEE citation [7]) -- the common IEEE form "...,
    vol. X, no. Y, pp. A-B, YEAR." has PAGE NUMBERS (the range "pp. 1921-1934")
    that fall right in the same 1900-2099 range as a year, and come BEFORE the
    real year in the string -- YEAR_LOOSE_PATTERN.search() (taking the FIRST
    match) wrongly caught "1921" (the range's first page) as the year, instead
    of "2017" (the real year, at the END).

    CORRECT WOULD BE: year="2017" (the LAST 4-digit number before the
    citation's final period), not "1921"."""
    sample = (
        "References\n\n"
        '[7] M. Salazar, P. Elbert, S. Ebbesen, C. Bussi, and C. H. Onder, '
        '"Time-optimal control policy for a hybrid electric race car," '
        "_IEEE Transactions on Control Systems Technology_ , vol. 25, no. 6, "
        "pp. 1921-1934, 2017.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2017", (
        f"year got mistaken for page number (expected '2017', got page-range "
        f"artifact): {result[0]['year']!r}"
    )
    print("test_ieee_page_number_not_mistaken_for_year_range_regression -- passed")


def test_ieee_single_page_number_not_mistaken_for_year():
    """CORRECT: not just a page range "X-Y" (the case actually found) but ALSO a
    SINGLE page number (not a range) in the 1900-2099 range must not be mistaken
    for the year -- making sure the fix covers this form too, not just 1
    specific shape (a hyphenated range)."""
    sample = (
        "References\n\n"
        '[3] A. Author, "A study on control theory," '
        "_Journal of Control_ , vol. 10, p. 1987, 2015.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2015", (
        f"single page number '1987' got mistaken for year instead of the "
        f"real year '2015': {result[0]['year']!r}"
    )
    print("test_ieee_single_page_number_not_mistaken_for_year -- passed")


def test_ieee_access_date_after_year_not_mistaken_for_year():
    """FIXED (bug K, a sub-regression found WHILE verifying the fix on real data)
    -- 2609.12190v1.md has 4 citations of the form "Author. Name. `url` , YEAR.
    Accessed: YYYY-MM-DD." (the web-page access year, NOT the publication year,
    coming AFTER the real publication year). Simply "taking the LAST match" (the
    initial fix direction for the pp. X-Y case) would wrongly catch the access
    year as the publication year -- e.g. "...`https://openai.com/codex` , 2025.
    Accessed: 2026-07-09." would be parsed as year="2026" (WRONG, that's the
    access year; the real year is 2025).

    CORRECT WOULD BE: year="2025" -- skip any match right after the keyword
    "Accessed"/"accessed" when picking the remaining match NEAREST THE END."""
    sample = (
        "References\n\n"
        "[2] OpenAI. Openai codex. `https://openai.com/codex` , 2025. "
        "Accessed: 2026-07-09.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2025", (
        f"access-date year got mistaken for publication year: {result[0]['year']!r}"
    )
    print("test_ieee_access_date_after_year_not_mistaken_for_year -- passed")


def test_apa_year_extraction_unaffected_by_page_number_fix():
    """CORRECT: the bug K fix ONLY changes the FALLBACK branch (YEAR_LOOSE_PATTERN,
    used when there's no "(Year)" form). An APA citation uses YEAR_PATTERN
    (strict, requires parentheses) first and is NOT affected at all by this
    change, even when the APA citation itself also contains another number in
    the 1900-2099 range at the end (e.g. an article's page) -- because
    YEAR_PATTERN takes priority and matches BEFORE falling to the fixed loose
    branch."""
    sample = (
        "References\n\n"
        "Smith, J. A. (2007). A study on statistical methods. "
        "_Journal of Statistics_ , _16_ , 1955-1978.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["year"] == "2007", (
        f"APA citation year extraction got disturbed by bug K fix (should "
        f"still use the strict '(Year)' match, unaffected by page numbers "
        f"at the end): {result[0]['year']!r}"
    )
    print("test_apa_year_extraction_unaffected_by_page_number_fix -- passed")


def test_italic_title_beck_regression():
    """FIXED (bug O): a regression using the VERBATIM real citation that triggered
    the bug (2609.12012v1.md, citation [5]) -- a classic book "Author, _Title_.
    Publisher, Year." (no quotes, no "(Year)." in parentheses) AND a URL
    "[Online]. Available: ..." right after -- the OLD fallback wrongly picked a
    URL fragment cut at a domain-name period as the "title".

    CORRECT WOULD BE: title = "Test Driven Development: By Example" (from
    TITLE_ITALIC_AFTER_AUTHOR_PATTERN, NOT the URL)."""
    sample = (
        "References\n\n"
        "[5] K. Beck, _Test Driven Development: By Example_ . Addison-Wesley "
        "Professional, 2003. [Online]. Available: "
        "https://www.informit.com/store/test-driven-development-by-example-9780321146533\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Test Driven Development: By Example", (
        f"title got parsed as URL junk instead of the real title: {result[0]['title']!r}"
    )
    assert result[0]["year"] == "2003"
    print("test_italic_title_beck_regression -- passed")


def test_italic_title_anthropic_accessed_date_regression():
    """FIXED (bug O): a regression using the VERBATIM real citation that triggered
    the bug (2609.12190v1.md, citation [1]) -- a software-tool citation "Author.
    Title. `URL` , Year. Accessed: DATE." -- the title is PLAIN TEXT (not
    italicized, not quoted), too SHORT (under the fallback's old 15-character
    threshold) so it got filtered out entirely, and the OLD fallback ended up
    picking "Accessed: date" as the "title".

    CORRECT WOULD BE: title = "Claude code" (from the junk-filtered fallback +
    the 2-tier threshold, NOT "Accessed: ...")."""
    sample = (
        "References\n\n"
        "[1] Anthropic. Claude code. `https://www.anthropic.com/claude-code` , "
        "2025. Accessed: 2026-07-09.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Claude code", (
        f"title got parsed as 'Accessed: ...' junk instead of the real title: {result[0]['title']!r}"
    )
    assert result[0]["year"] == "2025"
    print("test_italic_title_anthropic_accessed_date_regression -- passed")


def test_italic_title_pure_no_url():
    """CORRECT: a simple "Author, _Title_." form, WITHOUT a URL/Accessed --
    making sure TITLE_ITALIC_AFTER_AUTHOR_PATTERN works correctly even when the
    junk-filtering step isn't needed (keeping the 2 mechanisms separate:
    italic-title recognition vs. fallback junk filtering)."""
    sample = (
        "References\n\n"
        "[1] Y. Lincoln and E. Guba, _Naturalistic Inquiry_. Sage Publications, 1985.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Naturalistic Inquiry", f"unexpected title: {result[0]['title']!r}"
    print("test_italic_title_pure_no_url -- passed")


def test_fallback_junk_filter_does_not_grab_accessed_date_without_italic():
    """CORRECT: a citation with a URL + "Accessed:" whose title is NOT italicized
    AND doesn't match the "Author, _Title_" form (e.g. the title sits somewhere
    else, not right after the first comma) -- must still filter the
    URL/Accessed out of the fallback, never mistaking "Accessed: date" for the
    title even though no italic pattern matches."""
    sample = (
        "References\n\n"
        "[3] W3C. Web Content Accessibility Guidelines (WCAG). "
        "https://www.w3.org/WAI/standards-guidelines/wcag/ , 2023. "
        "Accessed: 2026-01-15.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    title = result[0]["title"]
    assert "Accessed" not in title, f"title still contains 'Accessed:' junk: {title!r}"
    assert "w3.org" not in title and "https" not in title, f"title still contains URL junk: {title!r}"
    print("test_fallback_junk_filter_does_not_grab_accessed_date_without_italic -- passed")


def test_italic_title_does_not_misfire_on_journal_name_italic():
    """CORRECT (guarding the reverse risk, requirement item 4): the FAR MORE
    COMMON citation form "Author. Real title. _Journal Name_ , vol, pages."
    (where the italics ARE THE JOURNAL NAME, NOT the title) -- TITLE_ITALIC_AFTER_
    AUTHOR_PATTERN must NOT match wrongly (since the punctuation before "_" here
    is a PERIOD, not a COMMA, and it's more than 60 characters from the start of
    the citation) -- the title must still be the PLAIN SENTENCE before it, not
    the journal name."""
    sample = (
        "References\n\n"
        "> [1] Ampatzoglou, A., Chatzigeorgiou, A., Charalampidou, S., & Avgeriou, "
        "P. (2015). The effect of GoF design patterns on stability: A case study. "
        "_IEEE Transactions on Software Engineering_ , _41_ , 781-802. \n\n>\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    title = result[0]["title"]
    assert "IEEE Transactions" not in title, (
        f"italic JOURNAL name got mistaken for the title: {title!r}"
    )
    assert "GoF design patterns" in title or title == (
        "The effect of GoF design patterns on stability: A case study"
    ), f"unexpected title: {title!r}"
    print("test_italic_title_does_not_misfire_on_journal_name_italic -- passed")


def test_fallback_junk_filter_does_not_disturb_existing_passing_titles():
    """CORRECT (guarding the reverse risk): a citation whose title was ALREADY
    parsed correctly before (no URL, no Accessed, no italic-after-author) must
    stay UNCHANGED, unaffected by the new pattern priority order or the newly
    added fallback-filtering step."""
    sample = (
        "References\n\n"
        'J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.\n'
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Deep Learning for Text Classification", (
        f"previously-correct quoted-title citation got disturbed: {result[0]['title']!r}"
    )
    print("test_fallback_junk_filter_does_not_disturb_existing_passing_titles -- passed")


def test_fallback_prefers_real_title_over_venue_yap_sim_regression():
    """FIXED (bug R): a regression using the VERBATIM real citation that triggered
    the bug (1706.00933v7.md, citation [100]) -- the correct title "Comparisons
    of various types of normality tests" (47 characters) was skipped in favor of
    the journal name "_Journal of Statistical Computation and Simulation_ ,
    _81_ , 2141-2155" (70 characters, longer). The source was verified REAL via an
    independent lookup (DOI 10.1080/00949655.2010.520163) -- a REAL source that
    was wrongly tagged 'Fabricated source' purely because of the wrong title,
    unrelated to the API."""
    sample = (
        "References\n\n"
        "[100] Yap, B. W., & Sim, C. H. (2011). Comparisons of various types "
        "of normality tests. _Journal of Statistical Computation and "
        "Simulation_ , _81_ , 2141-2155. \n\n-\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Comparisons of various types of normality tests", (
        f"title got the journal name instead of the real title: {result[0]['title']!r}"
    )
    print("test_fallback_prefers_real_title_over_venue_yap_sim_regression -- passed")


def test_fallback_prefers_real_title_over_venue_conference_leadin():
    """FIXED (bug R): a venue of the form "In _Conference Name_ , pages X-Y" (with
    an "In " prefix before the "_") -- the most common case in 2407.04657v1.md
    (~45/63 cases). Must still be recognized as venue_like despite the "In "
    prefix before the italics."""
    sample = (
        "References\n\n"
        "1. Md. Abdullah Al Alamin, Sanjay Malakar. An empirical study of "
        "developer discussions on low-code software development challenges. "
        "In _18th IEEE/ACM International Conference on Mining Software "
        "Repositories, MSR 2021, Madrid, Spain, May 17-19, 2021_ , pages 46-57.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == (
        "An empirical study of developer discussions on low-code software development challenges"
    ), f"unexpected title: {result[0]['title']!r}"
    print("test_fallback_prefers_real_title_over_venue_conference_leadin -- passed")


def test_fallback_prefers_real_title_over_venue_and_author_list():
    """FIXED (bug R): 1 citation with ALL 3 candidate types (an author list, the
    real title, the journal name) -- must pick the real title CORRECTLY,
    unaffected by the order/length of the other 2 types. Uses the real case
    2407.04657v1.md #P37 (shortened)."""
    sample = (
        "References\n\n"
        "37. Andre N. Meyer, Earl T. Barr, Christian Bird, and Thomas "
        "Zimmermann. Today was a good day: The daily life of software "
        "developers. _IEEE Transactions on Software Engineering_ , "
        "47(5):863-880, 2021.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "Today was a good day: The daily life of software developers", (
        f"unexpected title: {result[0]['title']!r}"
    )
    print("test_fallback_prefers_real_title_over_venue_and_author_list -- passed")


def test_fallback_bullet_numbered_reference_list_regression():
    """FIXED during verification (a secondary bug found: a lone "-" from markdown
    bullet formatting "- **2** Author..." was wrongly counted as a lowercase
    "word", diluting the author list's own capitalization ratio below the 85%
    threshold, so it got WRONGLY classified as title_like and was still picked
    over the real title). Uses the real case 2609.11303v1.md #P2 (shortened)."""
    sample = (
        "References\n\n"
        "- **2** Eduard Frankford, Clemens Sauerwein, Patrick Bassner, Stephan "
        "Krusche, and Ruth Breu. AI-Tutoring in Software Engineering Education. "
        "In _Proceedings of the 46th International Conference on Software "
        "Engineering: Software Engineering Education and Training_ , pages 309-319, 2024.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    assert result[0]["title"] == "AI-Tutoring in Software Engineering Education", (
        f"unexpected title: {result[0]['title']!r}"
    )
    print("test_fallback_bullet_numbered_reference_list_regression -- passed")


def test_fallback_falls_back_to_venue_when_no_real_title_exists():
    """CORRECT (guarding the reverse risk -- must NOT blindly drop every candidate
    starting with "_"): a citation of a BOOK/BOOK CHAPTER with no separate
    article title -- the ONLY "title-looking" candidate IS the italicized BOOK
    TITLE. Blindly dropping every venue_like candidate would LOSE this
    information, leaving only the author list (worse). Uses the real case
    2407.04657v1.md #P14 (shortened)."""
    sample = (
        "References\n\n"
        "14. Steve Easterbrook, Janice Singer, Margaret-Anne Storey, and "
        "Daniela Damian. _Selecting Empirical Methods for Software "
        "Engineering Research_ , pages 285-311. Springer London, London, 2008.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    title = result[0]["title"]
    assert "Selecting Empirical Methods for Software Engineering Research" in title, (
        f"should fall back to the book title (best available candidate), got: {title!r}"
    )
    assert "Easterbrook" not in title, (
        f"should NOT fall back all the way to bare author names when a venue-like "
        f"candidate exists: {title!r}"
    )
    print("test_fallback_falls_back_to_venue_when_no_real_title_exists -- passed")


def test_KNOWN_ISSUE_venue_candidate_with_leftover_author_fragment_not_detected():
    """KNOWN ISSUE (bug R, not fixed within this scope -- clearly reported): a
    candidate of the form "Leftover author surname, editors, _Venue_" -- does NOT
    start with "_" (it starts with an author fragment left over from the earlier
    sentence-splitting step) so it is NOT classified as venue_like, and still
    gets wrongly picked as the title. Uses the real case 2407.04657v1.md #P49
    (shortened). This test records the CURRENT (WRONG) BEHAVIOR as a
    characterization test -- if someone happens to fix this case, the test
    raises an alarm so it gets updated, rather than drifting silently."""
    sample = (
        "References\n\n"
        "49. Carolyn B. Seaman. Qualitative methods. In Forrest Shull, Janice "
        "Singer, and Dag I. K. Sjøberg, editors, _Guide to Advanced Empirical "
        "Software Engineering_ , pages 35-62. Springer, 2008.\n"
    )
    result = parse_references(sample)
    assert len(result) == 1, f"expected exactly 1 citation, got {len(result)}: {result}"
    title = result[0]["title"]
    # CURRENT BEHAVIOR (WRONG): still picks the candidate mixing the leftover
    # author name + venue, NOT "Qualitative methods" (the real title).
    assert "Qualitative methods" not in title, (
        f"[KNOWN ISSUE re-characterized] this case now parses correctly "
        f"(title={title!r}) -- behavior changed, re-check if this is a fix"
    )
    print("test_KNOWN_ISSUE_venue_candidate_with_leftover_author_fragment_not_detected "
          "-- reproduced as expected (bug confirmed still present)")


def test_KNOWN_ISSUE_suffixed_header_not_recognized():
    """WRONG: REFERENCES_HEADER_PATTERN requires the WHOLE LINE (after stripping markdown noise) to be ONLY the header
    keyword, so a trailing suffix ("References (cont'd)") is NOT recognized as a header and find_reference_section()
    returns empty.
    3A-7 (v2) fix 3: the NUMBERED variants ("1. References", "IV. TÀI LIỆU THAM KHẢO") of this former known issue are
    fixed — checked in test_numbered_header_recognized below; only the suffixed one is still characterized here."""
    text = "Essay body text.\n\nReferences (cont'd)\n\nSmith, J. (2020). A study. Tech Journal.\n"
    section = find_reference_section(text)
    assert section == "", (
        f"[KNOWN ISSUE re-characterized] header 'References (cont'd)' now IS recognized "
        f"(section={section!r}) -- behavior changed, re-check if this is a fix"
    )
    print("test_KNOWN_ISSUE_suffixed_header_not_recognized -- reproduced as expected (bug confirmed still present)")


def test_numbered_header_recognized():
    """3A-7 (v2) fix 3: a numbered header ("1. References", "IV. TÀI LIỆU THAM KHẢO") is recognized; the section starts
    right after it."""
    for header in ("1. References", "IV. TÀI LIỆU THAM KHẢO"):
        text = f"Essay body text.\n\n{header}\n\nSmith, J. (2020). A study. Tech Journal.\n"
        section = find_reference_section(text)
        assert section.strip() == "Smith, J. (2020). A study. Tech Journal.", (header, section)
    print("test_numbered_header_recognized -- pass")


if __name__ == "__main__":
    print("=== PASS: verified-correct behavior ===")
    test_glued_citations_on_one_line_regression()
    test_glued_citations_coauthor_list_not_split_regression()
    test_multiline_wrapped_citation()
    test_internal_blank_lines_within_one_citation_reassembled()
    test_no_year_doi_url_only_citation()
    test_header_case_and_punctuation_variations()
    test_mixed_apa_and_ieee_styles_fixed()
    test_mixed_apa_and_ieee_two_ieee_markers_stay_bounded()
    test_pure_ieee_list_unaffected_by_fix()
    test_nordic_diacritic_author_not_mistaken_for_new_citation()
    test_references_section_stops_before_appendix_regression()
    test_references_section_stops_at_appendix_heading_keyword_form()
    test_references_section_stops_at_acknowledgments()
    test_references_section_no_trailing_content_not_truncated()
    test_references_section_stops_at_first_of_multiple_trailing_sections()
    test_surname_prefix_van_buuren_regression()
    test_surname_prefix_von_der_and_de_not_mistaken_for_new_citation()
    test_surname_prefix_capitalized_van_rossum_still_recognized()
    test_surname_prefix_unrelated_occurrence_does_not_disable_split()
    test_ieee_page_number_not_mistaken_for_year_range_regression()
    test_ieee_single_page_number_not_mistaken_for_year()
    test_ieee_access_date_after_year_not_mistaken_for_year()
    test_apa_year_extraction_unaffected_by_page_number_fix()
    test_italic_title_beck_regression()
    test_italic_title_anthropic_accessed_date_regression()
    test_italic_title_pure_no_url()
    test_fallback_junk_filter_does_not_grab_accessed_date_without_italic()
    test_italic_title_does_not_misfire_on_journal_name_italic()
    test_fallback_junk_filter_does_not_disturb_existing_passing_titles()
    test_fallback_prefers_real_title_over_venue_yap_sim_regression()
    test_fallback_prefers_real_title_over_venue_conference_leadin()
    test_fallback_prefers_real_title_over_venue_and_author_list()
    test_fallback_bullet_numbered_reference_list_regression()
    test_fallback_falls_back_to_venue_when_no_real_title_exists()

    print("\n=== KNOWN ISSUES: characterization tests for confirmed bugs (NOT fixed) ===")
    test_KNOWN_ISSUE_multiword_organization_author_merges_into_previous()
    test_KNOWN_ISSUE_ocr_corrupted_characters_break_all_three_strategies()
    test_KNOWN_ISSUE_suffixed_header_not_recognized()
    test_numbered_header_recognized()
    test_KNOWN_ISSUE_venue_candidate_with_leftover_author_fragment_not_detected()

    print("\nAll citation_extractor.py tests ran (35 pass, 4 known-issue characterization).")
