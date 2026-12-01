"""
Tests for the verifier.py part of the bug P FIX: verify_citation() NO LONGER
silently uses title() as the cited_sentence when citation["context_sentence"]
is None -- it must SKIP Step D entirely (semantic_score = None + its own note),
NEVER calling semantic_match() with the title.

Uses a FAKE checker (no real SBERT model load, no real API call) -- ONLY tests
the control flow (whether semantic_match() is called, the final
semantic_score/status), not SBERT's actual accuracy.

UPDATE: bug S fix -- result["similarity"] (shown at the top of the evidence
card) used to be set to title_result.score (possibly relaxed by partial_ratio
per bug N, meant only for internal use against the 60% threshold), NOT
strict_score (the REAL basis for is_match/the 85% VERIFIED threshold) --
causing a real display contradiction (e.g. citation [7] Benjamini & Hochberg,
1706.00933v7.md: "Similarity: 100.0%" next to status NEEDS_VERIFICATION).
FIXED: result["similarity"] = strict_score IN ALL 3 branches
(NEEDS_VERIFICATION/HALLUCINATED/VERIFIED). See the 2 test_similarity_display_*
tests below.

Doesn't use pytest, following the plain-function + assert convention of the
repo's other test files.

USAGE:
    python test_verifier_semantic_context.py
"""

import verifier as v


class _FakeSimilarityResult:
    def __init__(self, score, is_match, strict_score=None):
        self.score = score
        self.is_match = is_match
        # bug S FIX: verify_citation() now reads .strict_score (no longer
        # .score) for the displayed result["similarity"] -- the fake must have
        # this field. Defaults to score if not passed separately (enough for
        # tests that don't care about the strict/loose distinction).
        self.strict_score = strict_score if strict_score is not None else score


class _FakeChecker:
    """A minimal fake -- fuzzy_match_title() always "matches perfectly" (is_match
    True, simulating passing the VERIFIED gate) so Step D definitely runs (or is
    correctly skipped on the context_sentence=None branch); semantic_match()
    RECORDS how many times it's called + its arguments, returning a fixed score."""
    fuzzy_threshold = 85.0
    semantic_threshold = 0.55
    needs_verification_threshold = 60.0

    def __init__(self, semantic_score=0.8, semantic_is_match=True):
        self.semantic_match_calls = []
        self._semantic_score = semantic_score
        self._semantic_is_match = semantic_is_match

    def fuzzy_match_title(self, cited_title, candidate_titles):
        return _FakeSimilarityResult(score=0.95, is_match=True)

    def semantic_match(self, cited_sentence, source_abstract):
        self.semantic_match_calls.append((cited_sentence, source_abstract))
        return _FakeSimilarityResult(score=self._semantic_score, is_match=self._semantic_is_match)


def _patch_search_functions(candidates):
    # 3A-2: verify_citation looks up by DOI / arXiv id BEFORE searching by title — so the 2 id-lookup functions are mocked
    # too (returning no record), keeping the test on the title-search path as before, with no network calls.
    orig = (v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive,
            v.lookup_crossref_doi, v.lookup_arxiv_id)
    v.search_crossref = lambda title, rows=8: candidates
    v.search_arxiv = lambda title, max_results=8: []
    v.search_google_scholar = lambda title, num_results=8: []
    v.check_link_alive = lambda url: True
    v.lookup_crossref_doi = lambda doi: []
    v.lookup_arxiv_id = lambda arxiv_id: []
    return orig


def _restore_search_functions(orig):
    (v.search_crossref, v.search_arxiv, v.search_google_scholar, v.check_link_alive,
     v.lookup_crossref_doi, v.lookup_arxiv_id) = orig


def test_semantic_score_none_when_context_sentence_missing():
    """FIXED (bug P): citation["context_sentence"] is None (no in-body citation
    found) -> semantic_score MUST be None, AND semantic_match() must NOT be called
    with the title as an implicit substitute like before -- confirmed via the
    call count (0 calls)."""
    candidates = [{
        "title": "A Real Paper Title",
        "abstract": "This is a real abstract about the topic.",
        "doi": "10.1234/real",
        "url": None,
        "source": "CrossRef",
        "authors": ["Author"], "year": 2020,   # 3A-7 fix 5: a record with an author (this test is about Step D)
    }]
    orig = _patch_search_functions(candidates)
    checker = _FakeChecker()
    try:
        citation = {
            "title": "A Real Paper Title",
            "raw": "Author, A. (2020). A Real Paper Title. Journal.",
            "year": "2020",
            "doi": None,
            "url": None,
            "context_sentence": None,
        }
        result = v.verify_citation(citation, checker)
    finally:
        _restore_search_functions(orig)

    assert result["semantic_score"] is None, f"expected None, got {result['semantic_score']!r}"
    assert len(checker.semantic_match_calls) == 0, (
        f"semantic_match() should NOT be called when context_sentence is None, "
        f"but was called with: {checker.semantic_match_calls}"
    )
    assert "could not find where this source is cited" in result["explanation"].lower() or \
           "could not find" in result["explanation"].lower(), (
        f"explanation should note the missing body citation: {result['explanation']!r}"
    )
    # must NOT silently lower the status just because context_sentence is missing -- still
    # VERIFIED (the title matched perfectly via the fake checker)
    assert result["status"] == "VERIFIED", f"unexpected status: {result['status']!r}"
    print("test_semantic_score_none_when_context_sentence_missing -- passed")


