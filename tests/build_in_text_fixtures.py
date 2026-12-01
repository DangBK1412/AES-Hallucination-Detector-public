# -*- coding: utf-8 -*-
"""3F round 1, task C: four SELF-AUTHORED short essays (no real essay's content; made-up authors and titles) to measure the
in-text citation check (checker/in_text_citations). Each essay seeds known cases and the ANSWER KEY is written next to it:
  apa_en.pdf       author-year, English: Müller listed / «Muller» cited, 2020a + 2020b, a single 2015a cited as «2015»,
                   a citation without a letter where 2020a and 2020b both exist, a wrong year, a misspelled surname, a
                   citation not in the list, an uncited entry, several sources in one parenthesis, narrative citations;
  apa_vi.pdf       author-year, Vietnamese: accented list / unaccented citation (Trần / Tran, Đặng / Dang), full Vietnamese
                   names (Nguyễn Văn Bình), an organization author, a legal-document number, a wrong year, a misspelled
                   surname, two citations not in the list, an uncited entry;
  numeric_en.pdf   numbered [n], English: [3-5], [10–11] (en dash), [2, 9], a number beyond the list ([14]), two uncited
                   entries;
  numeric_vi.pdf   numbered [n], Vietnamese: the printed numbering SKIPS 4 (1, 2, 3, 5, …, 9), so a list position and a
                   printed number differ (fix 4); [3, 5-7], a gap number ([4]), a number beyond the list ([10]).
ANSWERS[name] = {"citations": [(item, kind, entry_index)] in reading order, "uncited": [entry_index]}; `item` is what
in_text_citations reports as `item` for that citation, entry_index is 0-based in the reference list (for a mismatch: the
near entry, or None).
    python tests/build_in_text_fixtures.py [out_dir]          # default: tests/fixtures/in_text/
Rendered with reportlab (invariant=1) and the fonts registered by build_seeded_fixtures (Windows Times New Roman, else
Liberation Serif). Not PyMuPDF: its TrueType text maps "-" to a soft hyphen (U+00AD) in the text layer."""
import json
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "tests" / "fixtures" / "in_text"
PAGE_W, PAGE_H, LEFT, TOP, BOTTOM = 595, 842, 72, 80, 770

M, X, N = "matched", "mismatch", "missing_in_list"

