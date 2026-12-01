# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 2 — the splitter no longer takes the author list, the journal name, a page range or a note as the title.
Self-authored strings («Example …», «Doe»). Offline, no lookup.
    python tests/run_all.py tests/test_v2_title_fields.py
  a. ACM style «Ann Doe and Bo Roe. 2026. Title. arXiv:… / In Proceedings …»: the title is the sentence after «YYYY.»
     (not the author list, not the note after the arXiv id); the first author's surname comes from the full name; a lone
     organization author gives no surname; « in » inside a title does not end it
  b. an italic title right after an initials author list («Doe, J., Roe, I.A. _Title._ Example J. 43(5), 573 (2003)»,
     «Doe, W. O., and Roe, A. G. _Title_ (1927). Proceedings …») is the title, not the volume / page or the journal
  c. IEEE style without quotes («A. Doe and B. Roe, Example title, _Example Journal_ , vol. 4, 1972») -> the chunk after the
     authors; «A. Doe, B. Roe, Example title, 2025, URL …» -> the same
  d. unchanged forms: APA «Doe, J. (2020). Title. Journal», IEEE with quotes, italic journal after a plain title
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402


def _f(raw):
    with ce._repair_mode(True):
        return ce._extract_common_fields(raw)


def _check(cases):
    for raw, title, author, year in cases:
        c = _f(raw)
        assert (c["title"], c["first_author"], c["year"]) == (title, author, year), (raw, c["title"], c["first_author"], c["year"])


def test_a_acm():
    _check([
        ("Ann Doe and Bo Roe. 2026. Example Skill Security: Threat Models and Defenses. arXiv:2601.00001v1 "
         "doi:10.48550/arXiv.2601.00001 -", "Example Skill Security: Threat Models and Defenses", "Doe", "2026"),
        ("Ann Doe, Bo Roe, Cy J. Poe, and Di Moe. 2025. EXAMPLE: Benchmarking Example Agents Against Example Attacks. In "
         "Advances in Example Systems, Vol. 38. Example Press, 2243–2245.",
         "EXAMPLE: Benchmarking Example Agents Against Example Attacks", "Doe", "2025"),
        ("Ann Doe, Bo Roe, and Cy Poe. 2026. Example Harm: Lifecycle Attacks via Automated Construction. arXiv: "
         "2601.00002v2 doi:10.48550/arXiv.2601.00002 Example Conference 2026 Main (as reported on arXiv); cited version v2.",
         "Example Harm: Lifecycle Attacks via Automated Construction", "Doe", "2026"),
        ("Ann Doe, Bo Roe, et al. 2026. Example Speak: Cache Sharing Across Model Variants. In 23rd Example Symposium "
         "(EX 26). 319–338.", "Example Speak: Cache Sharing Across Model Variants", "Doe", "2026"),
        ("Ann Doe and Bo Roe. 2026. Benign in Isolation, Harmful in Composition: Example Risks. arXiv:2601.00003",
         "Benign in Isolation, Harmful in Composition: Example Risks", "Doe", "2026"),
        ("Example Energy Agency. 2025. Energy and Examples. Example Agency, Paris.", "Energy and Examples", None, "2025"),
    ])
    print("a. ACM «Authors. YYYY. Title.»: title after the year, surname from the full name, organizations skipped -- pass")


def test_b_italic_after_authors():
    _check([
        ("Doe, J., Roe, I.A. _Example epidemic model and simulations using seasonal rates._ Ex. Anal. Model. Simul. "
         "43(5), 573–600 (2003).", "Example epidemic model and simulations using seasonal rates", "Doe", "2003"),
        ("Doe, W. O., and Roe, A. G. _A contribution to the example theory of epidemics_ (1927). Proceedings of the example "
         "society. Series A, 115(772), 700-721.", "A contribution to the example theory of epidemics", "Doe", "1927"),
        ("Doe, A., Roe, D., Mao, X., & Pan, J. _The example epidemic model with switching._ Journal of Example Analysis, "
         "394(2), 496-516.(2012).", "The example epidemic model with switching", "Doe", "2012"),
    ])
    print("b. italic title right after the authors -> the title, not the volume / pages / journal -- pass")


def test_c_ieee_comma():
    _check([
        ("M. Doe, Complex balancing in example kinetic systems, _Archive for Example Mechanics_ , vol.49, no. 3, 1972, "
         "pp 187–194.", "Complex balancing in example kinetic systems", "Doe", "1972"),
        ("F. Doe and R. Roe, General example action kinetics, _Archive for Example Mechanics_ , vol. 47, no. 2, 1972, "
         "pp 81–116.", "General example action kinetics", "Doe", "1972"),
        ("M. Doe, P. Roe, M.-Y. Poe, Example spin texture in thin films, 2025, URL https://arxiv.org/abs/2501.00001.",
         "Example spin texture in thin films", "Doe", "2025"),
    ])
    print("c. IEEE without quotes: the chunk after the initials author list -- pass")


def test_d_unchanged():
    _check([
        ("Doe, J., & Roe, K. (2020). Example study of reference checking. Example Journal, 3(1), 1-2.",
         "Example study of reference checking", "Doe", "2020"),
        ('A. Doe and B. Roe, "Example quoted title," in Proc. Example Conf., 2019, pp. 1-5.', "Example quoted title",
         "Doe", "2019"),
        ("Doe, J. A. & Roe, C. Example study of odour coding. _Example Neurosci_ 7, 7 (2006).",
         "Example study of odour coding", "Doe", "2006"),
    ])
    print("d. APA, quoted IEEE and «Title. _Journal_» entries unchanged -- pass")


if __name__ == "__main__":
    test_a_acm()
    test_b_italic_after_authors()
    test_c_ieee_comma()
    test_d_unchanged()
    print("ALL PASS")
