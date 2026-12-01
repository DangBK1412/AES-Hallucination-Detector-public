# -*- coding: utf-8 -*-
"""3F round 1: the in-text citation check (checker/in_text_citations) — the 4 matching fixes, the three kinds
(matched / mismatch / missing_in_list) + uncited, the shared mapping (cited flag = citing sentence = `in_text`), and the
measurement on the self-authored fixtures tests/fixtures/in_text/ (answer key in tests/build_in_text_fixtures.ANSWERS).
Offline: pure text, PDF -> Markdown locally.
    python tests/test_in_text_citations.py
Prints the precision / recall per kind twice: the MATCHER on the true reference list of each fixture, and END TO END on the
list the reference parser extracts from the PDF (a parser error shows up only in the second)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from checker import in_text_citations as itc  # noqa: E402
from tests.build_in_text_fixtures import ANSWERS, DOCS  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "in_text"
KINDS = ("matched", "mismatch", "missing_in_list")


def _kinds(md, entries):
    return [(c["item"], c["kind"], c["entry_index"], c["reason_code"]) for c in itc.analyze(md, entries)["citations"]]


def test_fix1_accent_folding():
    ents = [{"raw": "Trần, V. A., Lê, H., & Võ, T. (2019). Một nghiên cứu."}, {"raw": "Muller, K. (2018). Memory."},
            {"raw": "Đặng, Q. (2022). Tự học."}]
    md = "Body (Tran và cộng sự, 2019). Müller (2018) said so (Dang, 2022).\n\n# References\n\nx"
    got = _kinds(md, ents)
    assert [(k, e) for _i, k, e, _r in got] == [("matched", 0), ("matched", 1), ("matched", 2)], got
    assert itc.fold("Trần") == "tran" and itc.fold("Müller") == "muller" and itc.fold("Đặng") == "dang"
    print("fix 1 (accent folding): pass")


def test_fix2_year_letters():
    ents = [{"raw": "Smith, J. (2020a). One."}, {"raw": "Smith, J. (2020b). Two."}, {"raw": "Taylor, R. (2015a). Three."},
            {"raw": "Lee, K. (2011). Four."}]
    md = ("A (Smith, 2020a). B (Smith, 2020b). C (Taylor, 2015). D (Smith, 2020). E (Lee, 2011b). F (Smith, 2020c)."
          "\n\n# References\n\nx")
    got = [(i, k, e, r) for i, k, e, r in _kinds(md, ents)]
    assert got == [("Smith, 2020a", "matched", 0, "exact"), ("Smith, 2020b", "matched", 1, "exact"),
                   ("Taylor, 2015", "matched", 2, "letter_not_in_text"),
                   ("Smith, 2020", "mismatch", 0, "ambiguous_year_letter"),
                   ("Lee, 2011b", "matched", 3, "letter_not_in_list"),
                   ("Smith, 2020c", "mismatch", 0, "year_letter_differs")], got
    # owner wording (2026-11-24): an ambiguous citation says which entries it could be
    amb = next(c for c in itc.analyze(md, ents)["citations"] if c["reason_code"] == "ambiguous_year_letter")
    assert amb["reason"] == "không rõ trỏ tới 2020a hay 2020b", amb["reason"]
    print("fix 2 (year letters kept): pass")


def test_fix3_ranges():
    assert itc._expand_numbers("3-5") == [3, 4, 5] and itc._expand_numbers("3–5") == [3, 4, 5]
    assert itc._expand_numbers("3, 5-7") == [3, 5, 6, 7] and itc._expand_numbers("1; 4") == [1, 4]
    assert itc._expand_numbers("3­5") == [3, 4, 5]                  # soft hyphen from some PDF text layers
    assert itc._expand_numbers("5-3") == [5, 3] and itc._expand_numbers("1-200") == [1, 200]   # not ranges: ends only
    ents = [{"raw": f"[{i}] A. Author{i}, \"Title {i},\" 2020."} for i in range(1, 8)]
    a = itc.analyze("Text [3-5] and [1, 6–7].\n\n# References\n\nx", ents)
    assert a["cited"] == [True, False, True, True, True, True, True], a["cited"]
    assert a["uncited"] == [1]
    print("fix 3 (ranges count every number): pass")


def test_fix4_one_mapping():
    """The printed number, not the list position, for BOTH the cited flag and the citing sentence (the numbering skips 4)."""
    from citation_inbody_check import in_body_citation_flags
    nums = [1, 2, 3, 5, 6]
    ents = [{"id": f"[{n}]", "raw": f"[{n}] A. Author{n}, \"Title {n},\" 2020."} for n in nums]
    md = "First [5]. Second [6].\n\n# References\n\nx"
    a = itc.analyze(md, ents)
    assert a["cited"] == [False, False, False, True, True], a["cited"]
    assert a["sentence_of"][3] == "First [5]." and a["sentence_of"][4] == "Second [6].", a["sentence_of"]
    assert in_body_citation_flags(ents, md) == a["cited"]
    # every flag has a sentence and every sentence a flag (the two can no longer disagree)
    assert all(bool(f) == (s is not None) for f, s in zip(a["cited"], a["sentence_of"]))
    # [4]: no entry carries it -> mismatch (gap), [9]: beyond the list
    b = itc.analyze("Gap [4]. Beyond [9].\n\n# References\n\nx", ents)
    assert [(c["kind"], c["reason_code"]) for c in b["citations"]] == [("mismatch", "no_entry_with_number"),
                                                                    ("mismatch", "number_out_of_range")]
    # an UNNUMBERED list cited by number: list position (as before); a number outside 1..N there is not a citation
    plain = [{"raw": "Smith, J. (2020). One."}, {"raw": "Lee, K. (2011). Two."}]
    c = itc.analyze("See [2]. Log line [137].\n\n# References\n\nx", plain)
    assert c["cited"] == [False, True] and c["ignored_numbers"] == ["[137]"] and len(c["citations"]) == 1
    print("fix 4 (one mapping for the flag and the sentence; printed numbers): pass")


def test_kinds_and_uncited():
    ents = [{"raw": "Brown, T. (2019). A survey."}, {"raw": "Johnson, M. (2021). Long documents."},
            {"raw": "Garcia, L. (2016). Never cited."}, {"raw": "Le, H. (2020). Short name."}]
    md = ("Wrong year (Brown, 2018). Misspelt (Jonson, 2021). Absent (Nguyen, 2021). Short names are never near "
          "(Lee, 2020).\n\n# References\n\nx")
    a = itc.analyze(md, ents)
    got = [(c["kind"], c["entry_index"], c["reason_code"]) for c in a["citations"]]
    assert got == [("mismatch", 0, "year_differs"), ("mismatch", 1, "surname_differs"),
                   ("missing_in_list", None, "not_in_list"), ("missing_in_list", None, "not_in_list")], got
    # Brown and Johnson are cited (wrongly) -> reported on the mismatch, not as uncited; their flag stays False
    assert a["uncited"] == [2, 3] and a["cited"] == [False, False, False, False], (a["uncited"], a["cited"])
    assert a["counts"] == {"matched": 0, "mismatch": 2, "missing_in_list": 2, "matched_raw": 0, "citations": 4,
                           "entries": 4, "cited_entries": 0, "uncited": 2}, a["counts"]
    # owner wording (2026-11-24): «trích sai: <lệch năm / lệch họ>, mục gần nhất <entry_index>»
    assert [c["reason"] for c in a["citations"]] == ["trích sai: lệch năm, mục gần nhất 0", "trích sai: lệch họ, mục gần nhất 1",
                                                     "không có trong danh mục", "không có trong danh mục"], a["citations"]
    print("kinds + uncited: pass")


def test_recognizer_edges():
    ents = [{"raw": "Nguyễn Văn Bình. (2020). Một cuốn sách."}, {"raw": "Bộ Giáo dục và Đào tạo. (2018). Khung."},
            {"raw": "Smith, J. (2019). One."}, {"raw": "O'Neil, C. (2016). Two."}]
    md = ("Theo Nguyễn Văn Bình (2020), (Nguồn: Bộ Giáo dục và Đào tạo, 2018). Twice (Smith, 2019, 2020). "
          "O'Neil (2016) wrote. Not citations: (Since 2019), (Hình 2, 2020), Table 3 (2019).\n\n# References\n\nx")
    got = [(c["item"], c["kind"], c["entry_index"]) for c in itc.analyze(md, ents)["citations"]]
    assert got == [("Nguyễn Văn Bình (2020)", "matched", 0), ("Nguồn: Bộ Giáo dục và Đào tạo, 2018", "matched", 1),
                   ("Smith, 2019, 2020", "matched", 2), ("Smith, 2019, 2020", "mismatch", 2),
                   ("O'Neil (2016)", "matched", 3)], got
    # found on the seeded fixtures: a narrative list with commas is read from its first name; a comma where a ";" belongs
    # between two sources reads BOTH (owner decision 2026-11-24; the separator error is CITE-INTEXT-FORMAT-01's)
    got = [(c["cands"][0], c["year"]) for c in itc.recognize(
        "Tran, Nguyen và Le (2019) nói. (Richards, 1997, Duddle, 2009; Simon, Smith & West, 2009) (Smith, 2019, p. 2020)")]
    assert got == [("Tran", "2019"), ("Richards", "1997"), ("Duddle", "2009"), ("Simon", "2009"), ("Smith", "2019")], got
    # found on the real D / old-dev data (2026-11-24): a lowercase Vietnamese letter is not a name start («mới (2021)»
    # gave «ới (2021)»); a possessive is dropped; a marker with a 0 is an interval / index, not a citation; the entry year
    # is the first year of its text, not the extractor's field (wrong for an entry merged with the next one)
    assert [c["item"] for c in itc.recognize("Theo báo cáo mới (2021), Đặng (2020) nói.")] == ["Đặng (2020)"]
    assert [c["cands"] for c in itc.recognize("Following Deci and Ryan’s (2000) view")] == [["Deci"]]
    assert [c["cands"] for c in itc.recognize("Ryan’s (2000) view")] == [["Ryan"]]
    z = itc.analyze("On [0, 1] and [0], see [2].\n\n# References\n\nx", [{"raw": "[1] A. B, 2020."}, {"raw": "[2] C. D, 2021."}])
    assert [c["item"] for c in z["citations"]] == ["2"] and z["ignored_numbers"] == ["[0, 1]", "[0]"], z
    assert itc.entry_key({"raw": "Han, J., Kamber, M., & Pei, J. 2011, Data Mining, 3rd edn.", "year": "2017"}) == \
        ("han", "2011", "")
    print("recognizer edges (Vietnamese full names, organizations, two years, stop words, comma lists, lowercase "
          "Vietnamese, possessives, [0], entry year): pass")


def test_pages_and_appendix():
    """Pages come from pdf_to_md's «<!-- Trang N -->» markers; an appendix AFTER the reference list is still scanned."""
    ents = [{"raw": "Smith, J. (2019). One."}, {"raw": "Lee, K. (2011). Two."}]
    md = ("\n\n<!-- Trang 1 -->\n\n# Intro\n\nFirst (Smith, 2019).\n\n<!-- Trang 2 -->\n\n# References\n\n"
          "Smith, J. (2019). One.\n\nLee, K. (2011). Two.\n\n<!-- Trang 3 -->\n\n# Phụ lục\n\nAppendix (Lee, 2011).\n")
    a = itc.analyze(md, ents)
    assert [(c["item"], c["page"]) for c in a["citations"]] == [("Smith, 2019", 1), ("Lee, 2011", 3)], a["citations"]
    assert a["cited"] == [True, True]
    print("pages + appendix after the list: pass")