DOCS = {
    "apa_en": {
        "title": "Attention, Memory and Ranking: A Short Review",
        "body": [
            ("1. Introduction", [
                "Attention-only architectures changed sequence modelling (Vaswani et al., 2017). Two later studies "
                "examined the same idea from different angles (Smith, 2020a; Smith, 2020b).",
                "Muller (2018) argued that memory cells remain useful, and Lee and Park (2022) compared both families "
                "on long documents.",
                "Ranking quality depends on the training signal (Vaswani et al., 2017; Lee & Park, 2022).",
            ]),
            ("2. Seeded problems", [
                "One review is cited with the wrong year here (Brown, 2018).",
                "Another review is cited with a misspelled surname (Jonson, 2021).",
                "A source that does not appear in the list at all is cited here (Kowalski, 2019).",
                "A citation without a year letter cannot tell the two Smith papers apart (Smith, 2020).",
                "A single lettered entry is still found when the letter is left out (Taylor, 2015).",
                "Okafor (2016) discussed the social cost of automated scoring.",
            ]),
        ],
        "refs": [
            "Vaswani, A., Shazeer, N., & Parmar, N. (2017). Attention-only sequence models. Journal of Invented "
            "Studies, 1(1), 1-10.",
            "Smith, J. (2020a). Revisiting attention for short texts. Journal of Invented Studies, 4(2), 11-20.",
            "Smith, J. (2020b). Attention under distribution shift. Journal of Invented Studies, 4(3), 21-30.",
            "Müller, K. (2018). Why memory cells still matter. Proceedings of the Imaginary Workshop, 31-40.",
            "Brown, T. (2019). A survey of neural ranking. Review of Made-up Research, 2, 41-50.",
            "Johnson, M. (2021). Long documents and neural ranking. Review of Made-up Research, 3, 51-60.",
            "Garcia, L. (2016). An uncited study of retrieval baselines. Journal of Invented Studies, 2(1), 61-70.",
            "Okafor, C. (2016). The social cost of automated scoring. Review of Made-up Research, 2, 91-99.",
            "Lee, D., & Park, S. (2022). Memory versus attention on long inputs. Journal of Invented Studies, 6(1), "
            "71-80.",
            "Taylor, R. (2015a). Training signals for ranking. Review of Made-up Research, 1, 81-90.",
        ],
        "answers": {
            "citations": [
                ("Vaswani et al., 2017", M, 0), ("Smith, 2020a", M, 1), ("Smith, 2020b", M, 2),
                ("Muller (2018)", M, 3), ("Lee and Park (2022)", M, 8),
                ("Vaswani et al., 2017", M, 0), ("Lee & Park, 2022", M, 8),
                ("Brown, 2018", X, 4), ("Jonson, 2021", X, 5), ("Kowalski, 2019", N, None),
                ("Smith, 2020", X, 1), ("Taylor, 2015", M, 9), ("Okafor (2016)", M, 7),
            ],
            "uncited": [6],
        },
    },
    "apa_vi": {
        "title": "Đánh giá năng lực tự học của sinh viên: tổng quan ngắn",
        "body": [
            ("1. Mở đầu", [
                "Năng lực tự học được nhiều nghiên cứu quan tâm (Tran và cộng sự, 2019). Theo Nguyễn Văn Bình (2020), "
                "sinh viên năm nhất cần được hướng dẫn cách lập kế hoạch học tập.",
                "Một số tác giả đề xuất thang đo riêng cho sinh viên sư phạm (Lê & Phạm, 2021). Kết quả tương tự cũng "
                "được ghi nhận ở khối kỹ thuật (Dang, 2022).",
                "Khung năng lực quốc gia đã nêu yêu cầu này (Bộ Giáo dục và Đào tạo, 2018), và Luật số 43/2019/QH14 "
                "quy định quyền tự chủ của cơ sở giáo dục.",
                "Nhóm tác giả ở Huế cũng khảo sát vấn đề này (Vo, 2020; Luong, 2017).",
            ]),
            ("2. Các lỗi cài sẵn", [
                "Một nguồn bị ghi sai năm (Phạm Thị Hoa, 2017).",
                "Một nguồn bị ghi sai chính tả họ (Luonq, 2017).",
                "Một nguồn không có trong danh mục (Đỗ, 2023).",
                "Một nguồn khác cũng không có trong danh mục (Trịnh Văn Long, 2016).",
                "Lặp lại một nguồn đúng theo cách viết đầy đủ dấu (Nguyễn Văn Bình, 2020).",
            ]),
        ],
        "refs": [
            "Trần, V. A., Lê, H., & Võ, T. (2019). Năng lực tự học của sinh viên đại học. Tạp chí Giáo dục Giả định, "
            "12(3), 1-10.",
            "Nguyễn Văn Bình. (2020). Hướng dẫn lập kế hoạch học tập cho sinh viên năm nhất. Nhà xuất bản Tự soạn.",
            "Lê, T. H., & Phạm, Q. (2021). Thang đo năng lực tự học cho sinh viên sư phạm. Tạp chí Giáo dục Giả định, "
            "14(1), 11-20.",
            "Phạm Thị Hoa. (2018). Động lực học tập của sinh viên. Nhà xuất bản Tự soạn.",
            "Đặng, Q. (2022). Tự học ở khối ngành kỹ thuật. Tạp chí Khoa học Giả định, 5(2), 21-30.",
            "Bộ Giáo dục và Đào tạo. (2018). Khung năng lực giả định cho người học. Tài liệu tự soạn.",
            "Hoàng, M. (2015). Một nguồn không được trích trong bài. Tạp chí Giáo dục Giả định, 8(1), 31-40.",
            "Võ, K. (2020). Khảo sát tự học tại Huế. Tạp chí Khoa học Giả định, 3(1), 41-50.",
            "Lương, T. (2017). Thói quen đọc của sinh viên. Tạp chí Khoa học Giả định, 1(2), 51-60.",
            "Luật Giáo dục (Luật số 43/2019/QH14) ngày 14/6/2019.",
        ],
        "answers": {
            "citations": [
                ("Tran và cộng sự, 2019", M, 0), ("Nguyễn Văn Bình (2020)", M, 1), ("Lê & Phạm, 2021", M, 2),
                ("Dang, 2022", M, 4), ("Bộ Giáo dục và Đào tạo, 2018", M, 5), ("43/2019/QH14", M, 9),
                ("Vo, 2020", M, 7), ("Luong, 2017", M, 8),
                ("Phạm Thị Hoa, 2017", X, 3), ("Luonq, 2017", X, 8), ("Đỗ, 2023", N, None),
                ("Trịnh Văn Long, 2016", N, None), ("Nguyễn Văn Bình, 2020", M, 1),
            ],
            "uncited": [6],
        },
    },
    "numeric_en": {
        "title": "Numbered Citations: A Short Test Essay",
        "body": [
            ("1. Background", [
                "Early systems used hand-written rules [1]. Later work replaced them with statistics [2, 9].",
                "Three studies compared rule sets on the same benchmark [3-5].",
                "A further study tuned the benchmark [6], and its follow-up added new languages [7].",
                "Two recent papers proposed neural alternatives [10–11].",
            ]),
            ("2. Seeded problems", [
                "This sentence cites a number beyond the end of the list [14].",
            ]),
        ],
        "refs": [f"[{i}] {a}, \"{t},\" Journal of Invented Studies, vol. {i}, pp. {i}0-{i}9, {y}."
                 for i, a, t, y in [
                     (1, "A. Rulemaker", "Hand-written rules for parsing", 2001),
                     (2, "B. Counter", "Counting words for parsing", 2004),
                     (3, "C. Bench", "A first benchmark of rule sets", 2006),
                     (4, "D. Bench", "A second benchmark of rule sets", 2007),
                     (5, "E. Bench", "A third benchmark of rule sets", 2008),
                     (6, "F. Tuner", "Tuning the benchmark", 2010),
                     (7, "G. Polyglot", "New languages for the benchmark", 2012),
                     (8, "H. Unused", "An uncited numbered entry", 2013),
                     (9, "I. Statman", "Statistics for parsing revisited", 2014),
                     (10, "J. Neural", "A neural parser", 2018),
                     (11, "K. Neural", "Another neural parser", 2019),
                     (12, "L. Unused", "A second uncited numbered entry", 2020)]],
        "answers": {
            "citations": [
                ("1", M, 0), ("2", M, 1), ("9", M, 8), ("3", M, 2), ("4", M, 3), ("5", M, 4), ("6", M, 5),
                ("7", M, 6), ("10", M, 9), ("11", M, 10), ("14", X, None),
            ],
            "uncited": [7, 11],
        },
    },
    "numeric_vi": {
        "title": "Trích dẫn đánh số: bài thử ngắn",
        "body": [
            ("1. Tổng quan", [
                "Các nghiên cứu đầu tiên dùng bảng hỏi giấy [1]. Về sau, khảo sát trực tuyến trở nên phổ biến [2].",
                "Nhiều tác giả so sánh hai cách thu thập dữ liệu [3, 5-7].",
                "Một nghiên cứu gần đây tổng hợp các kết quả trên [9], còn [8] bàn về đạo đức nghiên cứu.",
            ]),
            ("2. Các lỗi cài sẵn", [
                "Câu này trích số 4, nhưng danh mục bỏ qua số 4 [4].",
                "Câu này trích một số vượt quá danh mục [10].",
            ]),
        ],
        # the printed numbering skips 4: position 3 (0-based) carries the number 5, …, position 7 carries 9
        "refs": [f"[{n}] {a}, \"{t},\" Tạp chí Khoa học Giả định, số {n}, tr. {n}0-{n}9, {y}."
                 for n, a, t, y in [
                     (1, "A. Nguyễn", "Bảng hỏi giấy trong khảo sát sinh viên", 2005),
                     (2, "B. Trần", "Khảo sát trực tuyến", 2011),
                     (3, "C. Lê", "So sánh hai cách thu thập dữ liệu", 2013),
                     (5, "D. Phạm", "Dữ liệu trực tuyến và độ tin cậy", 2015),
                     (6, "E. Hoàng", "Tỷ lệ phản hồi của khảo sát", 2016),
                     (7, "G. Võ", "Sai số chọn mẫu", 2017),
                     (8, "H. Đặng", "Đạo đức trong nghiên cứu khảo sát", 2018),
                     (9, "K. Bùi", "Tổng hợp các nghiên cứu khảo sát", 2021)]],
        "answers": {
            "citations": [
                ("1", M, 0), ("2", M, 1), ("3", M, 2), ("5", M, 3), ("6", M, 4), ("7", M, 5), ("9", M, 7),
                ("8", M, 6), ("4", X, None), ("10", X, None),
            ],
            "uncited": [],
        },
    },
}
ANSWERS = {name: d["answers"] for name, d in DOCS.items()}


