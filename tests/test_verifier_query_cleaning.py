"""
Tests for the bug L FIX (verifier.py): the title used to query CrossRef/arXiv/
Google Scholar still had italic markdown characters ("_..._"/"*...*"/
"`...`") and a glued-on edition suffix ("(3rd ed.)"/"(2nd ed.)"), degrading
CrossRef's relevance ranking, so a REAL source (classic books: Gelman,
Krippendorff, McElreath, Pearl...) got wrongly tagged "Fabricated source". See
_clean_search_query() in verifier.py.

Doesn't use pytest, following the plain-function + assert convention of
test_citation_extractor.py / test_pipeline5_cache.py -- run via __main__.

ONLY tests _clean_search_query() (a pure function, no real API call) + confirms
verify_citation() passes the CLEANED query to search_crossref/arxiv/scholar
(mocking those 3 functions -- no real API call, no slow real SBERT model load).
Does NOT test rows=3/the fuzzy algorithm/arXiv ID recognition -- out of this
fix's scope.

UPDATE (bug M FIX): after the bug L fix, the Gelman [32] case still didn't find
the right candidate because the query only had the title, no author name, and
rows=3 was too small. Added _extract_first_author_surname() + rows raised 3->8
-- see the 5 tests test_first_author_*/test_crossref_query_includes_author*/
test_rows_increased* below. The author name is ONLY added to the CrossRef query
(NOT arXiv -- arXiv uses "ti:\"...\"" to search the title FIELD specifically,
and adding the author name would skew the results rather than improve them).

USAGE:
    python test_verifier_query_cleaning.py
"""

import verifier as v


# =====================================================================
# 1. _clean_search_query() -- a pure function, no API call
# =====================================================================

def test_clean_search_query_gelman_regression():
    """A regression using the VERBATIM real case found: citation [32] Gelman et
    al.'s title, after extraction by citation_extractor.py, still had
    "_..._ . (3rd ed.)" -- sent straight to CrossRef it degraded the ranking, and
    the right candidate wasn't found within rows=3 (verified: the clean query
    "Bayesian data analysis Gelman" finds the book as #1 immediately, the dirty
    query doesn't).

    CORRECT WOULD BE: after cleaning, the query has NO "_" and NO glued-on
    edition suffix."""
    dirty = "_Bayesian data analysis_ . (3rd ed.)"
    cleaned = v._clean_search_query(dirty)
    assert "_" not in cleaned, f"underscore markdown marker still present: {cleaned!r}"
    assert "ed." not in cleaned.lower(), f"edition suffix still present: {cleaned!r}"
    assert "3rd" not in cleaned, f"edition suffix still present: {cleaned!r}"
    assert cleaned == "Bayesian data analysis", f"unexpected cleaned query: {cleaned!r}"
    print("test_clean_search_query_gelman_regression -- passed")


def test_clean_search_query_krippendorff_regression():
    """A regression using the VERBATIM 2nd real case found (citation [55]
    Krippendorff) -- NO edition suffix (unlike the Gelman case), only "_..._"
    markdown around the whole title, but still enough to degrade CrossRef's
    ranking."""
    dirty = "_Content Analysis: An Introduction to Its Methodology_"
    cleaned = v._clean_search_query(dirty)
    assert "_" not in cleaned, f"underscore markdown marker still present: {cleaned!r}"
    assert cleaned == "Content Analysis: An Introduction to Its Methodology", (
        f"unexpected cleaned query: {cleaned!r}"
    )
    print("test_clean_search_query_krippendorff_regression -- passed")


def test_clean_search_query_pearl_edition_suffix_variant():
    """A 3rd case found when surveying output/*.md more widely (not just the 2
    original cases) -- citation [74] Pearl also has the form "_..._ . (2nd ed.)",
    confirming the fix covers ANOTHER edition variant (2nd, not just 3rd), not
    just one specific number."""
    dirty = "_Causality: Models, reasoning and inference_ . (2nd ed.)"
    cleaned = v._clean_search_query(dirty)
    assert "_" not in cleaned
    assert "2nd" not in cleaned and "ed." not in cleaned.lower()
    assert cleaned == "Causality: Models, reasoning and inference", f"unexpected: {cleaned!r}"
    print("test_clean_search_query_pearl_edition_suffix_variant -- passed")