# ---------------------------------------------------------------------------------------------------------------------
# author rules (owner review 2026-11-24, task 2), on entries shaped like the old-dev arXiv lists
# ---------------------------------------------------------------------------------------------------------------------
_JACKSON = [{"raw": "Jackson, J., Bradford, B., Hough, M., Myhill, A., Quinton, P., & Tyler, T. R. (2012). Why do people "
                    "comply with the law? British Journal of Criminology."},
            {"raw": "Jackson, J., Hough, M., Bradford, B., Hohl, K., & Kuha, J. (2012). Policing by consent. In Legitimacy "
                    "and Criminal Justice."}]
_CHAN = [{"raw": "Chan, J. C. C. (2026): “A one-author paper,” Journal."},
         {"raw": "Chan, J. C. C., and E. Eisenstat (2015): “Marginal likelihood estimation,” Computational Statistics."},
         {"raw": "Chan, J. C. C., and A. L. Grant (2015): “Pitfalls of estimating the marginal likelihood,” Econometrics."},
         {"raw": "Chan, J. C. C., X. Yu, and W. Zhang (2026): “Bayesian model comparison,” Journal."}]
_MARSMAN = [{"raw": "Marsman, M., Huth, K., Waldorp, L. J., & Ntzoufras, I. (2022). Objective Bayesian edge screening."},
            {"raw": "Marsman, M., & Rhemtulla, M. (2022). Guest editors’ introduction."}]


