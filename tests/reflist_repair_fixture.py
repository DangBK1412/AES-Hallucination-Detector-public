# -*- coding: utf-8 -*-
"""3A-1b: generates a FAKE PDF (self-authored, every author / title / DOI made up — "Example study …") to test
reference-list parsing: a page-broken entry, a DOI/URL wrapping right after "-", the year "n.d.", "(7th ed.)",
"… title? In Proceedings …", an IEEE list. Uses no real essay. Each line is placed by hand (insert_text) so the line
break / page break lands EXACTLY where it needs to be tested.
    build_apa(path) / build_ieee(path) -> path
"""
import fitz

PAGE_W, PAGE_H = 595, 842
LEFT, TOP, BOTTOM = 72, 90, 770
BODY, HEAD, LEAD, GAP = 12, 16, 18, 14
RUNNING_HEADER = "Example University - Example Midterm Report"


class _Writer:
    def __init__(self):
        self.doc = fitz.open()
        self.page = None
        self.y = None
        self.new_page()

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        n = len(self.doc)
        self.page.insert_text((LEFT, 40), RUNNING_HEADER, fontsize=9, fontname="helv")        # header repeated on every page
        self.page.insert_text((PAGE_W / 2 - 5, 815), str(n), fontsize=10, fontname="helv")   # page number at the bottom of the page
        self.y = TOP

    def heading(self, text):
        self.page.insert_text((LEFT, self.y), text, fontsize=HEAD, fontname="hebo")
        self.y += LEAD + GAP

    def para(self, lines, indent=0):
        """One paragraph: each element is ONE physical line; "\\f" = a page break right there (the rest goes to a new page)."""
        first = True
        for line in lines:
            if line == "\f":
                self.new_page()
                first = True
                continue
            if self.y > BOTTOM:
                self.new_page()
            x = LEFT if first else LEFT + indent
            self.page.insert_text((x, self.y), line, fontsize=BODY, fontname="tiro")
            self.y += LEAD
            first = False
        self.y += GAP

    def save(self, path):
        self.doc.save(str(path))
        self.doc.close()
        return path


def _body(w):
    w.heading("CHAPTER 1. INTRODUCTION")
    w.para(["This example report studies example systems (Nguyen, 2020; Tran & Le, 2021).",
            "Further examples are discussed by Pham (2019), Hoang (2022) and Vo (2018).",
            "Tools are described by Example Organization (n.d.), Bui (2020) and Dang (2023)."])
    w.heading("CHAPTER 2. CONCLUSION")
    w.para(["The examples above are invented and only exist to test the reference parser."])


def build_apa(path):
    w = _Writer()
    _body(w)
    w.new_page()
    w.heading("REFERENCES")
    w.para(["Nguyen, A. (2020). Example study one. Journal of Example Studies, 1(2), 3-4."], indent=36)
    # a. an APA entry broken across to the next page, the second part has the DOI
    w.para(["Tran, B., & Le, C. (2021). Example study two about broken pages. Journal of",
            "Example Research, 5(1), 10-20.",
            "\f",
            "https://doi.org/10.5555/example.2021.002"], indent=36)
    # b. a page-broken second part containing a year number (a fake-entry trap)
    w.para(["Pham, D. (2019). Example study three with a trap. In Proceedings of the Example",
            "\f",
            "Workshop 2019 (pp. 1-9). Example Press."], indent=36)
    # c. a DOI wrapping right after "-"
    w.para(["Hoang, E. (2022). Example study four. Example Letters, 7, 1-2. https://doi.org/10.1007/s12345-",
            "023-00001-x"], indent=36)
    # d. a URL wrapping right after "-"
    w.para(["Vo, F. (2018). Example study five. Example Review, 2, 5-6. https://ex-",
            "ample.org/papers/five"], indent=36)
    # e. an (n.d.) entry with "Retrieved October 20, 2026"
    w.para(["Example Organization. (n.d.). Example tool documentation. Retrieved October 20,",
            "2026, from https://example.org/docs/"], indent=36)
    # f. a book with "(7th ed.)"
    w.para(["Bui, G. (2020). Example handbook of methods (7th ed.). https://doi.org/10.5555/example.handbook"],
           indent=36)
    # g. proceedings "… title? In Proceedings of …"
    w.para(["Dang, H. (2023). Example study six: does it work? In Proceedings of the Example",
            "Conference (pp. 11-20). https://doi.org/10.5555/example.six"], indent=36)
    return w.save(path)