def test_clean_search_query_asterisk_italic_variant():
    """CORRECT: "*...*"-style italic markdown (a single *, unlike pymupdf4llm's
    "_..._") must also be cleaned -- found when surveying output/*.md more widely
    (output.md uses this style instead of underscores), NOT limited to just the
    2 original underscore cases."""
    dirty = "*Rethinking teacher education: Teacher education in the knowledge age*"
    cleaned = v._clean_search_query(dirty)
    assert "*" not in cleaned, f"asterisk markdown marker still present: {cleaned!r}"
    assert cleaned == "Rethinking teacher education: Teacher education in the knowledge age"
    print("test_clean_search_query_asterisk_italic_variant -- passed")


def test_clean_search_query_backtick_leftover():
    """CORRECT: a backtick "`" (usually around a URL/code in a citation with a
    link, found on 2609.12190v1.md when the title was wrongly extracted along
    with the URL) must also be cleaned."""
    dirty = "com/claude-code` , 2025"
    cleaned = v._clean_search_query(dirty)
    assert "`" not in cleaned, f"backtick still present: {cleaned!r}"
    print("test_clean_search_query_backtick_leftover -- passed")


def test_clean_search_query_normal_title_unchanged():
    """CORRECT (guarding the reverse risk): a REAL title with NO markdown/edition
    junk (the most common case -- already covered for ordinary IEEE/APA
    citations) must stay UNCHANGED, with nothing cut or altered."""
    clean_title = "A study on microservices"
    result = v._clean_search_query(clean_title)
    assert result == clean_title, f"normal title got altered: {result!r} (expected unchanged {clean_title!r})"
    print("test_clean_search_query_normal_title_unchanged -- passed")


# =====================================================================
# 2. verify_citation() passes the CLEANED query to search_crossref/
#    arxiv/scholar (those 3 functions mocked -- NO real API call, NO real
#    SBERT model load -- uses a minimal fake checker).
# =====================================================================

class _FakeSimilarityResult:
    def __init__(self, score, is_match):
        self.score = score
        self.is_match = is_match


class _FakeChecker:
    """A minimal fake TextSimilarityChecker -- just enough interface for what
    verify_citation() calls (fuzzy_match_title, the threshold fields), WITHOUT
    loading the real SBERT model -- this test only cares whether the query SENT
    to search_crossref/arxiv/scholar is clean, not the final fuzzy/semantic
    result."""
    fuzzy_threshold = 85.0
    semantic_threshold = 0.55
    needs_verification_threshold = 60.0

    def fuzzy_match_title(self, cited_title, candidate_titles):
        return _FakeSimilarityResult(score=0.0, is_match=False)


def test_verify_citation_passes_cleaned_query_to_search_functions():
    """CORRECT: verify_citation() must call search_crossref()/search_arxiv()/
    search_google_scholar() WITH THE CLEANED QUERY (no "_"/edition suffix), BUT
    the citation["title"] shown to the instructor stays VERBATIM (unchanged) --
    confirming the fix's approach of "separating the search-query variable from
    the display title" (not changing _extract_common_fields())."""
    received_titles = {"crossref": None, "arxiv": None, "scholar": None}

    def fake_search_crossref(title, rows=3):
        received_titles["crossref"] = title
        return []

    def fake_search_arxiv(title, max_results=3):
        received_titles["arxiv"] = title
        return []

    def fake_search_google_scholar(title, num_results=3):
        received_titles["scholar"] = title
        return []

    def fake_check_link_alive(url):
        return True

    orig_crossref = v.search_crossref
    orig_arxiv = v.search_arxiv
    orig_scholar = v.search_google_scholar
    orig_link = v.check_link_alive
    v.search_crossref = fake_search_crossref
    v.search_arxiv = fake_search_arxiv
    v.search_google_scholar = fake_search_google_scholar
    v.check_link_alive = fake_check_link_alive
    try:
        citation = {
            "title": "_Bayesian data analysis_ . (3rd ed.)",
            "year": "2014",
            "doi": None,
            "url": None,
        }
        result = v.verify_citation(citation, _FakeChecker())
    finally:
        v.search_crossref = orig_crossref
        v.search_arxiv = orig_arxiv
        v.search_google_scholar = orig_scholar
        v.check_link_alive = orig_link

    for source, received in received_titles.items():
        assert received is not None, f"{source} was not called at all"
        assert "_" not in received, f"{source} received UN-cleaned query (still has '_'): {received!r}"
        assert "3rd" not in received and "ed." not in received.lower(), (
            f"{source} received UN-cleaned query (still has edition suffix): {received!r}"
        )
        assert received == "Bayesian data analysis", f"{source} received unexpected query: {received!r}"

    # the display title (the citation dict returned for the instructor to see) MUST stay
    # verbatim, NOT changed along with the cleaned query
    assert result["title"] == "_Bayesian data analysis_ . (3rd ed.)", (
        f"display title got altered by the query-cleaning fix (should stay untouched): {result['title']!r}"
    )
    print("test_verify_citation_passes_cleaned_query_to_search_functions -- passed")