def _one(md, ents):
    return [(c["kind"], c["entry_index"], c["reason_code"]) for c in itc.analyze(md + "\n\n# References\n\nx",
                                                                                 ents)["citations"]]


def test_rule_a_extra_authors_pick_the_entry():
    """2a: an extra author in the citation picks the entry (by position: Hough second, not Bradford second)."""
    assert _one("A (Jackson, Hough, et al., 2012). B Jackson, Bradford, et al. (2012) said.", _JACKSON) == \
        [("matched", 1, "exact"), ("matched", 0, "exact")]
    assert _one("C (Chan and Grant, 2015). D (Chan & Eisenstat, 2015).", _CHAN) == \
        [("matched", 2, "exact"), ("matched", 1, "exact")]
    print("rule 2a (extra authors pick the entry): pass")


def test_rule_b_author_counts():
    """2b: «et al.» -> >= 3 authors; 1 author -> a 1-author entry; 2 authors -> exactly those 2."""
    assert _one("(Marsman et al., 2022) and (Marsman & Rhemtulla, 2022).", _MARSMAN) == \
        [("matched", 0, "exact"), ("matched", 1, "exact")]
    # «Chan (2026)» -> the one-author entry, never the 3-author Chan, Yu & Zhang (2026)
    assert _one("Chan (2026) and Chan et al. (2026).", _CHAN) == [("matched", 0, "exact"), ("matched", 3, "exact")]
    # one candidate whose authors don't fit -> mismatch «trích sai: lệch tác giả», not matched
    a = itc.analyze("See (Smith, 2020) and (Lee et al., 2019).\n\n# References\n\nx",
                    [{"raw": "Smith, J., & Brown, K. (2020). Two authors."}, {"raw": "Lee, K. (2019). One author."}])
    assert [(c["kind"], c["reason_code"], c["reason"]) for c in a["citations"]] == [
        ("mismatch", "authors_differ", "trích sai: lệch tác giả, mục gần nhất 0"),
        ("mismatch", "authors_differ", "trích sai: lệch tác giả, mục gần nhất 1")], a["citations"]
    assert a["uncited"] == [] and a["cited"] == [False, False]
    # an organization, or an entry whose author count can't be read, is not checked
    assert _one("(Bộ Giáo dục và Đào tạo, 2018)", [{"raw": "Bộ Giáo dục và Đào tạo. (2018). Khung."}]) == \
        [("matched", 0, "exact")]
    assert _one("(Nguyễn Văn Bình, 2020)", [{"raw": "Nguyễn Văn Bình. (2020). Sách."}]) == [("matched", 0, "exact")]
    print("rule 2b (author counts): pass")


def test_rule_c_still_ambiguous():
    """2c: still ambiguous after the rules -> mismatch «ambiguous_same_author_year»; the candidates are not uncited."""
    ents = [{"raw": "Zhang, S., Chen, Y., & Moustaki, I. (2026). DAG-CLIP."},
            {"raw": "Zhang, W., Wang, Y., & Gu, Y. (2026). Discrete causal representation learning."},
            {"raw": "Garcia, L. (2016). Never cited."}]
    a = itc.analyze("Zhang et al. (2026) showed it. (Zhang, Wang, & Gu, 2026)\n\n# References\n\nx", ents)
    got = [(c["kind"], c["reason_code"], c["candidates"]) for c in a["citations"]]
    assert got == [("mismatch", "ambiguous_same_author_year", [0, 1]), ("matched", "exact", [])], got
    assert a["citations"][0]["reason"] == "không rõ trỏ tới mục nào: các mục 0, 1 cùng tác giả đầu và năm"
    assert a["uncited"] == [2], a["uncited"]                # entry 0 is a candidate: not uncited
    print("rule 2c (still ambiguous -> ambiguous_same_author_year, candidates not uncited): pass")


def test_rule_d_reading():
    """2d: «Deci and Ryan’s … (2000)», multi-word organizations, surname prefixes (van, van de, de, von)."""
    ents = [{"raw": "Deci, E. L., & Ryan, R. M. (2000). The what and why of goal pursuits."},
            {"raw": "U.S. Department of Energy. (2022). Annual energy outlook."},
            {"raw": "van Ham, C., Smith, J., & Lee, K. (2016). A prefixed surname."},
            {"raw": "van de Geer, S., & Bühlmann, P. (2013). Another one."},
            {"raw": "Von Neumann, J. (1945). First draft."},
            {"raw": "de Boer, P. (2010). Lowercase prefix."}]
    md = ("Following Deci and Ryan’s Self-Determination Theory (2000), the Department of Energy (2022) reported it. "
          "See (van Ham et al., 2016; van de Geer & Bühlmann, 2013). Von Neumann (1945) and de Boer (2010) agree. "
          "Van Ham et al. (2016) too.")
    got = [(c["item"], c["kind"], c["entry_index"]) for c in itc.analyze(md + "\n\n# References\n\nx", ents)["citations"]]
    assert got == [("Deci and Ryan’s Self-Determination Theory (2000)", "matched", 0),
                   ("Department of Energy (2022)", "matched", 1),
                   ("van Ham et al., 2016", "matched", 2), ("van de Geer & Bühlmann, 2013", "matched", 3),
                   ("Von Neumann (1945)", "matched", 4), ("de Boer (2010)", "matched", 5),
                   ("Van Ham et al. (2016)", "matched", 2)], got
    assert itc.entry_key(ents[2])[0] == "ham" and itc.entry_key(ents[4])[0] == "neumann"
    # found on the real data (2026-11-24): a possessive is followed by the work's NAME only (capitalized words) —
    # «Moran’s _I_ are …» and «Laplace’s method, and …» are not possessive citations, the plain narrative after them is
    got = [(c["item"], c["kind"]) for c in itc.analyze(
        "Moran’s _I_ are both correlated with another statistic, Geary (1954). Laplace’s method, and Tierney and Kadane "
        "(1986).\n\n# References\n\nx", [{"raw": "Geary, R. C. (1954). The contiguity ratio."},
                                         {"raw": "Tierney, L., & Kadane, J. B. (1986). Accurate approximations."}])["citations"]]
    assert got == [("Geary (1954)", "matched"), ("Tierney and Kadane (1986)", "matched")], got
    print("rule 2d (possessive narrative, organizations, surname prefixes): pass")