APA_EXPECTED = [
    {"start": "Nguyen, A.", "year": "2020", "title": "Example study one", "doi": None},
    {"start": "Tran, B.", "year": "2021", "title": "Example study two about broken pages",
     "doi": "10.5555/example.2021.002"},
    {"start": "Pham, D.", "year": "2019", "title": "Example study three with a trap", "doi": None, "contains": "Workshop 2019"},
    {"start": "Hoang, E.", "year": "2022", "title": "Example study four", "doi": "10.1007/s12345-023-00001-x"},
    {"start": "Vo, F.", "year": "2018", "title": "Example study five", "url": "https://ex-ample.org/papers/five"},
    {"start": "Example Organization.", "year": "n.d.", "title": "Example tool documentation",
     "url": "https://example.org/docs/"},
    {"start": "Bui, G.", "year": "2020", "title": "Example handbook of methods (7th ed.)",
     "doi": "10.5555/example.handbook"},
    {"start": "Dang, H.", "year": "2023", "title": "Example study six: does it work?", "doi": "10.5555/example.six"},
]


def build_ieee(path):
    w = _Writer()
    w.heading("CHAPTER 1. INTRODUCTION")
    w.para(["Example systems are studied in [1], [2], [3] and [4]."])
    w.new_page()
    w.heading("REFERENCES")
    w.para(["[1] A. Nguyen, \"Example study one,\" Example Journal, vol. 1, pp. 1-2, 2020."])
    w.para(["[2] B. Tran, \"Example study two,\" Example Journal, vol. 2, pp. 3-4, 2021."])
    # h. a page-broken IEEE entry; the second part has the DOI
    w.para(["[3] C. Le, \"Example study three,\" in Proc. Example Conf., 2022, pp. 5-6,",
            "\f",
            "doi: 10.5555/example.ieee.three."])
    w.para(["[4] D. Pham, \"Example study four,\" Example Letters, vol. 4, pp. 7-8, 2023."])
    return w.save(path)


def build_no_refs(path):
    """3A-1b task 0b: an essay with NO reference-list section; the body has sentences with year numbers and APA-style
    citations (a trap: a body sentence gets taken as an "entry" when the splitter scans the whole essay)."""
    w = _Writer()
    _body(w)
    w.heading("CHAPTER 3. DISCUSSION")
    w.para(["Nguyen, A. (2020) reported that example systems improved between 2018 and 2020 in every example test."])
    w.para(["In 2021 the example survey (Tran & Le, 2021) repeated the study with 120 example participants."])
    return w.save(path)


# 3A-1b task 0b: two APA entries glued in ONE paragraph (as when pymupdf4llm merges lines), the first ending with a URL with
# no period, the end of the second pushed into the next paragraph; plus a glued pair whose second entry has SEVERAL
# authors ("Hoang, I., & Vu, K."). A co-author list with "&" must not be split apart.
GLUED_MD = """# REFERENCES

Pham, D., Le, E., & Vo, F. (2009). Example study glued one. Retrieved March 21, 2011, from the Example website: http://example.org/glued-one.html Bui, G. (2010). Example study glued two: Teacher examples in the

knowledge age. Example City: Example Press.

Dang, H. (2019). Example study three. Example Journal, 5(2), 10-20. Hoang, I., & Vu, K. (2018). Example study glued four. Example Review, 1, 2-3.

Example Organization. (2015). Example study four. Example City: Example Press.

Jyoti Example, Deepa Sample (2020). Example study five. Example Letters, 3, 1-9.
"""


# 3B-4: pymupdf4llm turns HANGING-INDENT lines into bullets, including an entry's CONTINUATION lines
# ("- retrieval. …", "- https://doi.org/…"). The first entry has no bullet, the later ones do.
HANGING_INDENT_MD = """# REFERENCES

Nguyen, A. (2020). Example study one. Example Journal, 1(2), 3-4.

- Tran, B. (2019). Example study two about adaptive pruning for verifiable scholarly

   - retrieval. Proceedings of the Example Workshop on Systems, 88-97.

- Le, C. (2001). Example study three. Example Learning, 45(1), 5-32.

- https://doi.org/10.5555/example.three

- Pham, D. (2018). Example study four. Example Review, 2, 5-6.
"""


IEEE_EXPECTED = [
    {"start": "A. Nguyen", "year": "2020", "title": "Example study one", "doi": None},
    {"start": "B. Tran", "year": "2021", "title": "Example study two", "doi": None},
    {"start": "C. Le", "year": "2022", "title": "Example study three", "doi": "10.5555/example.ieee.three"},
    {"start": "D. Pham", "year": "2023", "title": "Example study four", "doi": None},
]