# =====================================================================
# 3. bug M FIX: add the first author's surname to the CrossRef query + raise rows
# =====================================================================

def test_first_author_surname_apa_and_ieee_styles():
    """CORRECT: correctly recognizes the FIRST author's surname in both common
    forms -- APA "Surname, Initial." (Gelman) and IEEE "Initial. Surname"
    (Salazar, with several co-authors in a row, still only takes the FIRST)."""
    assert v._extract_first_author_surname(
        "Gelman, A., Carlin, J., Stern, H., Dunson, D., Vehtari, A., & Rubin, D. (2014). "
        "Bayesian data analysis. (3rd ed.). London: Chapman and Hall/CRC."
    ) == "Gelman"
    assert v._extract_first_author_surname(
        "M. Salazar, P. Elbert, S. Ebbesen, C. Bussi, and C. H. Onder, "
        '"Time-optimal control policy for a hybrid electric race car," ...'
    ) == "Salazar"
    assert v._extract_first_author_surname(
        'J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, "BERT: ..."'
    ) == "Devlin"
    print("test_first_author_surname_apa_and_ieee_styles -- passed")


def test_first_author_surname_bare_name_and_diacritics():
    """CORRECT: a one-word surname with no initial (a blog/Medium author) and a
    Vietnamese accented surname (Nguyễn) are both recognized correctly -- special/
    accented characters do NOT break the query or wrongly truncate the surname."""
    assert v._extract_first_author_surname(
        'Farenas, "Building a RAG Pipeline," Medium, Feb. 10, 2024. [Online].'
    ) == "Farenas"
    assert v._extract_first_author_surname(
        "Nguyễn, T. T. (2020). Some study. Tech Journal."
    ) == "Nguyễn"
    print("test_first_author_surname_bare_name_and_diacritics -- passed")


def test_first_author_surname_returns_none_for_unsafe_cases():
    """CORRECT (guarding the reverse risk, requirement item 3): 2 UNCERTAIN cases
    -- the author is an ORGANIZATION (no clear initial+surname form, e.g.
    "OpenAI."/"Anysphere.") and a citation starting with a lowercase surname
    prefix (e.g. "van Buuren, S." -- see bug J, "van" is NOT the real surname)
    -- must return None rather than guess, so the query is NOT broken for these
    cases (the query still has just the title, exactly as before the bug M fix)."""
    assert v._extract_first_author_surname(
        "OpenAI. Openai codex. `https://openai.com/codex` , 2025. Accessed: 2026-07-09."
    ) is None
    assert v._extract_first_author_surname(
        "Anysphere. Cursor: The AI code editor. `https://cursor.com` , 2025."
    ) is None
    assert v._extract_first_author_surname(
        "van Buuren, S. (2007). Multiple imputation of discrete and continuous data..."
    ) is None
    print("test_first_author_surname_returns_none_for_unsafe_cases -- passed")