def test_organization_abbreviations():
    """Owner request 2026-11-25: an organization entry with its abbreviation in brackets matches a citation by the
    abbreviation AND by the full name (D02, D06 of the real-data check)."""
    ents = [{"raw": "International Telecommunication Union [ITU]. (2024). Artificial intelligence trends."},
            {"raw": "Intergovernmental Panel on Climate Change (IPCC). (2019). Climate change and land."},
            {"raw": "Intergovernmental Panel on Climate Change (IPCC). (2021). The physical science basis."},
            {"raw": "UN Framework Convention on Climate Change (UNFCCC). (2015). The Paris Agreement."}]
    md = ("A (ITU, 2024). B (IPCC, 2021), and IPCC (2019) said. D (UNFCCC, 2015). E (International Telecommunication "
          "Union, 2024). F (Intergovernmental Panel on Climate Change [IPCC], 2019). G (IPCC, 2020).")
    got = [(c["item"], c["kind"], c["entry_index"], c["reason_code"]) for c in itc.analyze(
        md + "\n\n# References\n\nx", ents)["citations"]]
    assert got == [("ITU, 2024", "matched", 0, "exact"), ("IPCC, 2021", "matched", 2, "exact"),
                   ("IPCC (2019)", "matched", 1, "exact"), ("UNFCCC, 2015", "matched", 3, "exact"),
                   ("International Telecommunication Union, 2024", "matched", 0, "exact"),
                   ("Intergovernmental Panel on Climate Change [IPCC], 2019", "matched", 1, "exact"),
                   ("IPCC, 2020", "mismatch", 1, "year_differs")], got
    assert itc.entry_abbreviations(ents[0]) == {"itu"} and itc.entry_abbreviations({"raw": "Smith, J. (2020). A (BMI) study."}) == set()
    print("organization abbreviations: pass")


def test_multi_year_citations():
    """Owner request 2026-11-25: «Schelling, 1969, 1971a,b» = three citations (1969, 1971a, 1971b), in a parenthesis and
    in a narrative; a page number is not a year."""
    ents = [{"raw": "Schelling T.C. (1969) Models of segregation."}, {"raw": "Schelling T.C. (1971a) Dynamic models."},
            {"raw": "Schelling T.C. (1971b) On the ecology of micromotives."}, {"raw": "Schelling T.C. (2006) Micromotives."}]
    md = "A (Schelling, 1969, 1971a,b). B Schelling (1969, 1971a,b, 2006) wrote. C (Schelling, 1969, p. 488)."
    got = [(c["kind"], c["entry_index"]) for c in itc.analyze(md + "\n\n# References\n\nx", ents)["citations"]]
    assert got == [("matched", 0), ("matched", 1), ("matched", 2),
                   ("matched", 0), ("matched", 1), ("matched", 2), ("matched", 3), ("matched", 0)], got
    assert itc._year_run("1969, 1971a,b, 2006")[0] == [("1969", ""), ("1971", "a"), ("1971", "b"), ("2006", "")]
    assert itc._year_run("2019, p. 23")[0] == [("2019", "")]
    print("multi-year citations: pass")


def test_acronym_from_initials():
    """1e (owner 2026-11-25): an organization's abbreviation matches the initials of its full name (of / the / for / on /
    and / và / của skipped), even when the entry writes no abbreviation; only for an all-capital citation."""
    ents = [{"raw": "World Health Organization. (2019). Preventing chronic diseases."},
            {"raw": "United Nations Educational, Scientific and Cultural Organization (2020). Report."},
            {"raw": "Bộ Giáo dục và Đào tạo. (2018). Khung."},
            {"raw": "Who, A. B. (2018). A person called Who."}]
    assert itc.entry_acronym(ents[0]) == "who" and itc.entry_acronym(ents[3]) is None
    assert itc.entry_acronym(ents[2]) == "bgddt"
    assert _one("(WHO, 2019) and (World Health Organization, 2019) and (BGDĐT, 2018).", ents) == \
        [("matched", 0, "exact"), ("matched", 0, "exact"), ("matched", 2, "exact")]
    # «Who, A. B.» is a person: «(Who, 2019)» (not all capitals) matches the person only
    assert _one("(Who, 2018)", ents) == [("matched", 3, "exact")]
    print("acronyms from initials: pass")


def test_cited_by_title():
    """1e: a citation by the document's title instead of its author -> mismatch «cited_by_title», entry = that document."""
    ents = [{"raw": "Diễn đàn Kinh tế Thế giới. (2021). _Global Competitiveness Report 2020-2021_. Retrieved from x."},
            {"raw": "Smith, J. (2020). Another paper."}]
    a = itc.analyze("As reported (Global Competitiveness Report, 2021).\n\n# References\n\nx", ents)
    c = a["citations"][0]
    assert (c["kind"], c["entry_index"], c["reason_code"]) == ("mismatch", 0, "cited_by_title"), c
    assert c["reason"] == "trích bằng tên tài liệu thay vì tác giả, mục 0"
    assert a["uncited"] == [1]
    # one word, or the wrong year, is not a title citation
    assert _one("(Global, 2021) and (Global Competitiveness Report, 2019).", ents) == \
        [("missing_in_list", None, "not_in_list"), ("missing_in_list", None, "not_in_list")]
    print("cited by title: pass")


