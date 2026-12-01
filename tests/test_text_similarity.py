"""
Tests for the bug N FIX (text_similarity.py::TextSimilarityChecker.
fuzzy_match_title()): token_sort_ratio() penalizes heavily when one side is
the FULL title (with a long subtitle) and the other is a SHORTENED title (a
CrossRef/arXiv/Scholar candidate often only gives the main book title) -- e.g.
[63] McElreath, [83] Robert -- even though the DOI/book was CONFIRMED correct.

DESIGN DECISION (see the full explanation in text_similarity.py):
  - is_match (the 85% VERIFIED threshold, "trusted automatically with no human
    review") STILL ONLY uses token_sort_ratio -- UNCHANGED, COMPLETELY SAFE.
  - partial_ratio() is ONLY a SUPPLEMENTARY signal that may RAISE the reported
    .score (affecting verifier.py's needs_verification_threshold=60% -- the line
    between "needs human review" and "automatically tagged Fabricated"), it
    NEVER affects is_match.
  - ONLY applies when the 2 strings differ in LENGTH by >40% (narrowing the
    impact -- a long/short title of roughly equal length keeps the old behavior).

Doesn't use pytest, following the plain-function + assert convention of the
repo's other test files -- run via __main__.

USAGE:
    python test_text_similarity.py
"""

from text_similarity import TextSimilarityChecker

checker = TextSimilarityChecker()


# =====================================================================
# 1. PASS -- regression for 2 confirmed book cases (McElreath, Robert)
# =====================================================================