class _Writer:
    def __init__(self, path):
        from reportlab.pdfgen import canvas
        from tests import build_seeded_fixtures  # noqa: F401 -- registers the TNR / TNR-B fonts
        self.c = canvas.Canvas(str(path), pagesize=(PAGE_W, PAGE_H), invariant=1)
        self.n = 0
        self.new_page(first=True)

    def new_page(self, first=False):
        if not first:
            self.c.showPage()
        self.n += 1
        self.c.setFont("TNR", 10)
        self.c.drawString(PAGE_W / 2 - 4, PAGE_H - 815, str(self.n))
        self.y = TOP

    def line(self, text, size=12, bold=False, x=LEFT, lead=17):
        if self.y > BOTTOM:
            self.new_page()
        self.c.setFont("TNR-B" if bold else "TNR", size)
        self.c.drawString(x, PAGE_H - self.y, text)
        self.y += lead

    def heading(self, text, size=15):
        self.y += 6
        self.line(text, size=size, bold=True, lead=26)

    def para(self, text, width=86, indent=0):
        # break_on_hyphens=False: «Attention-only» / «[3-5]» never split at the hyphen across lines
        for i, ln in enumerate(textwrap.wrap(text, width=width, break_on_hyphens=False)):
            self.line(ln, x=LEFT + (indent if i else 0))
        self.y += 10

    def save(self):
        self.c.save()


def build_one(name, path):
    d = DOCS[name]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    w = _Writer(path)
    w.heading(d["title"], size=16)
    w.line("Self-authored test essay for the in-text citation check (all names and titles are made up)", size=10)
    w.y += 10
    for head, paras in d["body"]:
        w.heading(head)
        for p in paras:
            w.para(p)
    w.new_page()
    w.heading("TÀI LIỆU THAM KHẢO" if name.endswith("_vi") else "REFERENCES")
    for ref in d["refs"]:
        w.para(ref, width=84, indent=24)
    w.save()
    return Path(path)


def build(out_dir=OUT):
    out_dir = Path(out_dir)
    paths = [build_one(name, out_dir / f"{name}.pdf") for name in DOCS]
    (out_dir / "answers.json").write_text(json.dumps(ANSWERS, ensure_ascii=False, indent=1), encoding="utf-8")
    return paths


if __name__ == "__main__":
    for p in build(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT):
        print(p)