def test_raw_list_fallback():
    """1e: before flagging missing_in_list / year_differs, the first-author surname + year is looked up in the reference
    section's text BEFORE the splitter (BACKLOG 12 fixtures: «van …» merged, Chernov's head cut, Geweke / Creal
    economics-style runs). Found -> matched_raw / in_raw_list_unsplit, with the snippet; the entry holding it is not
    uncited; not found -> the flag stays."""
    from step01_parse_sections import attach_full_text, parse_sections
    from citation_extractor import parse_references_from_sections
    backlog = ROOT / "tests" / "fixtures" / "backlog"

    def run(name, body):
        md = (backlog / name).read_text(encoding="utf-8")
        secs = parse_sections(md)
        attach_full_text(secs)
        refs = parse_references_from_sections(secs, repair=True)
        text = md.replace("# Intro\n\nBody.", "# Intro\n\nThe text. " + body)
        return itc.analyze(text, refs), itc.analyze(text, refs, raw_fallback=False)

    a, before = run("van_prefix_entries.md", "See (van Bork et al., 2021), van de Geer and Bühlmann (2013), "
                                             "(van Ham et al., 2016), (Tyler, 2006), (Nobody, 2011).")
    got = [(c["item"], c["kind"], c["reason_code"], c["entry_index"]) for c in a["citations"]]
    assert got == [("van Bork et al., 2021", "matched_raw", "in_raw_list_unsplit", 0),
                   ("van de Geer and Bühlmann (2013)", "matched_raw", "in_raw_list_unsplit", 0),
                   ("van Ham et al., 2016", "matched_raw", "in_raw_list_unsplit", 2),
                   ("Tyler, 2006", "matched", "exact", 0), ("Nobody, 2011", "missing_in_list", "not_in_list", None)], got
    assert "van Bork, R., Rhemtulla, M." in a["citations"][0]["raw_snippet"]
    assert [c["kind"] for c in before["citations"]][:3] == ["missing_in_list"] * 3      # without the fallback
    assert 2 not in a["uncited"] and a["counts"]["matched_raw"] == 3
    a, _ = run("entry_head_cut_mixed_name_order.md", "Chernov, Gallant, Ghysels, and Tauchen (2003) said.")
    c = a["citations"][0]
    assert (c["kind"], c["entry_index"]) == ("matched_raw", 1) and "Chernov, M., A. R. Gallant" in c["raw_snippet"], c
    assert 1 not in a["uncited"]
    a, _ = run("econ_same_author_years.md", "Geweke (1999) and Creal (2017) and Geweke (1989) and Creal (2011).")
    got = [(c["item"], c["kind"], c["entry_index"]) for c in a["citations"]]
    assert got == [("Geweke (1999)", "matched_raw", 1), ("Creal (2017)", "matched_raw", 0),
                   ("Geweke (1989)", "matched", 1), ("Creal (2011)", "mismatch", 0)], got   # 2011 in no text: flag kept
    print("raw-list fallback (van, Chernov, Geweke / Creal): pass")


def test_entry_author_counts():
    """Author counts read from entries (rule 2b depends on them), including the shapes found on the real data."""
    def count(raw):
        a = itc.entry_authors({"raw": raw})
        return a["count"], a["etal"]
    assert count("Chan, J. C. C., and E. Eisenstat (2015): “Marginal likelihood …”") == (2, False)
    assert count("Marsman, M., van den Bergh, D., & Haslbeck, J. M. B. (2025). Bayesian …") == (3, False)
    assert count("McMichael, A. J., G. E., & S. R. D. (2004). The epidemiological …") == (3, False)   # initials only
    assert count("Anderson, B. R. O'G. (1991). Imagined communities.") == (1, False)                  # «O'G.»
    assert count("King, M. L., Jr. (1963). Letter.") == (1, False)
    assert count("Orlando, S., Miceli, M., Ono, M., et al. 2025, A&A, 699, A305") == (3, True)
    assert count("Nguyễn Văn Bình. (2020). Hướng dẫn.") == (1, False)
    assert count("Nguyễn Văn A, Trần Thị B (2020). Hai tác giả.") == (2, False)
    assert count("Bộ Giáo dục và Đào tạo. (2018). Khung.") == (None, False)                          # organization
    assert count("[3] A. Rulemaker and B. Counter, \"Rules,\" Journal, 2001.") == (2, False)
    print("entry author counts: pass")


# ---------------------------------------------------------------------------------------------------------------------
# measurement on the fixtures
# ---------------------------------------------------------------------------------------------------------------------
def _score(pred, gold, pred_uncited, gold_uncited):
    """pred / gold: [(item, kind, entry)] in reading order (the recognizer is checked to give the same items)."""
    assert [p[0] for p in pred] == [g[0] for g in gold], ([p[0] for p in pred], [g[0] for g in gold])
    tally = {k: {"tp": 0, "fp": 0, "fn": 0} for k in KINDS + ("matched_raw", "uncited")}
    for (_i, pk, pe), (_j, gk, ge) in zip(pred, gold):
        ok = pk == gk and (pe == ge or gk == "missing_in_list")
        if ok:
            tally[gk]["tp"] += 1
        else:
            tally[pk]["fp"] += 1
            tally[gk]["fn"] += 1
    ps, gs = set(pred_uncited), set(gold_uncited)
    tally["uncited"] = {"tp": len(ps & gs), "fp": len(ps - gs), "fn": len(gs - ps)}
    return tally


def _add(total, t):
    for k, v in t.items():
        for m in v:
            total[k][m] += v[m]


def _pr(v):
    p = v["tp"] / (v["tp"] + v["fp"]) if v["tp"] + v["fp"] else None
    r = v["tp"] / (v["tp"] + v["fn"]) if v["tp"] + v["fn"] else None
    return p, r


def _fmt(total):
    out = []
    for k, v in total.items():
        p, r = _pr(v)
        out.append(f"{k}: P={'—' if p is None else f'{p:.2f}'} R={'—' if r is None else f'{r:.2f}'} "
                   f"(tp {v['tp']}, fp {v['fp']}, fn {v['fn']})")
    return "; ".join(out)


def _map_parsed(true_refs, parsed):
    """true entry index -> parsed entry index (the parsed raw starts like the true one), or None if the parser lost it."""
    def norm(s):                                           # the parser drops the «[n] » marker from the raw text
        return itc.fold(itc._ENTRY_LEAD.sub("", s or "", count=1))
    out = {}
    for i, t in enumerate(true_refs):
        key = norm(t)[:28]
        out[i] = next((j for j, p in enumerate(parsed) if norm(p.get("raw")).startswith(key)), None)
    return out


