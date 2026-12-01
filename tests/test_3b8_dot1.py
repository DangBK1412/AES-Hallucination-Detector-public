# -*- coding: utf-8 -*-
"""3B-8 batch 1 — regression test for reference splitting (repair mode). Self-authored or public-domain strings; no network.
    python eval/test_3b8_dot1.py
  i. markup: HTML tags / ` / ** stripped before splitting; title stops before "«. _Journal_»"; "«(Year) Title, _Journal_»" and
     "«(Year) _Book_»"; title no longer has a leading _ / "«(Year).»"
  h. bullet markers «- » / «• » / «* » removed from raw; a URL broken across a line break («Guidelines.\\npdf») is rejoined with no space; if the
     following line is a new sentence it is NOT joined
  b. sentence is not cut at a name initial («Aidan N. Gomez»): the Vaswani title comes out correct
  c. «H. Carter Edwards» -> surname «Edwards»; «P. A. Lewis», «A. Nguyen» unchanged
  g. URL / DOI contains no backtick `
  k. raw with a leading «- » -> after splitting, the format score (quality_score) EQUALS the score of the raw without «- »
  l. /compliance (repair=False) unchanged: _extract_common_fields outside repair mode still keeps the original raw
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402
import quality_score as qs  # noqa: E402
from citation_extractor import _extract_common_fields, _repair_mode  # noqa: E402


def fields(raw):
    with _repair_mode(True):
        return _extract_common_fields(raw)


def test_i_markup():
    d = fields("- Luo, X. G., Moffa, G., & Kuipers, J. (2021). Learning Bayesian networks from ordinal data. "
               "_Journal of Machine Learning Research_ , _22_ (266), 1–44.")
    assert d["title"] == "Learning Bayesian networks from ordinal data", d["title"]
    d = fields("- Akerlof G.A. and Kranton R.E. (2000) Economics and identity, _The Quarterly Journal of Economics_ , "
               "115, 3, 715–753.")
    assert d["title"] == "Economics and identity", d["title"]
    d = fields("- Newman M. (2010) _Networks: An Introduction_ , OUP Oxford.")
    assert d["title"] == "Networks: An Introduction", d["title"]
    d = fields('Serha, R. O. <u>et al.</u> "Ultra-long-living magnons in the quantum limit". <u>arXiv preprint</u> (2025).')
    assert d["title"] == "Ultra-long-living magnons in the quantum limit" and "<u>" not in d["raw"], d
    d = fields("Doe, J. (2020). **Bold heading** test of markup removal. _Journal of Tests_ , 1, 1-2.")
    assert "**" not in d["raw"] and "_" not in d["raw"] and d["title"] == "Bold heading test of markup removal", d
    d = fields("7. Kahan BC, Pham TM. When do composite estimands answer noncausal questions? _arXiv_ . June 2025.")
    assert d["title"] == "When do composite estimands answer noncausal questions?", d["title"]
    # italic title right after the author list (old form, bug O) still correct
    d = fields("K. Beck, _Test Driven Development: By Example_ . Addison-Wesley Professional, 2003.")
    assert d["title"] == "Test Driven Development: By Example", d["title"]
    print("i. markup: HTML / ` / ** stripped; stops before «. _Journal_»; «(Year) Title,» and «(Year) _Book_» -- pass")


def test_h_bullet_and_link_join():
    for b in ("- ", "• ", "* "):
        d = fields(b + "Doe, J. (2020). A self-written title for bullets. Journal of Tests, 1, 1-2.")
        assert d["raw"].startswith("Doe, J. (2020)") and d["first_author"] == "Doe", (b, d)
    c = [{"raw": "Org. (n.d.). Guide. Retrieved from https://example.org/files/Citation%20Guidelines. pdf",
          "url": "https://example.org/files/Citation%20Guidelines"}]
    ce.repair_link_hyphens(c, "Retrieved from https://example.org/files/Citation%20Guidelines.\npdf\nNext. (2020).")
    assert c[0]["raw"].endswith("Citation%20Guidelines.pdf") and c[0]["url"].endswith("Guidelines.pdf"), c
    c = [{"raw": "Doe, J. (2020). T. https://doi.org/10.1000/ abc.1", "doi": "10.1000/"}]
    ce.repair_link_hyphens(c, "Doe, J. (2020). T. https://doi.org/10.1000/\nabc.1\n")
    assert "10.1000/abc.1" in c[0]["raw"] and c[0]["doi"] == "10.1000/abc.1", c
    c = [{"raw": "See https://example.org/page. The next sentence.", "url": "https://example.org/page"}]
    ce.repair_link_hyphens(c, "See https://example.org/page.\nThe next sentence.")
    assert c[0]["raw"] == "See https://example.org/page. The next sentence.", c
    print("h. bullet markers removed from raw; URL / DOI broken across lines rejoined; new sentence not joined -- pass")


def test_b_initials():
    d = fields("- Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones, Aidan N. Gomez, Łukasz Kaiser, "
               "and Illia Polosukhin. Attention is all you need. In _Advances in Neural Information Processing Systems_ , "
               "volume 30, 2017.")
    assert d["title"] == "Attention is all you need", d["title"]
    assert ce._split_keep_initials("A. B. Smith and C. D. Jones. Title here. Venue")[0] == "A. B. Smith and C. D. Jones"
    # an initial at the end of the author list + a title starting with «A» (a new sentence): STILL cut correctly
    d = fields("Doe, M. E., Roe, A. & Poe, T. A. A self-written model of odor sampling. _Journal of Tests_ **17** , e1 (2021).")
    assert d["title"] == "A self-written model of odor sampling", d["title"]
    # IEEE: the title follows the author list, joined by a comma
    d = fields("S. Doe, J. de Roe Poe, J. Li and S. Narayan, Query bounds for self-written sampling, _J. Tests_ **71** "
               "(2024), no. 4, Art. 29.")
    assert d["title"] == "Query bounds for self-written sampling", d["title"]
    print("b. doesn't cut the sentence at an initial; the Vaswani title is correct -- pass")


def test_c_middle_name():
    assert ce.first_author_surname("H. Carter Edwards, Christian R. Trott, and Daniel Sunderland. Kokkos.") == "Edwards"
    assert ce.first_author_surname("P. A. Lewis, M. Salazar. X. 2020.") == "Lewis"
    assert ce.first_author_surname("[3] A. Nguyen, \"X,\" 2020.") == "Nguyen"
    assert ce.first_author_surname("- Nguyen, A. (2020). X.") == "Nguyen"
    assert ce.first_author_surname("A. Taylor and B. Dieuleveut. X. 2020.") == "Taylor"
    assert ce.first_author_surname("American Psychological Association. (2020). X.") is None
    print("c. «H. Carter Edwards» -> Edwards; the old forms are unchanged -- pass")


def test_g_backtick():
    d = fields("Anysphere. Cursor: The AI code editor. `https://cursor.com` , 2025. Accessed: 2026-07-20.")
    assert d["url"] == "https://cursor.com" and "`" not in d["raw"], d
    assert ce.URL_PATTERN_REPAIR.search("x `https://a.org/b`").group(0) == "https://a.org/b"
    assert ce.DOI_PATTERN_REPAIR.search("doi `10.1000/abc`").group(0) == "10.1000/abc"
    print("g. URL / DOI contain no ` -- pass")


def test_k_format_score_same_with_bullet():
    plain = "Quill, Z. (2021). A self-written title about lattices. Journal of Tests, 14(2), 55-71."
    a = fields("- " + plain)
    b = fields(plain)
    assert a["raw"] == b["raw"]
    sa = qs.format_compliance_score({"raw": a["raw"], "style": "APA"})
    sb = qs.format_compliance_score({"raw": b["raw"], "style": "APA"})
    assert sa == sb == 1.0, (sa, sb)
    print("k. raw with «- » -> after splitting, the format score equals the raw without «- » (1.0) -- pass")


def test_l_compliance_unchanged():
    raw = "- Doe, J. (2020). A self-written title. _Journal of Tests_ , 1, 1-2."
    d = _extract_common_fields(raw)              # outside repair mode (the /compliance path)
    assert d["raw"] == raw.strip() and "first_author" not in d, d
    print("l. outside repair mode (/compliance) the raw is kept as-is -- pass")


if __name__ == "__main__":
    test_i_markup()
    test_h_bullet_and_link_join()
    test_b_initials()
    test_c_middle_name()
    test_g_backtick()
    test_k_format_score_same_with_bullet()
    test_l_compliance_unchanged()
    print("ALL PASS")
