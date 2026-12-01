# -*- coding: utf-8 -*-
"""3B-4c: semantic comparison PER abstract sentence; multi-edition books. SIMULATED lookup responses, self-authored
documents (the abstract is self-written sentences on a general topic), the Mongo cache off, under net_guard.
    python eval/test_verify_3b4c.py
  a. a long abstract, the citing sentence matches exactly one sentence -> not lowered to Suspicious
  b. a citing sentence unrelated to every abstract sentence -> still Suspicious
  c. a 2010 book edition matching a 1995 record, same author -> Verified
  d. a journal article (not a book, no edition marker) 15 years off -> still counted as a year mismatch
  e. a book with the same title but the wrong author -> not relaxed
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from tests.test_verify_author_year import _cand, _checker, _cit, _lookup  # noqa: E402

TITLE = "Example study of attention networks for sequence modelling"
# An 8-sentence abstract; the 3rd sentence says exactly what the citing sentence says, the others talk about other things.
# Compared against the WHOLE abstract c < 0.55 (the old approach would lower it to Suspicious); per sentence, the 3rd matches well.
LONG_ABSTRACT = (
    "Funding for this project was provided by several regional agencies over a period of three years. "
    "The authors thank the anonymous reviewers and the editorial office for their many helpful comments. "
    "We propose a network architecture based solely on attention mechanisms, removing recurrence and convolutions entirely. "
    "Training was carried out on eight graphics processors for twelve hours in a shared computing cluster. "
    "The appendix lists every hyperparameter, the random seeds and the exact software versions that were used. "
    "Data and code will be released under an open licence after the review period ends. "
    "Participants were recruited from three universities and gave written consent before the sessions began. "
    "The questionnaire contained forty items about study habits, sleep and part-time employment."
)
CITED = "A network architecture that relies only on attention, without recurrence or convolution, was proposed."


def _verify(raw, context, **lookup):
    c = _cit(raw)
    c["context_sentence"] = context
    with _lookup(**lookup):
        return verifier.verify_citation(c, _checker(), use_crossref=True)


def test_a_best_sentence_not_downgraded():
    ck = _checker()
    whole = ck.model.encode([CITED, LONG_ABSTRACT])
    whole_score = ck._cosine_similarity(whole[0], whole[1])
    cand = dict(_cand(title=TITLE, authors=("Nguyen",), year=2017), abstract=LONG_ABSTRACT)
    r = _verify(f"Nguyen, A. (2017). {TITLE}. Example Proceedings.", CITED, crossref=[cand])
    assert r["status"] == "VERIFIED", (r["status"], r["semantic_score"], r["explanation"])
    assert whole_score < 0.55 <= r["semantic_score"], (r["semantic_score"], whole_score)   # the old approach would lower it, the new one doesn't
    assert "khớp nhất với «We propose a network architecture" in r["explanation"], r["explanation"]
    print(f"a. 8-sentence abstract: c(r) by the best sentence = {r['semantic_score']:.2f} (the whole abstract only "
          f"{whole_score:.2f}) -> VERIFIED, the reason names the best-matching sentence -- pass")


def test_b_unrelated_note_only():
    # 3B-8 batch 2 (f): a low semantic score NO LONGER lowers to SUSPICIOUS on its own — only a note, the semantic score is still kept for scoring
    cand = dict(_cand(title=TITLE, authors=("Nguyen",), year=2017), abstract=LONG_ABSTRACT)
    r = _verify(f"Nguyen, A. (2017). {TITLE}. Example Proceedings.",
                "Rice yields in the delta region doubled after farmers adopted drought resistant seed varieties.",
                crossref=[cand])
    assert r["status"] == "VERIFIED" and r["semantic_score"] < 0.55 and r.get("semantic_low") is True, \
        (r["status"], r["semantic_score"])
    assert "c(r) =" in r["explanation"] and "câu trích có thể chưa sát nội dung nguồn" in r["explanation"], r["explanation"]
    print(f"b. a citing sentence unrelated to every abstract sentence (c(r) = {r['semantic_score']:.2f}) -> VERIFIED + a "
          "note (3B-8: the verdict isn't lowered) -- pass")


BOOK = "Example handbook of intelligent agents"


def test_c_book_edition_verified():
    raw = f"Russell, S., & Norvig, P. (2010). {BOOK} (3rd ed.). Example Press."
    r = _verify(raw, None, scholar=[_cand(title=BOOK, authors=("Norvig", "Russell"), year=1995, source="Google Scholar")])
    assert r["status"] == "VERIFIED", (r["status"], r["explanation"])
    assert r["author_year_match"]["year"] is None and r["author_year_match"]["candidate_year"] == 1995
    assert "ấn bản khác: 1995" in r["explanation"], r["explanation"]
    # (b) no edition marker, but the Crossref candidate is a "book" -> also relaxed
    r2 = _verify(f"Russell, S. (2010). {BOOK}. Example Press.", None,
                 crossref=[dict(_cand(title=BOOK, authors=("Russell",), year=1995), type="book")])
    assert r2["status"] == "VERIFIED" and r2["author_year_match"]["year"] is None, (r2["status"], r2["author_year_match"])
    print("c. a «(3rd ed.)» 2010 book matching a 1995 record by the same author -> VERIFIED, «ấn bản khác: 1995» (another "
          "edition); a Crossref candidate of type book is also relaxed -- pass")


def test_d_article_year_gap_still_wrong():
    r = _verify(f"Nguyen, A. (2010). {TITLE}. Example Journal, 4(2), 1-9.", None,
                crossref=[dict(_cand(title=TITLE, authors=("Nguyen",), year=1995), type="journal-article")])
    assert r["author_year_match"]["year"] is False and r["status"] == "SUSPICIOUS", (r["status"], r["author_year_match"])
    assert "ấn bản khác" not in r["explanation"]
    print("d. a journal article (journal-article, no edition marker) 15 years off -> still a year mismatch, SUSPICIOUS -- pass")


def test_e_book_wrong_author_not_relaxed():
    raw = f"Martinez, P. (2010). {BOOK} (3rd ed.). Example Press."
    r = _verify(raw, None, crossref=[dict(_cand(title=BOOK, authors=("Russell", "Norvig"), year=1995), type="book")])
    assert r["author_year_match"] == {"author": False, "year": False, "candidate_author": "Russell, Norvig",
                                      "candidate_year": 1995}, r["author_year_match"]
    assert r["status"] == "HALLUCINATED", (r["status"], r["explanation"])
    print("e. a book with the same title, the wrong author (with «(3rd ed.)», the candidate is a book) -> not relaxed, both "
          "wrong -> HALLUCINATED -- pass")


if __name__ == "__main__":
    with net_guard.block_external() as att:
        for t in (test_a_best_sentence_not_downgraded, test_b_unrelated_note_only, test_c_book_edition_verified,
                  test_d_article_year_gap_still_wrong, test_e_book_wrong_author_not_relaxed):
            t()
    assert att == [], att
    print("test_verify_3b4c: all pass")