def test_crossref_query_includes_author_surname_gelman_regression():
    """A regression using the VERBATIM Gelman [32] case found: the query sent to
    CROSSREF must contain BOTH the cleaned title AND the first author's surname
    ("Gelman") -- verified directly on real CrossRef: the query "Bayesian data
    analysis Gelman" finds the right book as #1 (doi=10.1201/9780429258480),
    the query "Bayesian data analysis" alone doesn't.

    CORRECT WOULD BE: search_crossref() gets a query with both parts;
    search_arxiv()/search_google_scholar() ONLY get the cleaned title (NO author
    name -- see the arXiv "ti:" reason in the bug M FIX comment in verifier.py)."""
    received = {"crossref": None, "arxiv": None, "scholar": None}

    def fake_crossref(title, rows=8):
        received["crossref"] = title
        return []

    def fake_arxiv(title, max_results=8):
        received["arxiv"] = title
        return []

    def fake_scholar(title, num_results=8):
        received["scholar"] = title
        return []

    orig = (v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive)
    v.search_crossref, v.search_arxiv, v.search_google_scholar = fake_crossref, fake_arxiv, fake_scholar
    v.check_link_alive = lambda url: True
    try:
        citation = {
            "title": "_Bayesian data analysis_ . (3rd ed.)",
            "raw": (
                "Gelman, A., Carlin, J., Stern, H., Dunson, D., Vehtari, A., & Rubin, D. (2014). "
                "_Bayesian data analysis_ . (3rd ed.). London: Chapman and Hall/CRC."
            ),
            "year": "2014",
            "doi": None,
            "url": None,
        }
        v.verify_citation(citation, _FakeChecker())
    finally:
        v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive = orig

    assert received["crossref"] == "Bayesian data analysis Gelman", (
        f"CrossRef query missing author surname: {received['crossref']!r}"
    )
    assert received["arxiv"] == "Bayesian data analysis", (
        f"arXiv query should stay title-only (author would corrupt 'ti:' field search): {received['arxiv']!r}"
    )
    assert received["scholar"] == "Bayesian data analysis", (
        f"Google Scholar query should stay title-only (out of scope for bug M): {received['scholar']!r}"
    )
    print("test_crossref_query_includes_author_surname_gelman_regression -- passed")


def test_crossref_query_unaffected_when_author_not_recognized():
    """CORRECT: when the author can't be confidently recognized (e.g. an
    organization author), the query sent to CrossRef must be IDENTICAL to the
    one sent to arXiv/Scholar (just the cleaned title, nothing added) -- making
    sure cases that worked correctly before the bug M fix are NOT broken."""
    received = {"crossref": None}

    def fake_crossref(title, rows=8):
        received["crossref"] = title
        return []

    orig = (v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive)
    v.search_crossref = fake_crossref
    v.search_arxiv = lambda title, max_results=8: []
    v.search_google_scholar = lambda title, num_results=8: []
    v.check_link_alive = lambda url: True
    try:
        citation = {
            "title": "Openai codex",
            "raw": "OpenAI. Openai codex. `https://openai.com/codex` , 2025. Accessed: 2026-07-09.",
            "year": "2025",
            "doi": None,
            "url": None,
        }
        v.verify_citation(citation, _FakeChecker())
    finally:
        v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive = orig

    assert received["crossref"] == "Openai codex", (
        f"query got altered even though no author was safely recognized: {received['crossref']!r}"
    )
    print("test_crossref_query_unaffected_when_author_not_recognized -- passed")


def test_search_result_window_increased_from_3_to_8():
    """CORRECT: the default rows/max_results/num_results of all 3 search
    functions must be raised from 3 to 8 (requirement item 2b) -- checked
    directly via the default parameter, no real API call needed."""
    import inspect

    assert inspect.signature(v.search_crossref).parameters["rows"].default == 8
    assert inspect.signature(v.search_arxiv).parameters["max_results"].default == 8
    assert inspect.signature(v.search_google_scholar).parameters["num_results"].default == 8
    print("test_search_result_window_increased_from_3_to_8 -- passed")


if __name__ == "__main__":
    print("=== PASS: verified-correct behavior ===")
    test_clean_search_query_gelman_regression()
    test_clean_search_query_krippendorff_regression()
    test_clean_search_query_pearl_edition_suffix_variant()
    test_clean_search_query_asterisk_italic_variant()
    test_clean_search_query_backtick_leftover()
    test_clean_search_query_normal_title_unchanged()
    test_verify_citation_passes_cleaned_query_to_search_functions()
    test_first_author_surname_apa_and_ieee_styles()
    test_first_author_surname_bare_name_and_diacritics()
    test_first_author_surname_returns_none_for_unsafe_cases()
    test_crossref_query_includes_author_surname_gelman_regression()
    test_crossref_query_unaffected_when_author_not_recognized()
    test_search_result_window_increased_from_3_to_8()

    print("\nAll test_verifier_query_cleaning.py tests passed (13 pass).")