def test_fixtures():
    from checker.run_context import RunContext
    from checker import one_step_check as osc
    matcher = {k: {"tp": 0, "fp": 0, "fn": 0} for k in KINDS + ("matched_raw", "uncited")}
    e2e = {k: {"tp": 0, "fp": 0, "fn": 0} for k in KINDS + ("matched_raw", "uncited")}
    false_missing_matcher, false_missing_e2e, raw_e2e = [], [], []
    for name, ans in ANSWERS.items():
        ctx = RunContext(str(FIX / f"{name}.pdf"))
        gold = [tuple(x) for x in ans["citations"]]
        # 1. the matcher on the TRUE list (the builder's entries), over the PDF's own text
        true_refs = DOCS[name]["refs"]
        a = itc.analyze(ctx.md_text, [{"raw": r} for r in true_refs])
        pred = [(c["item"], c["kind"], c["entry_index"]) for c in a["citations"]]
        _add(matcher, _score(pred, gold, a["uncited"], ans["uncited"]))
        false_missing_matcher += [(name, p[0]) for p, g in zip(pred, gold)
                                  if p[1] == "missing_in_list" and g[1] != "missing_in_list"]
        # 2. end to end: the list the parser extracts (main flow), gold entries mapped onto it
        refs = osc.references(ctx, fallback=False)
        b = osc.in_text_analysis(ctx, refs)
        m = _map_parsed(true_refs, refs)
        gold2 = [(i, k, m[e] if e is not None else None) for i, k, e in gold]
        pred2 = [(c["item"], c["kind"], c["entry_index"]) for c in b["citations"]]
        gold_unc2 = [m[e] for e in ans["uncited"] if m[e] is not None]
        _add(e2e, _score(pred2, gold2, b["uncited"], gold_unc2))
        false_missing_e2e += [(name, p[0]) for p, g in zip(pred2, gold2)
                              if p[1] == "missing_in_list" and g[1] != "missing_in_list"]
        raw_e2e += [(name, p[0]) for p in pred2 if p[1] == "matched_raw"]
        # the main flow's cited flag and citing sentence are the same mapping as the in_text block
        assert all(bool(f) == (s is not None) for f, s in zip(b["cited"], b["sentence_of"])), name
    print("fixtures, matcher on the true lists:", _fmt(matcher))
    print("fixtures, end to end (parsed lists):", _fmt(e2e))
    print("false missing_in_list on correct citations: matcher", false_missing_matcher, "| end to end",
          false_missing_e2e)
    assert not false_missing_matcher, false_missing_matcher
    for k, v in matcher.items():
        assert v["fp"] == 0 and v["fn"] == 0, (k, v)
    # end to end: the known parser merge in apa_en (Okafor… + Lee & Park… -> one entry) made 2 false missing_in_list
    # until round 1e; the raw-list fallback finds Lee & Park in the original text: matched_raw, not an error
    assert not false_missing_e2e, false_missing_e2e
    assert raw_e2e == [("apa_en", "Lee and Park (2022)"), ("apa_en", "Lee & Park, 2022")], raw_e2e
    print("test_fixtures: pass")


def test_cite_duty_01_shares_the_matcher():
    """CITE-DUTY-01's cross-check (direction A and B) on PDF spans uses the same matcher: on the seeded base essay the
    verdict is unchanged; on a hand-made entry list the evidence names the kind of error."""
    from checker import compliance_checks_v1 as cc
    findings = cc.run_all(str(ROOT / "tests" / "fixtures" / "seeded" / "base.pdf"))
    xref = next(f for f in findings if f["clause_id"] == "CITE-DUTY-01" and f.get("sub") == "xref")
    assert xref["status"] == cc.PASS, xref
    a = itc.analyze_text("Wrong year (Brown, 2018). Absent (Nguyen, 2021).",
                         [{"raw": "Brown, T. (2019). A survey."}], sentences=False)
    assert [(c["kind"], c["reason_code"]) for c in a["citations"]] == [("mismatch", "year_differs"),
                                                                    ("missing_in_list", "not_in_list")]
    print(f"CITE-DUTY-01 on the shared matcher: pass (seeded base: {xref['message'][:90]}…)")


def test_json_block():
    sys.path.insert(0, str(ROOT / "tests"))
    ents = [{"raw": "Smith, J. (2019). One."}, {"raw": "Lee, K. (2011). Two."}]
    blk = itc.json_block(itc.analyze("A (Smith, 2019). B (Kowalski, 2020).\n\n# References\n\nx", ents))
    assert set(blk) == {"citations", "uncited", "counts"} and blk["uncited"] == [1]
    assert set(blk["citations"][0]) == {"text", "item", "page", "sentence", "kind", "entry_index", "reason", "reason_code",
                                       "candidates", "style", "raw_snippet"}
    assert itc.empty_block()["citations"] == [] and itc.empty_block()["counts"]["citations"] == 0
    print("json block: pass")


def test_1f_given_name_first_lists():
    """1f cause 1 (BACKLOG 14): a «Given-name Surname» list (NeurIPS / ICLR / ACL style, year at the end) -> surname = the
    last word of the first author, year = the last year outside URLs / DOIs; decided for the whole list. Self-authored."""
    ents = [{"raw": "Alma Quentin and Boris Varga. A made-up study of folds. Journal of Invented Methods, 4(2):11–20, 2021. "
                    "doi: 10.1234/2019.5678."},
            {"raw": "Celia M. Ostrander, Dmitri Pell, and Erna Holt. Another invented paper. In Proceedings of an Imaginary "
                    "Conference, 2019. URL https://arxiv.org/abs/2005.01234."},
            {"raw": "Farid Nouri. A third invented paper. Invented Letters, 7:1–9, 2023."},
            {"raw": "Gwen van Doorn and Hal Ibsen. A fourth invented paper. Invented Review, 2:3–4, 2018."}]
    assert all(itc.given_first_shape(e) for e in ents)
    a = itc.analyze("A (Quentin and Varga, 2021), Ostrander et al. (2019), (Nouri, 2023; van Doorn & Ibsen, 2018), "
                    "(Varga, 2021).\n\n# References\n\nx", ents)
    got = [(c["item"], c["kind"], c["entry_index"], c["reason_code"]) for c in a["citations"]]
    assert got == [("Quentin and Varga, 2021", "matched", 0, "exact"), ("Ostrander et al. (2019)", "matched", 1, "exact"),
                   ("Nouri, 2023", "matched", 2, "exact"), ("van Doorn & Ibsen, 2018", "matched", 3, "exact"),
                   ("Varga, 2021", "missing_in_list", None, "not_in_list")], got     # Varga is the 2nd author
    assert itc.entry_authors(ents[1], given_first=True)["count"] == 3                # middle initial does not split
    # not this style: APA, Vietnamese full names with the year after them, Vancouver; and a list with < 3 such entries
    for raw in ("Smith, J. (2020). X.", "Nguyễn Văn Bình. (2020). Sách.", "Byrska-Bishop M, Evani US, Zhao X (2022). X."):
        assert not itc.given_first_shape({"raw": raw}), raw
    mixed = [ents[0], {"raw": "Smith, J. (2020). X."}, {"raw": "Lee, K. (2019). Y."}, {"raw": "Moe, P. (2018). Z."}]
    assert itc._Index(mixed).given_first is False
    print("1f cause 1 («Given-name Surname» lists): pass")