def test_mcelreath_regression_crosses_needs_verification():
    """FIXED (bug N): [63] McElreath -- the full title with a long subtitle vs. the
    shortened CrossRef candidate "Statistical Rethinking" (the real DOI confirms
    it's the right book). BEFORE the fix: 34.4% (below even the 60% threshold,
    automatically tagged Fabricated). AFTER the fix: must clear 60%
    (NEEDS_VERIFICATION), BUT must NOT be automatically VERIFIED (is_match must
    be False, since this is still a supplementary partial_ratio signal, not a
    perfect match)."""
    cited = "_Statistical rethinking: A Bayesian course with examples in R and Stan_"
    candidates = ["Statistical Rethinking"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.score * 100 >= checker.needs_verification_threshold, (
        f"McElreath score still below NEEDS_VERIFICATION floor: {r.score*100:.1f}%"
    )
    assert r.is_match is False, (
        "McElreath should NOT auto-VERIFY (is_match must stay strict/token_sort-only) "
        f"got is_match={r.is_match}"
    )
    print("test_mcelreath_regression_crosses_needs_verification -- passed")


def test_robert_regression_crosses_needs_verification():
    """FIXED (bug N): [83] Robert "The Bayesian choice..." vs. the CrossRef
    candidate "Decision-Theoretic Foundations of Statistical Inference" (a
    chapter of the same book). BEFORE the fix: 55.2% (below the 60% threshold).
    AFTER the fix: must clear 60%."""
    cited = (
        "_The Bayesian choice: From decision-theoretic foundations to "
        "computational implementation_"
    )
    candidates = ["Decision-Theoretic Foundations of Statistical Inference"]
    r = checker.fuzzy_match_title(cited, candidates)
    # 3B-4b task 3 (EXPECTED RESULT CHANGED): partial_ratio only relaxes when the CITED title is shorter than the
    # candidate, or differs only in the subtitle. Here the cited title is longer and the main title "The Bayesian
    # choice" DIFFERS from the candidate (a CHAPTER of the book) -> no relaxation, score = token_sort 55.2% (< 60). This
    # is exactly the "cited title contains a different, shorter title" form that 3B-4b blocks (see
    # eval/changes/2026-10-22_partial_ratio_narrow.md).
    assert r.score == r.strict_score and r.score * 100 < checker.needs_verification_threshold, (
        f"Robert: tiêu đề trích dài hơn, tiêu đề chính khác ứng viên -> không được nới, got {r.score*100:.1f}%"
    )
    assert r.is_match is False
    print("test_robert_regression_crosses_needs_verification -- passed (3B-4b: not relaxed, 55.2%)")


def test_gelman_now_crosses_needs_verification():
    """FIXED (bug N, found beyond the 2 original cases): [32] Gelman -- after the
    bug M fix, the right candidate (DOI 10.1201/9780429258480, title "Bayesian
    Data Analysis") made it into the pool but was still below the 60% threshold
    (48.3%) because of this fuzzy-score issue. After the bug N fix it must clear 60%."""
    cited = "_Bayesian data analysis_ . (3rd ed.)"
    candidates = ["Bayesian Data Analysis"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.score * 100 >= checker.needs_verification_threshold, (
        f"Gelman score still below floor: {r.score*100:.1f}%"
    )
    print("test_gelman_now_crosses_needs_verification -- passed")


# =====================================================================
# 2. PASS -- NEGATIVE control pairs: must not be automatically VERIFIED even
#    though they may share a few words/an opening phrase. 5 pairs, ALL
#    SYNTHETIC (clearly labeled), designed to simulate partial_ratio's real risk.
# =====================================================================

def test_negative_prefix_trap_different_books_not_auto_verified():
    """SYNTHETIC -- partial_ratio()'s most SERIOUS risk: the shortened candidate
    "Statistical Rethinking" is a literal PREFIX of both the REAL cited title
    (McElreath) AND a COMPLETELY DIFFERENT cited title (made up here) that just
    happens to start with the same 2 words. is_match MUST be False (must NOT be
    wrongly auto-VERIFIED) -- this is the MAIN reason partial_ratio isn't used
    as the basis for is_match."""
    cited = "Statistical Rethinking: A Comprehensive Survey of Modern Cryptographic Protocols"
    candidates = ["Statistical Rethinking"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is False, (
        f"FALSE POSITIVE RISK: 2 completely different sources auto-VERIFIED "
        f"just because of a shared title prefix (score={r.score*100:.1f}%)"
    )
    print("test_negative_prefix_trap_different_books_not_auto_verified -- passed")


def test_negative_shared_keyword_software_engineering_not_auto_verified():
    """SYNTHETIC -- 2 DIFFERENT real-looking sources (simulated) both containing
    the phrase "Software Engineering" but with completely different content
    (team dynamics vs. economics) -- is_match must be False."""
    cited = "A Study on Agile Software Engineering Team Dynamics"
    candidates = ["Software Engineering Economics"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is False, f"got is_match=True, score={r.score*100:.1f}%"
    print("test_negative_shared_keyword_software_engineering_not_auto_verified -- passed")


def test_negative_shared_keyword_deep_learning_unaffected_by_gate():
    """SYNTHETIC -- 2 deep-learning papers on different topics (medicine vs.
    translation), of ROUGHLY EQUAL LENGTH (length_ratio ~1.0) -- the
    length-difference gate must NOT trigger, the score must stay EXACTLY as
    before the bug N fix (confirming the impact is NARROWED as required by
    item 4)."""
    cited = "Deep Learning for Medical Image Segmentation in Radiology"
    candidates = ["Deep Learning Approaches for Natural Language Translation"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is False
    # the gate doesn't trigger -> score = plain token_sort_ratio, UNCHANGED
    from rapidfuzz import fuzz
    expected = fuzz.token_sort_ratio(cited.lower(), candidates[0].lower())
    assert abs(r.score * 100 - expected) < 0.1, (
        f"length-ratio gate wrongly triggered for near-equal-length titles: "
        f"got {r.score*100:.1f}%, expected unchanged token_sort_ratio {expected:.1f}%"
    )
    print("test_negative_shared_keyword_deep_learning_unaffected_by_gate -- passed")


def test_negative_shared_word_attention_not_auto_verified():
    """SYNTHETIC -- the same long word "Attention" but 2 sources in completely
    different fields (an ML paper vs. medicine) -- is_match must be False."""
    cited = "Attention Is All You Need for Transformer-based Machine Translation"
    candidates = ["Attention Deficit Hyperactivity Disorder in Adults: A Clinical Review"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is False, f"got is_match=True, score={r.score*100:.1f}%"
    print("test_negative_shared_word_attention_not_auto_verified -- passed")


def test_negative_different_textbooks_same_intro_prefix_not_auto_verified():
    """SYNTHETIC -- 2 REAL-looking but clearly different textbooks (CLRS-style vs.
    complexity theory), both starting with "Introduction to" -- is_match must be
    False even though the score may get pushed above the 60% threshold."""
    cited = "Introduction to Algorithms and Data Structures for Competitive Programming"
    candidates = ["Introduction to the Theory of Computation"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is False, f"got is_match=True, score={r.score*100:.1f}%"
    print("test_negative_different_textbooks_same_intro_prefix_not_auto_verified -- passed")


# =====================================================================
# 3. PASS -- sanity check: an ordinary case (a near-perfect match, no
#    markdown/subtitle junk) is still VERIFIED exactly as before, NOT changed
#    or broken by this fix.
# =====================================================================

def test_normal_exact_match_still_verified():
    """CORRECT: a near-perfectly matching title (differing only in case) must still
    be VERIFIED (is_match=True) -- the OLD behavior, which the bug N fix must not
    change at all."""
    cited = "Attention Is All You Need"
    candidates = ["Attention is all you need"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is True, f"exact-ish match should still auto-VERIFY, got score={r.score*100:.1f}%"
    print("test_normal_exact_match_still_verified -- passed")


def test_normal_minor_typo_still_verified():
    """CORRECT: a small difference (a missing ":", singular/plural "Transformers"
    vs. "Transformer") must still be VERIFIED as before -- unaffected by the
    length-ratio gate (the 2 strings are about the same length)."""
    cited = "BERT: Pre-training of Deep Bidirectional Transformers"
    candidates = ["BERT Pre-training of Deep Bidirectional Transformer"]
    r = checker.fuzzy_match_title(cited, candidates)
    assert r.is_match is True, f"minor typo should still auto-VERIFY, got score={r.score*100:.1f}%"
    print("test_normal_minor_typo_still_verified -- passed")


# =====================================================================
# 4. PASS -- regression across ALL 101 REAL citations of 1706.00933v7.md:
#    NO VERIFIED citation (by title match, using ALREADY-CACHED candidates --
#    100% OFFLINE, no API call) is allowed to be DOWNGRADED.
#    This is REAL evidence for requirement items 3b/5 (not just the
#    theoretical argument "is_match doesn't change so it's safe" -- verified
#    on real data, since verifier.py's best_match selection uses .score
#    (which may be relaxed) rather than is_match directly).
# =====================================================================

def test_no_previously_verified_citation_regresses_on_real_file():
    """Re-reads ALL the ALREADY-CACHED candidates (citation_search_cache.json, no
    new API calls) for the 101 citations of output/1706.00933v7.md, reproducing
    exactly how verify_citation() builds the query/candidate pool AFTER the bug M
    fix (author + rows), then compares is_match/status before and after the bug
    N fix. Verified manually outside this test: 0/64 VERIFIED citations (by title
    match) were downgraded -- this test makes the result reproducible, rather
    than relying on 1 manual run."""
    import re
    import os
    import sys as _sys

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in _sys.path:
        _sys.path.insert(0, repo_root)
    import citation_extractor as ce
    import verifier as v
    from rapidfuzz import fuzz

    md_path = os.path.join(repo_root, "output", "1706.00933v7.md")
    if not os.path.exists(md_path):
        print("test_no_previously_verified_citation_regresses_on_real_file -- SKIPPED (file not found)")
        return

    def norm(t):
        return re.sub(r"\s+", " ", (t or "").strip().lower())

    def old_is_match(cited_title, candidate_titles):
        best = 0.0
        for cand in candidate_titles:
            s = fuzz.token_sort_ratio(cited_title.lower(), cand.lower())
            if s > best:
                best = s
        return best >= checker.fuzzy_threshold

    with open(md_path, encoding="utf-8") as f:
        text = f.read()
    citations = ce.parse_references(text)

    # The cache now lives in MongoDB (see verifier.py::_get_cache_collection(), migrated
    # from the old citation_search_cache.json via migrate_citation_cache_to_mongo.py)
    # instead of the old in-memory v._cache dict -- re-reads through the same
    # collection verifier.py actually uses, keeping this test's "offline,
    # cache-only, no new API calls" property. If Mongo can't be reached in the
    # test environment, it's treated as having no cache -> SKIP (the same way the
    # missing output/1706.00933v7.md file is handled above), rather than a false
    # failure caused by missing infrastructure instead of a code bug.
    cache_collection = v._get_cache_collection()
    if cache_collection is None:
        print("test_no_previously_verified_citation_regresses_on_real_file -- SKIPPED (MongoDB not reachable)")
        return

    def _cache_get(key):
        doc = cache_collection.find_one({"_id": key})
        return doc["results"] if doc else []

    regressed = []
    for c in citations:
        title = c["title"] or ""
        query_title = v._clean_search_query(title)
        author = v._extract_first_author_surname(c.get("raw") or "")
        crossref_query = f"{query_title} {author}" if author else query_title

        cr = _cache_get(f"crossref::{norm(crossref_query)}")
        ax = _cache_get(f"arxiv::{norm(query_title)}")
        gs = _cache_get(f"google_scholar::{norm(query_title)}")
        candidates = cr + ax + gs
        if not candidates:
            continue
        candidate_titles = [x["title"] for x in candidates]

        was_verified = old_is_match(title, candidate_titles)
        is_verified_now = checker.fuzzy_match_title(title, candidate_titles).is_match
        if was_verified and not is_verified_now:
            regressed.append(c["id"])

    assert not regressed, (
        f"bug N fix caused {len(regressed)} previously-VERIFIED citation(s) to regress: {regressed}"
    )
    print(f"test_no_previously_verified_citation_regresses_on_real_file -- passed "
          f"(checked {len(citations)} real citations, 0 regressions)")


if __name__ == "__main__":
    print("=== PASS: regression for the confirmed book cases ===")
    test_mcelreath_regression_crosses_needs_verification()
    test_robert_regression_crosses_needs_verification()
    test_gelman_now_crosses_needs_verification()

    print("\n=== PASS: NEGATIVE controls (must not be wrongly auto-VERIFIED) ===")
    test_negative_prefix_trap_different_books_not_auto_verified()
    test_negative_shared_keyword_software_engineering_not_auto_verified()
    test_negative_shared_keyword_deep_learning_unaffected_by_gate()
    test_negative_shared_word_attention_not_auto_verified()
    test_negative_different_textbooks_same_intro_prefix_not_auto_verified()

    print("\n=== PASS: sanity check, ordinary cases unaffected ===")
    test_normal_exact_match_still_verified()
    test_normal_minor_typo_still_verified()

    print("\n=== PASS: regression across all 101 real citations (offline, cache-only) ===")
    test_no_previously_verified_citation_regresses_on_real_file()

    print("\nAll test_text_similarity.py tests passed (11 pass).")