def test_semantic_score_computed_when_context_sentence_present():
    """Regression: when context_sentence HAS A REAL VALUE (not None),
    semantic_match() MUST be called WITH EXACTLY that sentence (not the title)
    -- normal semantic_score computation is unaffected by the bug P fix."""
    candidates = [{
        "title": "A Real Paper Title",
        "abstract": "This is a real abstract about the topic.",
        "doi": "10.1234/real",
        "url": None,
        "source": "CrossRef",
        "authors": ["Author"], "year": 2020,   # 3A-7 fix 5: a record with an author (this test is about Step D)
    }]
    orig = _patch_search_functions(candidates)
    checker = _FakeChecker(semantic_score=0.8, semantic_is_match=True)
    try:
        citation = {
            "title": "A Real Paper Title",
            "raw": "Author, A. (2020). A Real Paper Title. Journal.",
            "year": "2020",
            "doi": None,
            "url": None,
            "context_sentence": "The essay's real sentence discussing this source.",
        }
        result = v.verify_citation(citation, checker)
    finally:
        _restore_search_functions(orig)

    assert result["semantic_score"] == 0.8, f"expected 0.8, got {result['semantic_score']!r}"
    assert len(checker.semantic_match_calls) == 1, (
        f"semantic_match() should be called exactly once, got {len(checker.semantic_match_calls)}"
    )
    called_sentence = checker.semantic_match_calls[0][0]
    assert called_sentence == "The essay's real sentence discussing this source.", (
        f"semantic_match() was called with the wrong sentence: {called_sentence!r}"
    )
    assert result["status"] == "VERIFIED"
    print("test_semantic_score_computed_when_context_sentence_present -- passed")


def test_semantic_low_is_note_only_with_real_context_sentence():
    """Regression: a real context_sentence WITH a low semantic score -> Step D still COMPUTES the semantic score
    (semantic_score is kept for scoring), but 3B-8 batch 2 (f): NO LONGER lowers the verdict to SUSPICIOUS on its own --
    only adds a note "the citing sentence may not closely match the source content" (before 3B-8: SUSPICIOUS)."""
    candidates = [{
        "title": "A Real Paper Title",
        "abstract": "This is a real abstract about the topic.",
        "doi": "10.1234/real",
        "url": None,
        "source": "CrossRef",
        "authors": ["Author"], "year": 2020,   # 3A-7 fix 5: a record with an author (this test is about Step D)
    }]
    orig = _patch_search_functions(candidates)
    checker = _FakeChecker(semantic_score=0.1, semantic_is_match=False)
    try:
        citation = {
            "title": "A Real Paper Title",
            "raw": "Author, A. (2020). A Real Paper Title. Journal.",
            "year": "2020",
            "doi": None,
            "url": None,
            "context_sentence": "A sentence that completely misrepresents the source's content.",
        }
        result = v.verify_citation(citation, checker)
    finally:
        _restore_search_functions(orig)

    assert result["status"] == "VERIFIED", f"unexpected status: {result['status']!r}"
    assert result["semantic_score"] == 0.1 and result.get("semantic_low") is True
    assert "chưa sát nội dung" in result["explanation"], result["explanation"]
    print("test_semantic_low_is_note_only_with_real_context_sentence -- passed")


# =====================================================================
# bug S FIX: the displayed result["similarity"] (evidence-id, at the top of each card)
# MUST always be strict_score (the REAL basis for is_match/the 85% VERIFIED
# threshold), NOT title_result.score (possibly relaxed by partial_ratio
# per bug N, meant only for internal use against the 60% NEEDS_VERIFICATION threshold).
# fuzzy_match_title() is mocked to SEPARATE these 2 numbers, confirming
# result["similarity"] always takes strict_score.
# =====================================================================