def test_1f_entries_before_the_heading():
    """1f cause 2 (BACKLOG 14): PDF text read out of column order puts part of the list BEFORE the «References»
    heading. Those entries are cut out of the body (never read as citations) and matched as an extra list ->
    matched_raw «in_list_before_heading»; the main list is unchanged. Self-authored."""
    md = ("# Intro\n\nWe follow (Abel, 2018) loosely; see also (Bram et al., 2019), Cobb (2020) and (Zane, 2022).\n\n"
          "Bram, T., Dorn, K., & Ewe, L. (2019). An invented paper on folds. Journal of Invented Studies, 3, 1-9.\n\n"
          "12\n\n"
          "Cobb, R. (2020). Another invented paper. Invented Letters, 4, 10-19.\n\n"
          "Dell, S. (2021). A third invented paper. Invented Review, 5, 20-29.\n\n"
          "## References\n\nAbel, P. (2018). The first invented paper. Journal of Invented Studies, 1, 1-5.\n\n"
          "Zane, Q. (2022). The last invented paper. Invented Letters, 9, 1-2.\n")
    ents = [{"raw": "Abel, P. (2018). The first invented paper. Journal of Invented Studies, 1, 1-5."},
            {"raw": "Zane, Q. (2022). The last invented paper. Invented Letters, 9, 1-2."}]
    a = itc.analyze(md, ents)
    got = [(c["item"], c["kind"], c["reason_code"]) for c in a["citations"]]
    assert got == [("Abel, 2018", "matched", "exact"), ("Bram et al., 2019", "matched_raw", "in_list_before_heading"),
                   ("Cobb (2020)", "matched_raw", "in_list_before_heading"), ("Zane, 2022", "matched", "exact")], got
    assert a["citations"][1]["raw_snippet"].startswith("Bram, T., Dorn, K., & Ewe, L. (2019)")
    # the entries before the heading are not read as citations («Cobb, R. (2020)» would be a narrative otherwise)
    assert len(a["citations"]) == 4
    # fewer than 3 entry paragraphs before the heading: not a cut list
    two = md.replace("Dell, S. (2021). A third invented paper. Invented Review, 5, 20-29.\n\n", "")
    two = two.replace("Bram, T., Dorn, K., & Ewe, L. (2019). An invented paper on folds. Journal of Invented Studies, "
                      "3, 1-9.\n\n", "Some closing words of the conclusion.\n\n")
    assert not [c for c in itc.analyze(two, ents)["citations"] if c["reason_code"] == "in_list_before_heading"]
    print("1f cause 2 (entries before the reference heading): pass")


def test_1f_several_reference_lists():
    """1f cause 3 (BACKLOG 14): a second reference list (a supplement) is used too: a source listed only there ->
    matched_raw «in_other_reference_list»; the lines of ANY reference list are never read as in-text citations (an
    appendix line «Feller, and L. Moss (2016).» was a missing_in_list before). Self-authored."""
    md = ("# Intro\n\nMain text (Abel, 2018).\n\n## References\n\n"
          "Abel, P. (2018). The first invented paper. Journal of Invented Studies, 1, 1-5.\n\n"
          "Bram, T. (2019). Another invented paper. Invented Letters, 2, 6-9.\n\n"
          "# Supplementary material\n\nSupplement text cites Stone (2023) and (Bram, 2019).\n\n## References\n\n"
          "- S. Stone (2023). A supplement-only invented paper. Invented Review, 7.\n\n"
          "- P. Ding, A. Feller, and L. Moss (2016). Another supplement-only invented paper. Invented Letters, 3.\n\n"
          "- T. Bram (2019). Another invented paper. Invented Letters, 2, 6-9.\n")
    ents = [{"raw": "Abel, P. (2018). The first invented paper. Journal of Invented Studies, 1, 1-5."},
            {"raw": "Bram, T. (2019). Another invented paper. Invented Letters, 2, 6-9."}]
    a = itc.analyze(md, ents)
    got = [(c["item"], c["kind"], c["reason_code"]) for c in a["citations"]]
    assert got == [("Abel, 2018", "matched", "exact"), ("Stone (2023)", "matched_raw", "in_other_reference_list"),
                   ("Bram, 2019", "matched", "exact")], got
    assert not any("Moss" in c["item"] or "Ding" in c["item"] for c in a["citations"])   # list lines are not citations
    print("1f cause 3 (several reference lists): pass")


def test_1f_initials_before_surname_in_citations():
    """1f cause 4 (BACKLOG 14): a citation that writes initials before the surname («J. P. Brodie & J. Strader 2006»,
    «E. Vasiliev & H. Baumgardt (2021)») is read by its surnames; an initial after the surname («(Abel, P., 2018)») is
    not an author either. Self-authored names."""
    ents = [{"raw": "Brodie, J. P., & Strader, J. 2006, Invented Review, 44, 193"},
            {"raw": "Vasiliev, E., & Baumgardt, H. 2021, Invented Notices, 505, 5978"},
            {"raw": "Abel, P. (2018). An invented paper."},
            {"raw": "Milone, A. P., & Marino, A. F. 2022, Invented Universe, 8, 359"}]
    md = ("See (J. P. Brodie & J. Strader 2006), E. Vasiliev & H. Baumgardt (2021), (Abel, P., 2018) and (A. P. Milone & "
          "A. F. Marino 2022).\n\n# References\n\nx")
    got = [(c["item"], c["kind"], c["entry_index"], c["reason_code"]) for c in itc.analyze(md, ents)["citations"]]
    assert got == [("J. P. Brodie & J. Strader 2006", "matched", 0, "exact"),
                   ("E. Vasiliev & H. Baumgardt (2021)", "matched", 1, "exact"),
                   ("Abel, P., 2018", "matched", 2, "exact"),
                   ("A. P. Milone & A. F. Marino 2022", "matched", 3, "exact")], got
    assert itc.cit_authors("J. P. Brodie & J. Strader")["names"] == ["brodie", "strader"]
    print("1f cause 4 (initials before the surname in citations): pass")


