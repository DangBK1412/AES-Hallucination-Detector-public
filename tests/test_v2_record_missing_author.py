# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 5 — a title-matching record with NO author (eval/changes/VIEC_3A-7.md on the archive branch, item 1).
Self-authored entries («Example …», «Nguyen»), simulated lookups, under tests/net_guard.
    python tests/run_all.py tests/test_v2_record_missing_author.py
  a = the record's author match, y = its year match (title already matches >= 85):
    a = None (record has no author), y = True  -> SUSPICIOUS («Nghi vấn»), reason «bản ghi không có tác giả để đối chiếu; năm khớp»
    a = None,                        y = None  -> NEEDS_VERIFICATION, reason «bản ghi không có tác giả và năm để đối chiếu»
    a = None,                        y = False -> unchanged (SUSPICIOUS, year mismatch)
  unchanged: the record has an author (a = True -> VERIFIED); the ENTRY has no person author (an organization) -> VERIFIED;
  already SUSPICIOUS for a dead link -> stays SUSPICIOUS (the stricter), the reason added; the rule switched off -> as v1
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import verifier  # noqa: E402
from tests.test_verify_author_year import TITLE, _cand, _verify  # noqa: E402

RAW = f"Nguyen, A. (2020). {TITLE}. Example Journal, 4(2), 10-20."
ORG = f"Example Association. (2020). {TITLE}. Example Press."


def _rec(**k):
    d = _cand(**k)
    return d


def test_rule():
    r = _verify(RAW, crossref=[_rec(authors=(), year=2020)])
    assert r["status"] == "SUSPICIOUS" and "không có tác giả để đối chiếu; năm khớp" in r["explanation"], (r["status"],
                                                                                                         r["explanation"])
    r = _verify(RAW, crossref=[_rec(authors=(), year=None)])
    assert r["status"] == "NEEDS_VERIFICATION" and "không có tác giả và năm" in r["explanation"], (r["status"],
                                                                                                r["explanation"])
    r = _verify(RAW.replace("(2020)", "(2012)"), crossref=[_rec(authors=("Nguyen",), year=2020)])
    assert r["status"] == "SUSPICIOUS" and "lệch năm" in r["explanation"], r["explanation"]
    print("a = None: y True -> SUSPICIOUS, y None -> NEEDS_VERIFICATION; y False unchanged -- pass")


def test_unchanged():
    assert _verify(RAW, crossref=[_rec(authors=("Nguyen",), year=2020)])["status"] == "VERIFIED"
    r = _verify(ORG, crossref=[_rec(authors=(), year=2020)])
    assert r["status"] == "VERIFIED" and not r.get("record_missing_author"), (r["status"], r["explanation"])
    saved = verifier.RECORD_MISSING_AUTHOR_RULE
    verifier.RECORD_MISSING_AUTHOR_RULE = False
    try:
        assert _verify(RAW, crossref=[_rec(authors=(), year=2020)])["status"] == "VERIFIED"
    finally:
        verifier.RECORD_MISSING_AUTHOR_RULE = saved
    print("unchanged: record with an author, an organization entry, the rule off -- pass")


def test_dead_link_keeps_stricter():
    raw = RAW + " https://example.org/paper"
    saved = verifier.check_link_alive
    from tests import test_verify_author_year as t
    with t._lookup(crossref=[_rec(authors=(), year=None)]):
        verifier.check_link_alive = lambda url: False
        try:
            r = verifier.verify_citation(t._cit(raw), t._checker(), use_crossref=True)
        finally:
            verifier.check_link_alive = saved
    assert r["status"] == "SUSPICIOUS" and "không có tác giả và năm" in r["explanation"], (r["status"], r["explanation"])
    print("already SUSPICIOUS (dead link) + no record author/year -> stays SUSPICIOUS, reason added -- pass")


if __name__ == "__main__":
    test_rule()
    test_unchanged()
    test_dead_link_keeps_stricter()
    print("ALL PASS")
