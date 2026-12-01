# -*- coding: utf-8 -*-
"""3F round 2b: checker/in_text_support — the closeness of a citing sentence to the cited source's abstract (display
only). Self-authored sentences and abstracts; the real SBERT model of c(r) (local, no network)."""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import in_text_support as its  # noqa: E402
from tests import net_guard  # noqa: E402

CFG = {"show_levels": True, "low_below": 34, "high_from": 66}


def test_clean():
    c = its.clean_sentence
    assert c("Deep learning learns layered representations (LeCun et al., 2015).", ["(LeCun et al., 2015)"]) == \
        "Deep learning learns layered representations."
    assert c("Attention replaces recurrence [3].") == "Attention replaces recurrence."
    assert c("Ranking uses links [2, 5] and text [7-9].") == "Ranking uses links and text."
    assert c("Trees vote (Breiman, 2001; Ho, 1995), which reduces variance.") == "Trees vote, which reduces variance."
    assert c("As shown by Tran (2019a), indexing helps.") == "As shown by Tran, indexing helps."   # narrative: the name stays
    assert c("Plain sentence (see Table 2).") == "Plain sentence (see Table 2)."      # no year: kept


class _Sim:
    """A stand-in for TextSimilarityChecker: the score = the share of the sentence's words in the text."""
    def semantic_match(self, sentence, text):
        w = set(sentence.lower().split())
        return SimpleNamespace(score=len(w & set(text.lower().split())) / len(w), best_sentence=None)


def test_rules():
    sim = _Sim()
    s = its.support_for("graph ranking of pages", "VERIFIED", "Ranking pages by links. A graph method.", "PageRank",
                        sim=sim, cfg=CFG)
    assert s["compared"] and s["basis"] == "abstract" and not s["record_may_differ"] and s["score"] is not None
    for st in ("HALLUCINATED", "NOT_FOUND", "UNVERIFIABLE", None):
        s = its.support_for("x y z", st, "an abstract", "a title", sim=sim, cfg=CFG)
        assert not s["compared"] and s["reason_not_compared"] == "no_document" and s["score"] is None, st
    for st in ("SUSPICIOUS", "NEEDS_VERIFICATION"):
        s = its.support_for("ranking pages", st, "Ranking pages by links.", "t", sim=sim, cfg=CFG)
        assert s["compared"] and s["record_may_differ"], st
    s = its.support_for("ranking pages", "VERIFIED", "Ranking pages by links.", "t", sim=sim, cfg=CFG, source="Google Scholar")
    assert s["compared"] and s["basis"] == "snippet" and s["level"] is None      # a Scholar snippet is not an abstract
    s = its.support_for("ranking pages", "VERIFIED", "Ranking pages by links.", "t", sim=sim, cfg=CFG, source="CrossRef")
    assert s["basis"] == "abstract"
    s = its.support_for("ranking pages", "VERIFIED", "", "Ranking pages", sim=sim, cfg=CFG)
    assert s["compared"] and s["basis"] == "title" and s["level"] is None and s["best_span"] == "Ranking pages"
    s = its.support_for("ranking pages", "VERIFIED", None, "", sim=sim, cfg=CFG)
    assert not s["compared"] and s["basis"] == "none" and s["reason_not_compared"] == "no_data"
    assert not its.support_for("a b", "VERIFIED", "x", "t", has_entry=False, sim=sim, cfg=CFG)["compared"]
    assert its.level_of(80, "abstract", CFG) == "high" and its.level_of(66, "abstract", CFG) == "high"
    assert its.level_of(50, "abstract", CFG) == "medium" and its.level_of(33, "abstract", CFG) == "low"
    assert its.level_of(80, "abstract", dict(CFG, show_levels=False)) is None


def test_max_per_sentence_real_model():
    """The score of a multi-sentence abstract = the best single sentence (c(r)'s semantic_match)."""
    abstract = ("We study bird migration across the Pacific. Transformers rely only on attention and drop recurrence. "
                "Our survey covers ninety coastal sites in two seasons.")
    sent = "The Transformer architecture uses attention instead of recurrent layers."
    with net_guard.block_external() as att:
        score, span = its.similarity(sent, abstract)
        singles = [its.similarity(sent, s)[0] for s in (
            "We study bird migration across the Pacific.", "Transformers rely only on attention and drop recurrence.",
            "Our survey covers ninety coastal sites in two seasons.")]
    assert att == [], att
    assert span == "Transformers rely only on attention and drop recurrence." and score == max(singles), (score, singles)
    assert 0 <= score <= 100


def test_annotate():
    sim = _Sim()
    results = [{"status": "VERIFIED", "record_abstract": "Graph ranking of web pages. Other text here.",
                "best_match": {"title": "PageRank"}},
               {"status": "HALLUCINATED", "record_abstract": "Unrelated record.", "best_match": {"title": "Other"}},
               {"status": "VERIFIED", "record_abstract": "", "best_match": {"title": "Random forests"}}]
    sent = "Graph ranking of web pages works (Page, 1999), and forests vote (Breiman, 2001)."
    cits = [{"kind": "matched", "entry_index": 0, "sentence": sent, "text": "(Page, 1999)", "item": "Page, 1999"},
            {"kind": "matched", "entry_index": 2, "sentence": sent, "text": "(Breiman, 2001)", "item": "Breiman, 2001"},
            {"kind": "matched", "entry_index": 1, "sentence": "Fake work exists (Fake, 2020).", "text": "(Fake, 2020)",
             "item": "Fake, 2020"},
            {"kind": "missing_in_list", "entry_index": None, "sentence": "X (Y, 2000).", "text": "(Y, 2000)", "item": "Y"},
            {"kind": "matched_raw", "entry_index": None, "sentence": "Z (W, 2001).", "text": "(W, 2001)", "item": "W"}]
    import checker.in_text_support as m
    old = m.settings
    m.settings = lambda: CFG
    try:
        its.annotate(cits, results, sim=sim)
    finally:
        m.settings = old
    a, b, c, d, e = (x["support"] for x in cits)
    assert a["sentence_clean"] == "Graph ranking of web pages works, and forests vote." and a["multi_source"]
    assert a["compared"] and a["basis"] == "abstract"
    assert b["compared"] and b["basis"] == "title" and b["multi_source"]
    assert not c["compared"] and c["reason_not_compared"] == "no_document"
    assert d is None
    assert not e["compared"] and e["reason_not_compared"] == "no_document"


def test_settings_and_reference():
    """1.2.0: the levels are off by default; the reference figures come from the calibration file."""
    import json
    cfg = its.settings()
    assert cfg["show_levels"] is False and its.level_of(80, "abstract", cfg) is None
    ref = its.reference()
    raw = json.loads(its.CALIBRATION_PATH.read_text(encoding="utf-8"))
    assert ref == raw and ref["papers"] == 20 and ref["n_true"] == 627 and ref["n_swapped"] == 623
    assert ref["swapped_median"] < ref["true_median"] and ref["auc"] == 0.756


if __name__ == "__main__":
    test_clean()
    test_rules()
    test_max_per_sentence_real_model()
    test_annotate()
    test_settings_and_reference()
    print("test_in_text_support: ALL PASS")