def test_1f_only_the_authors_before_the_year():
    """1f cause 5 (BACKLOG 14): only the author list right before the year is read — not a sentence word («Notably»,
    «Similarly», «However», «e.g.»), an acronym before the names («MPs, …»), or other text («RSD, a scaled measure of
    variance, …», «[Fe/H] ≈ −1.45, …»). An organization keeps its whole name. Self-authored names."""
    ents = [{"raw": "Lee, D., Mora, E., & Wolf, C. (2020). An invented paper."},
            {"raw": "Gratt, R. G., Bragg, A., & Lucas, S. 2004, Invented Review, 42, 385"},
            {"raw": "Jolson, N. L., & Leone, F. C. 1964, Invented Statistics, 1"},
            {"raw": "Dunbar, K. J., Kondo, M., & Walsh, P. (2021). Another invented paper."},
            {"raw": "Harlow, W. E. 2010, Invented Catalogue"},
            {"raw": "Brody, J. P., & Strand, J. 2006, Invented Annual, 44, 193"},
            {"raw": "World Health Organization. (2019). An invented report."},
            {"raw": "Bộ Giáo dục và Đào tạo. (2018). Khung tự soạn."}]
    md = ("Notably, Lee, Mora and Wolf (2020) agree (MPs, R. Gratt et al. 2004). The (RSD, a scaled measure of variance, "
          "Jolson & Leone 1964) is used. Similarly, Dunbar et al. (2021) find it ([Fe/H] ≈ −1.45, W. E. Harlow 2010) "
          "(e.g., J. P. Brody & J. Strand 2006) (WHO, 2019) (Bộ Giáo dục và Đào tạo, 2018).\n\n# References\n\nx")
    got = [(c["kind"], c["entry_index"]) for c in itc.analyze(md, ents)["citations"]]
    assert got == [("matched", 0), ("matched", 1), ("matched", 2), ("matched", 3), ("matched", 4), ("matched", 5),
                   ("matched", 6), ("matched", 7)], got
    assert itc._author_tail("Notably, Lee, Mora and Wolf")[0] == "Lee, Mora and Wolf"
    assert itc._author_tail("MPs, R. Gratt et al.")[0] == "R. Gratt et al."
    assert itc._author_tail("Bộ Giáo dục và Đào tạo, ")[0] == "Bộ Giáo dục và Đào tạo, "        # no change
    print("1f cause 5 (only the authors right before the year): pass")


def test_1f_not_citations():
    """1f cause 6 (BACKLOG 13 / 14): grant and project numbers, a DOI, an «ID 2016», a model name glued to a year, a
    footnote inserted inside a parenthesis and Miller indices beyond a numbered list are not citations. Self-authored
    codes."""
    for t in ("(Invented Discovery Grant ABCDE-2025-05734)", "(SEED-Project XYZ-2022-11-131)", "(Reference: QRS-2023-1-05)",
              "(ABCDEF-2025-A09)", "(doi: 10.99999/ABC/04434/ 2025)", "(Cycle 1 GO proposal, ID 2016, PI A. Writer)",
              "(InventedPotential2014)", "(Writer, > ∗Corresponding author. I thank a colleague for a fruitful exchange "
              "at a meeting in 2025. 1 2011)"):
        assert itc.recognize(t) == [], t
    # real citations still are, also with a range-like or DOI-free form
    assert [c["cands"] for c in itc.recognize("(Doisneau, 2019) and (Smith, 2020a, b)")] == [["Doisneau"], ["Smith"],
                                                                                            ["Smith"]]
    ents = [{"raw": f"[{i}] A. Author{i}, Invented title {i}, 2020."} for i in range(1, 46)]
    a = itc.analyze("Planes [110] and [111], reference [3], and [46].\n\n# References\n\nx", ents)
    assert [(c["item"], c["kind"]) for c in a["citations"]] == [("3", "matched"), ("46", "mismatch")]
    assert a["ignored_numbers"] == ["[110]", "[111]"]
    print("1f cause 6 (grant codes, DOI, ID, model names, footnotes, Miller indices are not citations): pass")


def test_1f_initials_prefixes_diacritics():
    """1f cause 7 (BACKLOG 13 / 14): «Y.-f.» is an initial, not an author; a prefixed surname («van der Vaart») is not a
    document title (no cited_by_title); a diacritic written as a separate character in the PDF text («Krajnovi´c»,
    «Pr¨uss-Ust¨un») is part of the name and folds away. Self-authored names."""
    assert itc.entry_authors({"raw": "Fong, Y.-f., T. Lim, and X. Meng (2022). An invented paper."})["count"] == 3
    ents = [{"raw": "Fong, Y.-f., T. Lim, and X. Meng (2022). An invented paper."},
            {"raw": "Shu, C. (2019). On an invented test. Journal of Invented Studies. van der Vaart, A. W. (2000). "
                    "Invented asymptotic statistics."},
            {"raw": "Krajnović, D., Bacon, R., & Capp, M. (2008). Another invented paper."},
            {"raw": "Prüss-Ustün, A., Barr, J., & Cole, T. (2014). A third invented paper."}]
    raw = "\n\n".join(e["raw"] for e in ents)
    md = ("A Fong, Lim, and Meng (2022), (van der Vaart, 2000, Chap. 11), (Krajnovi´c et al. 2008) and (Pr¨uss-Ust¨un et "
          "al., 2014).\n\n# References\n\n" + raw + "\n")
    got = [(c["kind"], c["reason_code"]) for c in itc.analyze(md, ents)["citations"]]
    assert got == [("matched", "exact"), ("matched_raw", "in_raw_list_unsplit"), ("matched", "exact"),
                   ("matched", "exact")], got
    assert itc.fold("Krajnovi´c") == itc.fold("Krajnović") == "krajnovic"
    print("1f cause 7 («Y.-f.», prefixed surnames vs titles, separated diacritics): pass")


if __name__ == "__main__":
    test_fix1_accent_folding()
    test_fix2_year_letters()
    test_fix3_ranges()
    test_fix4_one_mapping()
    test_kinds_and_uncited()
    test_recognizer_edges()
    test_pages_and_appendix()
    test_rule_a_extra_authors_pick_the_entry()
    test_rule_b_author_counts()
    test_rule_c_still_ambiguous()
    test_rule_d_reading()
    test_entry_author_counts()
    test_organization_abbreviations()
    test_multi_year_citations()
    test_acronym_from_initials()
    test_cited_by_title()
    test_raw_list_fallback()
    test_json_block()
    test_cite_duty_01_shares_the_matcher()
    test_1f_given_name_first_lists()
    test_1f_entries_before_the_heading()
    test_1f_several_reference_lists()
    test_1f_initials_before_surname_in_citations()
    test_1f_only_the_authors_before_the_year()
    test_1f_not_citations()
    test_1f_initials_prefixes_diacritics()
    test_fixtures()
    print("\nAll test_in_text_citations.py tests passed.")