def test_similarity_display_uses_strict_score_not_loose_score():
    """A regression using the situation actually found (citation [7] Benjamini &
    Hochberg, 1706.00933v7.md): strict_score=80.9% (< 85%, not enough for
    VERIFIED) but .score (loose, relaxed by partial_ratio) = 100%. BEFORE the
    fix: result["similarity"] = 100% (directly contradicting status
    NEEDS_VERIFICATION). AFTER the fix: MUST = strict_score (80.9%, NOT 100%)."""
    candidates = [{
        "title": "A Real Paper Title",
        "abstract": "",
        "doi": "10.1234/real",
        "url": None,
        "source": "CrossRef",
    }]
    orig = _patch_search_functions(candidates)

    class _LooseVsStrictChecker(_FakeChecker):
        fuzzy_threshold = 85.0
        needs_verification_threshold = 60.0

        def fuzzy_match_title(self, cited_title, candidate_titles):
            # simulates EXACTLY the real situation: strict=80.9% (< 85%, is_match
            # False), loose (relaxed by partial_ratio) = 100%
            return _FakeSimilarityResult(score=1.0, is_match=False, strict_score=0.809)

    checker = _LooseVsStrictChecker()
    try:
        citation = {
            "title": "Controlling the false discovery rate",
            "raw": "Benjamini, Y., & Hochberg, Y. (1995). Controlling the false discovery rate.",
            "year": "1995",
            "doi": None,
            "url": None,
            "context_sentence": None,
        }
        result = v.verify_citation(citation, checker)
    finally:
        _restore_search_functions(orig)

    assert result["status"] == "NEEDS_VERIFICATION", f"unexpected status: {result['status']!r}"
    assert result["similarity"] == 0.809, (
        f"similarity should display the STRICT score (0.809), not the loose/partial-boosted "
        f"score (1.0): got {result['similarity']!r}"
    )
    assert "81%" in result["explanation"] and "100%" in result["explanation"], (
        f"explanation should transparently show BOTH numbers: {result['explanation']!r}"
    )
    print(f"test_similarity_display_uses_strict_score_not_loose_score -- passed (similarity={result['similarity']})")


def test_similarity_display_consistency_invariant():
    """A display invariant (requirement item 6): status == VERIFIED <=> the
    displayed similarity >= 85%. Tested both ways: (a) is_match=True (VERIFIED)
    -> similarity must be >=0.85; (b) is_match=False despite a high loose score
    (NEEDS_VERIFICATION) -> similarity must NOT be >=0.85."""
    candidates = [{
        "title": "A Real Paper Title",
        "abstract": "",
        "doi": "10.1234/real",
        "url": None,
        "source": "CrossRef",
    }]

    # (a) VERIFIED case
    class _VerifiedChecker(_FakeChecker):
        def fuzzy_match_title(self, cited_title, candidate_titles):
            return _FakeSimilarityResult(score=0.95, is_match=True, strict_score=0.95)

    orig = _patch_search_functions(candidates)
    try:
        citation = {"title": "X", "raw": "X (2020).", "year": "2020", "doi": None, "url": None, "context_sentence": None}
        result = v.verify_citation(citation, _VerifiedChecker())
    finally:
        _restore_search_functions(orig)
    assert result["status"] == "VERIFIED"
    assert result["similarity"] >= 0.85, f"VERIFIED must show similarity >=85%, got {result['similarity']}"

    # (b) NEEDS_VERIFICATION case, loose score deliberately high (>=85%)
    class _LooseHighChecker(_FakeChecker):
        def fuzzy_match_title(self, cited_title, candidate_titles):
            return _FakeSimilarityResult(score=0.99, is_match=False, strict_score=0.70)

    orig = _patch_search_functions(candidates)
    try:
        citation = {"title": "X", "raw": "X (2020).", "year": "2020", "doi": None, "url": None, "context_sentence": None}
        result = v.verify_citation(citation, _LooseHighChecker())
    finally:
        _restore_search_functions(orig)
    assert result["status"] != "VERIFIED"
    assert result["similarity"] < 0.85, (
        f"non-VERIFIED status must NEVER show similarity >=85% (would contradict the status): "
        f"got {result['similarity']}"
    )
    print("test_similarity_display_consistency_invariant -- passed")


if __name__ == "__main__":
    test_semantic_score_none_when_context_sentence_missing()
    test_semantic_score_computed_when_context_sentence_present()
    test_semantic_low_is_note_only_with_real_context_sentence()
    test_similarity_display_uses_strict_score_not_loose_score()
    test_similarity_display_consistency_invariant()
    print("\nAll test_verifier_semantic_context.py tests passed (5 pass).")
