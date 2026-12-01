# -*- coding: utf-8 -*-
"""
SEEDED-ERROR fixture set for the 10 findings of checker/compliance_checks_v1.py (13th
feedback round, Task 4).

  base      : complies with the regulations at every point the 10 checks can read.
  <variant> : IDENTICAL to base, differing by EXACTLY 1 deliberately seeded error.

Uses reportlab (not Word): the checks in this batch only read GEOMETRY (bbox, font,
font size) and TEXT from the PDF, so they don't depend on the rendering engine. The
Word-dependent parts (the real pt value of "1.5 lines", the width of 1 tab) are NOT
calibrated here -- see eval/golden_fixture_calibration_2026-09-23.md.

Run:
    python eval/build_seeded_fixtures.py      # writes eval/fixtures/seeded/*.pdf
"""
import copy
from pathlib import Path

import reportlab
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# PINNED (round 30, task 0b): the committed fixture PDFs are only deterministic (byte-for-byte) on EXACTLY this reportlab version
# (text/font measurement can differ between versions even with the same Canvas(invariant=1)) — matches requirements.txt.
# eval/test_fixtures_match_builder.py checks this and clearly reports "wrong reportlab version" instead of wrongly reporting
# "content differs from the builder" when the machine has a different version installed.
PINNED_REPORTLAB_VERSION = "4.5.1"

OUT_DIR = Path(__file__).resolve().parent / "fixtures" / "seeded"
# 1.0.0: the font folder is configurable (CITATION_FIXTURE_FONTS) so fixtures can be built on Linux / Docker. The ORIGINAL fonts
# (used to build the committed PDFs) are Windows' Times New Roman / Arial; if absent, Liberation Serif / Sans are used (same
# metrics, with Vietnamese diacritics). REFERENCE_FONTS = the exact original fonts are in use -> only then can the output be
# compared BYTE for byte with the committed fixtures.
import os  # noqa: E402
_FONTS = Path(os.environ.get("CITATION_FIXTURE_FONTS") or r"C:\Windows\Fonts")
_FONT_FILES = {"TNR": ("times.ttf", "LiberationSerif-Regular.ttf"), "TNR-B": ("timesbd.ttf", "LiberationSerif-Bold.ttf"),
               "TNR-I": ("timesi.ttf", "LiberationSerif-Italic.ttf"), "Arial": ("arial.ttf", "LiberationSans-Regular.ttf")}


def font_path(name):
    """The font file for a fixture font name: the original Windows font first, then Liberation; none -> None."""
    return next((_FONTS / f for f in _FONT_FILES[name] if (_FONTS / f).is_file()), None)


REFERENCE_FONTS = all((_FONTS / files[0]).is_file() for files in _FONT_FILES.values())
FONTS_AVAILABLE = all(font_path(n) for n in _FONT_FILES)
for name in _FONT_FILES:
    if font_path(name):
        pdfmetrics.registerFont(TTFont(name, str(font_path(name))))

BODY_SIZE = 13
# Word's "1.5 lines" with Times New Roman 13pt = 22.42pt: measured on 3 real theses (Word) + a WPS file,
# eval/typography_constants_2026-09-24.json -- converges to 22.42-22.44pt = 1.5 x 14.949pt (TNR 13pt single spacing).
# (Before the 15th feedback round the fixture used 19.5pt = 13*1.5 -- a SELF-CHOSEN value, NOT Word's.)
LEADING = 1.5 * 1.1499 * BODY_SIZE
SINGLE_LEADING = 1.1499 * BODY_SIZE  # single spacing
TAB = 1.27 * cm

# ---------------------------------------------------------------------------
# Base content -- blocks: (kind, data). Each variant edits a copy.
# ---------------------------------------------------------------------------
COVER_LINES = [("VIETNAM GENERAL CONFEDERATION OF LABOUR", 14, False), ("TON DUC THANG UNIVERSITY", 14, True),
               ("FACULTY OF INFORMATION TECHNOLOGY", 14, True), ("NGUYEN VAN AN", 14, True),
               ("AUTOMATED THESIS FORMAT CHECKER", 24, True), ("UNDERGRADUATE THESIS OF", 22, True),
               ("SOFTWARE ENGINEERING", 22, True), ("HO CHI MINH CITY, YEAR 2025", 14, True)]
SUBCOVER_LINES = [("VIETNAM GENERAL CONFEDERATION OF LABOUR", 14, False), ("TON DUC THANG UNIVERSITY", 14, True),
                  ("FACULTY OF INFORMATION TECHNOLOGY", 14, True), ("NGUYEN VAN AN - 520H0001", 14, True),
                  ("AUTOMATED THESIS FORMAT CHECKER", 22, True), ("UNDERGRADUATE THESIS OF", 20, True),
                  ("SOFTWARE ENGINEERING", 20, True), ("Advised by", 14, False), ("Dr. Tran Van B", 14, True),
                  ("HO CHI MINH CITY, YEAR 2025", 14, True)]
BASE_FRONT = [
    ("cover", COVER_LINES),
    ("cover", SUBCOVER_LINES),
    ("title", "LỜI CẢM ƠN"),
    ("line", "Tôi xin chân thành cảm ơn Thầy/Cô hướng dẫn đã tận tình giúp đỡ."),
    ("title", "LỜI CAM ĐOAN"),
    ("line", "Tôi xin cam đoan đây là công trình nghiên cứu của riêng tôi."),
    ("title", "TÓM TẮT"),
    ("line", "Khóa luận trình bày hệ thống kiểm tra định dạng tự động."),
    ("title", "ABSTRACT"),
    ("line", "This thesis presents an automated formatting checker."),
    ("title", "MỤC LỤC"),
    ("line", "CHƯƠNG 1. MỞ ĐẦU ........ 1"),
    ("line", "CHƯƠNG 6. KẾT LUẬN ........ 8"),
    ("title", "DANH MỤC HÌNH VẼ"),
    ("line", "Hình 1.1 Sơ đồ kiến trúc hệ thống mẫu ........ 2"),
    ("line", "Hình 1.2 Luồng xử lý một lần kiểm tra ........ 2"),
    ("title", "DANH MỤC BẢNG BIỂU"),
    ("line", "Bảng 1.1 Bảng dữ liệu mẫu ........ 2"),
    ("line", "Bảng 1.2 Bảng kết quả mẫu ........ 2"),
    ("title", "DANH MỤC CÁC CHỮ VIẾT TẮT"),
    ("line", "API        Application Programming Interface"),
    ("line", "CNTT      Công nghệ Thông tin"),
    ("line", "CSDL      Cơ sở dữ liệu"),
    ("line", "NLP        Natural Language Processing"),
    ("line", "PDF        Portable Document Format"),
]

P_INTRO = ("Việc kiểm tra định dạng khóa luận tại Khoa Công nghệ Thông tin (CNTT) hiện chủ yếu được thực hiện thủ "
           "công bởi giảng viên hướng dẫn. Tran (2016) cho thấy trong những năm gần đây sự tiến bộ vượt bậc của "
           "khoa học kỹ thuật đã định hình lại phương thức vận hành của các quy trình kiểm tra tài liệu học thuật. "
           "Zhang và Hanks (2018) cũng cho biết việc tự động hóa các bước kiểm tra lặp lại giúp giảm đáng kể thời "
           "gian phản hồi cho sinh viên trong suốt quá trình viết.")
P_PDF = ("Hệ thống đọc tệp Portable Document Format (PDF) do sinh viên nộp và trích xuất vị trí, phông chữ, cỡ chữ "
         "của từng đoạn văn bản. Tran và cộng sự (2019) nhấn mạnh tính khả thi của việc kết hợp phân tích bố cục PDF "
         "với quy định trình bày văn bản (Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009). Kết quả kiểm tra "
         "được trả về cho giảng viên kèm số liệu cụ thể cho từng điều khoản đã được kiểm.")
P_API = ("Mỗi phép kiểm được đóng gói sau một Application Programming Interface (API) thống nhất để giao diện web "
         "gọi tới. Các mô hình Natural Language Processing (NLP) chỉ được dùng ở những điều khoản cần hiểu ngữ nghĩa, "
         "còn phần lớn điều khoản định dạng được kiểm tra hoàn toàn tất định bằng quy tắc. Kết quả của mỗi lần chạy "
         "được lưu vào Cơ sở dữ liệu (CSDL) để đối chiếu giữa các phiên bản nộp của cùng một sinh viên.")
P_LEGAL = ("Việc lưu trữ dữ liệu cá nhân của sinh viên tuân theo Luật số 68/2014/QH13 và Nghị định số "
           "23/2015/NĐ-CP về chứng thực bản sao, do các tệp nộp có thể chứa thông tin định danh. API của hệ "
           "thống vì vậy chỉ trả về kết quả kiểm tra, không trả về nội dung gốc của khóa luận cho bên thứ ba.")
P_TAB_MENTION = ("Bảng 1.1 dưới đây tóm tắt số điều khoản được kiểm ở mỗi nhóm; tiêu đề bảng được đặt phía trên "
                 "bảng theo đúng quy định, và mọi số liệu trong CSDL đều được đối chiếu lại với bảng này.")
P_FIG_MENTION = ("Kiến trúc tổng thể của hệ thống được trình bày trong Hình 1.1 dưới đây; tiêu đề hình được đặt phía "
                 "dưới hình, và nguồn của hình được ghi ngay trong tiêu đề theo đúng hướng dẫn trích dẫn.")
P_CH2 = ("Chương này trình bày tổng quan các công trình liên quan tới việc tự động kiểm tra định dạng văn bản học "
         "thuật, bao gồm các công cụ thương mại và các nghiên cứu sử dụng phân tích bố cục tài liệu. Các công cụ "
         "hiện có chủ yếu hỗ trợ chuẩn trích dẫn phổ biến và ít hỗ trợ quy định riêng của từng trường.")
P_CH2B = ("Phần này so sánh các cách tiếp cận dựa trên quy tắc với các cách tiếp cận dựa trên mô hình học máy. "
          "Cách tiếp cận dựa trên quy tắc cho kết quả tất định và giải thích được cho từng vi phạm, trong khi mô "
          "hình học máy phù hợp hơn với các điều khoản mang tính ngữ nghĩa như nghĩa vụ trích dẫn nguồn. Hai công trình "
          "gần đây (Department of Finance and Administration, 2006; Scheinin, 2009) cũng nhận định tương tự.")

P_TAB_MENTION2 = ("Bảng 1.2 tiếp theo cho thấy kết quả chạy thử trên ba tệp mẫu; tiêu đề bảng cũng được đặt phía "
                  "trên bảng, và mỗi hàng của bảng được đối chiếu lại với dữ liệu trong CSDL. Đoạn văn này cố ý viết dài hơn một chút để giữa hai khối bảng hoặc hình liên tiếp luôn có khoảng cách đủ xa, giống cách trình bày của luận văn đã được biên tập kỹ: mỗi tiêu đề chỉ thuộc về đúng một bảng hoặc một hình và không thể bị nhầm sang khối kề bên trong phép đo hình học. Nhờ vậy bộ mẫu gieo lỗi kiểm tra được vị trí đặt tiêu đề mà không phụ thuộc vào cách từng luận văn thật dàn trang.")
P_FIG_MENTION2 = ("Luồng xử lý một lần kiểm tra được minh họa trong Hình 1.2 dưới đây, từ bước đọc tệp PDF tới bước "
                  "trả kết quả cho giảng viên qua API của hệ thống. Đoạn văn này cố ý viết dài hơn một chút để giữa hai khối bảng hoặc hình liên tiếp luôn có khoảng cách đủ xa, giống cách trình bày của luận văn đã được biên tập kỹ: mỗi tiêu đề chỉ thuộc về đúng một bảng hoặc một hình và không thể bị nhầm sang khối kề bên trong phép đo hình học. Nhờ vậy bộ mẫu gieo lỗi kiểm tra được vị trí đặt tiêu đề mà không phụ thuộc vào cách từng luận văn thật dàn trang.")
P_EQ = "Điểm tuân thủ của một bài được tính theo công thức sau, với a là số điều khoản đạt và b là hằng số hiệu chỉnh:"
P_CH3 = ("Chương này trình bày cơ sở lý thuyết về phân tích bố cục tài liệu, gồm cách đọc phông chữ, cỡ chữ và vị trí "
         "từng dòng chữ từ tệp PDF do sinh viên nộp, cùng các khái niệm về lề trang và dãn dòng dùng ở phần sau. Hệ "
         "thống dùng API riêng cho mỗi phép kiểm; mỗi phép kiểm trả về đúng ba trạng thái và ghi kết quả vào CSDL. Các "
         "mô hình NLP chỉ hỗ trợ các điều khoản ngữ nghĩa, còn phần định dạng chỉ cần tệp PDF và quy tắc cố định. Sinh "
         "viên khoa CNTT nộp khóa luận dạng PDF nên toàn bộ phép kiểm chạy được mà không cần tệp nguồn.")
P_CH4 = ("Chương này mô tả phương pháp thực hiện: mỗi điều khoản trong quy định được chuyển thành một phép kiểm độc "
         "lập, có bộ tệp mẫu gieo lỗi tương ứng. Mỗi tệp mẫu chỉ khác tệp chuẩn đúng một lỗi, và phép kiểm được coi là "
         "đạt khi bắt đúng lỗi đã gieo mà không báo thêm lỗi nào khác. Các điều khoản ngữ nghĩa dùng mô hình NLP "
         "nên không nằm trong lô kiểm tất định này.")
P_CH5 = ("Chương này trình bày kết quả chạy thử trên ba luận văn thật và bàn luận về các trường hợp không kiểm được. "
         "Các phép kiểm về trích dẫn cho kết quả rõ ràng nhất vì sự có mặt của trích dẫn trong thân bài quan sát được "
         "trực tiếp từ văn bản, trong khi các phép kiểm về lề dưới cần thêm thông tin từ tệp nguồn.")
P_CH6 = ("Khóa luận đã xây dựng được một bộ phép kiểm định dạng tự động cho các điều khoản có thể kiểm chứng từ tệp PDF "
         "và chỉ ra rõ các điều khoản còn phải nhờ giảng viên đánh giá thủ công.")

REF_TRAN2016 = "Tran, V. (2016). Chuyển đổi số trong giáo dục. Hà Nội, Việt Nam: Nxb Giáo dục."
REF_TRAN2019 = "Tran, V., Nguyen, T., & Le, H. (2019). Chiến lược đánh giá trực tuyến. Tạp chí Khoa học Giáo dục, 5(2), 10-20."
REF_DEPT = "Department of Finance and Administration. (2006). Delivering Australian Government services: Managing multiple channels. Canberra, Australia: Author."
REF_DUDDLE = "Duddle, M. (2009). Intraprofessional relations in nursing: A case study (Unpublished doctoral thesis). University of Sydney, Australia."
REF_RICHARDS = "Richards, K. C. (1997). Views on globalization. In H. L. Vivaldi (Ed.), Australia in a global world (pp. 29-43). Sydney, Australia: Century."
REF_SCHEININ = "Scheinin, P. (2009). Using student assessment to improve teaching and educational policy. In M. O'Keefe, E. Webb, & K. Hoad (Eds.), Proceedings of the Assessment Conference (pp. 12-14). Melbourne, Australia: ACER."
REF_SIMON = "Simon, J., Smith, K., & West, T. (2009). Price incentives and consumer payment behaviour. Retrieved March 21, 2011, from the Reserve Bank of Australia website: http://www.rba.gov.au/RDP2009-04.html"
REF_SMITH = "Smith, R. (2010). Rethinking teacher education: Teacher education in the knowledge age. Sydney, Australia: AACLM Press."
REF_ZHANG = "Zhang, L., & Hanks, P. (2018). Cosmopolitanism and cultural openness. Journal of Cross-Cultural Studies, 12(3), 45-60."

BASE_CONTENT = [
    ("chapter", "CHƯƠNG 1. MỞ ĐẦU"),
    ("h", "1.1 Lý do chọn đề tài"),
    ("p", P_INTRO),
    ("h3", "1.1.1 Bối cảnh chung"),
    ("p", P_PDF),
    ("h3", "1.1.2 Bối cảnh tại Khoa CNTT"),
    ("p", P_API),
    ("h", "1.2 Cơ sở pháp lý"),
    ("p", P_LEGAL),
    ("h", "1.3 Bảng và hình minh họa"),
    ("p", P_TAB_MENTION),
    ("caption", "Bảng 1.1 Bảng dữ liệu mẫu (Nguồn: tác giả)"),
    ("table", [["Nhóm điều khoản", "Số điều khoản"], ["Định dạng", "4"], ["Trích dẫn", "3"]]),
    ("p", P_TAB_MENTION2),
    ("caption", "Bảng 1.2 Bảng kết quả mẫu (Nguồn: tác giả)"),
    ("table", [["Tệp mẫu", "Kết quả"], ["Tệp chuẩn", "Đạt"], ["Tệp gieo lỗi", "Không đạt"]]),
    ("p", P_FIG_MENTION),
    ("figure", "SƠ ĐỒ"),
    ("caption", "Hình 1.1 Sơ đồ kiến trúc hệ thống mẫu (Smith, 2010)"),
    ("p", P_FIG_MENTION2),
    ("figure", "LUỒNG"),
    ("caption", "Hình 1.2 Luồng xử lý một lần kiểm tra (Nguồn: tác giả)"),
    ("h", "1.4 Công thức"),
    ("p", P_EQ),
    ("equation", "y = a x + b", "(1.1)"),
    ("pagebreak",),
    ("chapter", "CHƯƠNG 2. TỔNG QUAN"),
    ("h", "2.1 Công cụ hiện có"),
    ("p", P_CH2),
    ("h", "2.2 So sánh các cách tiếp cận"),
    ("p", P_CH2B),
    ("chapter", "CHƯƠNG 3. CƠ SỞ LÝ THUYẾT"),
    ("p", P_CH3),
    ("chapter", "CHƯƠNG 4. PHƯƠNG PHÁP NGHIÊN CỨU"),
    ("p", P_CH4),
    ("chapter", "CHƯƠNG 5. KẾT QUẢ VÀ BÀN LUẬN"),
    ("p", P_CH5),
    ("chapter", "CHƯƠNG 6. KẾT LUẬN"),
    ("p", P_CH6),
    ("pagebreak",),
    ("reftitle", "DANH MỤC TÀI LIỆU THAM KHẢO"),
    ("refsub", "Văn bản quy phạm pháp luật"),
    ("ref", "Luật Doanh nghiệp (Luật số 68/2014/QH13) ngày 26/12/2014."),
    ("ref", "Nghị định số 23/2015/NĐ-CP của Chính phủ ngày 16/02/2015 về cấp bản sao từ sổ gốc."),
    ("refsub", "Tiếng Việt"),
    ("ref", REF_TRAN2016),
    ("ref", REF_TRAN2019),
    ("refsub", "Tiếng nước ngoài"),
    ("ref", REF_DEPT),
    ("ref", REF_DUDDLE),
    ("ref", REF_RICHARDS),
    ("ref", REF_SCHEININ),
    ("ref", REF_SIMON),
    ("ref", REF_SMITH),
    ("ref", REF_ZHANG),
]

BASE_LAYOUT = {"left": 3.5, "right": 2.0, "top": 3.5, "bottom": 3.0, "pagenum": "top", "body_font": "TNR",
               "arial_first_para": False}


# ---------------------------------------------------------------------------
# Page builder
# ---------------------------------------------------------------------------
def _roman(n):
    out = ""
    for v, r in [(10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]:
        while n >= v:
            out += r
            n -= v
    return out


class Doc:
    def __init__(self, path, layout):
        self.c = canvas.Canvas(str(path), pagesize=layout.get("pagesize", A4), invariant=1)   # deterministic: no embedded timestamp/random ID (round 26, task 4)
        self.W, self.H = layout.get("pagesize", A4)
        self.L = layout
        self.leading = layout.get("leading", LEADING)
        self.ml, self.mr = layout["left"] * cm, layout["right"] * cm
        self.mt, self.mb = layout["top"] * cm, layout["bottom"] * cm
        self.tw = self.W - self.ml - self.mr
        self.page_no = 0
        self.roman = True
        self._new_page(first=True)

    def _page_number(self):
        label = _roman(self.page_no) if self.roman else str(self.page_no)
        self.c.setFont("TNR", BODY_SIZE)
        if self.L["pagenum"] == "top":
            self.c.drawCentredString(self.W / 2, self.H - 1.8 * cm, label)
        elif self.L["pagenum"] == "bottom":
            self.c.drawCentredString(self.W / 2, 1.5 * cm, label)

    def _new_page(self, first=False):
        if not first:
            self.c.showPage()
        self.page_no += 1
        self._page_number()
        self.y = self.H - self.mt - BODY_SIZE  # baseline of the first line

    def start_content(self):
        self.roman = False
        self.page_no = 0
        self._new_page()

    def _need(self, h):
        if self.y - h < self.mb:
            self._new_page()

    def _wrap(self, text, font, size, width):
        words, lines, cur = text.split(), [], []
        for w in words:
            trial = " ".join(cur + [w])
            if cur and stringWidth(trial, font, size) > width:
                lines.append(cur)
                cur = [w]
            else:
                cur.append(w)
        if cur:
            lines.append(cur)
        return lines

    def paragraph(self, text, font=None, indent_first=True):
        indent_first = indent_first and self.L.get("indent", True)
        font = font or self.L["body_font"]
        lines_first = self._wrap(text, font, BODY_SIZE, self.tw - (TAB if indent_first else 0))
        # re-split: the first line is narrower (first-line indent), the following lines are full width
        first = lines_first[0]
        rest_text = " ".join(" ".join(l) for l in lines_first[1:])
        lines = [first] + (self._wrap(rest_text, font, BODY_SIZE, self.tw) if rest_text else [])
        for i, words in enumerate(lines):
            self._need(self.leading)
            x0 = self.ml + (TAB if (i == 0 and indent_first) else 0)
            width = self.tw - (TAB if (i == 0 and indent_first) else 0)
            last = i == len(lines) - 1
            self._draw_justified(words, x0, width, font, justify=not last)
            self.y -= self.leading

    def _draw_justified(self, words, x0, width, font, justify):
        self.c.setFont(font, BODY_SIZE)
        if not justify or len(words) == 1:
            self.c.drawString(x0, self.y, " ".join(words))
            return
        # Draw a REAL SPACE CHARACTER after each word (Word always emits a space glyph):
        # the first version drew single words with no space -> PyMuPDF glued words together
        # when the gap was narrow ("số68/2014/QH13", "Nghịđịnh") -- a fixture bug, not a
        # bug in the check.
        wsum = sum(stringWidth(w, font, BODY_SIZE) for w in words)
        gap = (width - wsum) / (len(words) - 1)
        x = x0
        for k, w in enumerate(words):
            self.c.drawString(x, self.y, w if k == len(words) - 1 else w + " ")
            x += stringWidth(w, font, BODY_SIZE) + gap

    def heading(self, text, size, center=False):
        self._need(self.leading * 2)
        if self.y < self.H - self.mt - BODY_SIZE - 1:
            self.y -= 6  # no extra gap at the top of a page (it would skew the measured top margin)
        self.c.setFont("TNR-B", size)
        if center:
            self.c.drawCentredString(self.W / 2, self.y, text)
        else:
            self.c.drawString(self.ml, self.y, text)
        self.y -= self.leading + 4

    def caption(self, text):
        self._need(self.leading)
        self.c.setFont("TNR-B", BODY_SIZE)
        self.c.drawCentredString(self.W / 2, self.y, text)
        self.y -= self.leading

    def line(self, text):
        self._need(self.leading)
        self.c.setFont("TNR", BODY_SIZE)
        self.c.drawString(self.ml, self.y, text)
        self.y -= self.leading

    def table(self, rows):
        rh, cw = 0.9 * cm, self.tw / len(rows[0])
        self._need(rh * len(rows) + 6)
        top = self.y + BODY_SIZE
        for r, row in enumerate(rows):
            for k, cell in enumerate(row):
                x, yt = self.ml + k * cw, top - r * rh
                self.c.rect(x, yt - rh, cw, rh)
                self.c.setFont("TNR", 12)
                self.c.drawString(x + 4, yt - rh + 8, cell)
        self.y = top - len(rows) * rh - self.leading

    def figure(self, label):
        h = 4 * cm
        self._need(h + self.leading)
        top = self.y + BODY_SIZE
        self.c.rect(self.ml + 3 * cm, top - h, self.tw - 6 * cm, h)
        self.c.rect(self.ml + 4 * cm, top - h + 1 * cm, 3 * cm, 2 * cm)
        self.c.setFont("Arial", 10)
        self.c.drawCentredString(self.W / 2, top - h / 2, label)
        self.y = top - h - self.leading

    def equation(self, text, number):
        self._need(self.leading)
        self.c.setFont("TNR", BODY_SIZE)
        self.c.drawCentredString(self.W / 2, self.y, text)
        self.c.drawRightString(self.W - self.mr, self.y, number)
        self.y -= self.leading

    def ref(self, text):
        # hanging indent: the first line is flush left, the following lines are indented 1 tab
        lines = self._wrap(text, "TNR", BODY_SIZE, self.tw)
        first = lines[0]
        rest = self._wrap(" ".join(" ".join(l) for l in lines[1:]), "TNR", BODY_SIZE, self.tw - TAB) if len(lines) > 1 else []
        for i, words in enumerate([first] + rest):
            self._need(self.leading)
            self.c.setFont("TNR", BODY_SIZE)
            self.c.drawString(self.ml + (0 if i == 0 else TAB), self.y, " ".join(words))
            self.y -= self.leading

    def cover(self, lines):
        """Cover/sub-cover page: centered lines with fixed spacing (Template 1E/2E). Then a new page."""
        y = self.H - 3 * cm
        for text, size, bold in lines:
            self.c.setFont("TNR-B" if bold else "TNR", size)
            self.c.drawCentredString(self.W / 2, y, text)
            y -= size * 2.4
        self._new_page()

    def quote(self, text, indent_cm):
        """A long block quote: italic, indented `indent_cm` from the left margin, left-aligned."""
        x0 = self.ml + indent_cm * cm
        for words in self._wrap(text, "TNR-I", BODY_SIZE, self.tw - indent_cm * cm):
            self._need(self.leading)
            self.c.setFont("TNR-I", BODY_SIZE)
            self.c.drawString(x0, self.y, " ".join(words))
            self.y -= self.leading

    def rotated_page(self, lines, direction):
        """A portrait page with content ROTATED 90 degrees: 'up' = text runs bottom to top (letter tops face the page's LEFT,
        the table head at the left margin), 'down' = text runs top to bottom (the table head at the right margin)."""
        self.c.showPage()
        self.page_no += 1
        self.c.saveState()
        if direction == "up":
            self.c.translate(4 * cm, 3 * cm)
            self.c.rotate(90)
        else:
            self.c.translate(self.W - 4 * cm, self.H - 3 * cm)
            self.c.rotate(-90)
        self.c.setFont("TNR", BODY_SIZE)
        for i, text in enumerate(lines):
            self.c.drawString(0, -i * 20, text)
        self.c.restoreState()

    def landscape_page(self, lines):
        self.c.showPage()
        self.page_no += 1
        self.c.setPageSize((A4[1], A4[0]))
        self.c.setFont("TNR", BODY_SIZE)
        for i, text in enumerate(lines):
            self.c.drawString(3.5 * cm, A4[0] - 3.5 * cm - i * 20, text)

    def save(self):
        self.c.save()


def render(path, front, content, layout):
    d = Doc(path, layout)
    for kind, *data in front:
        if kind == "title":
            d.heading(data[0], 16, center=True)
        elif kind == "line":
            d.line(data[0])
        elif kind == "cover":
            d.cover(data[0])
        elif kind == "pagebreak":
            d._new_page()
    d.start_content()
    first_para = True
    for kind, *data in content:
        if kind == "chapter":
            d.heading(data[0], 16, center=True)
        elif kind == "h":
            d.heading(data[0], 14)
        elif kind == "h3":
            d.heading(data[0], 14)
        elif kind == "p":
            font = "Arial" if (layout["arial_first_para"] and first_para) else None
            d.paragraph(data[0], font=font)
            first_para = False
        elif kind == "caption":
            d.caption(data[0])
        elif kind == "table":
            d.table(data[0])
        elif kind == "figure":
            d.figure(data[0])
        elif kind == "pagebreak":
            d._new_page()
        elif kind == "reftitle":
            d.heading(data[0], 16, center=True)
        elif kind == "refsub":
            d.heading(data[0], 14)
        elif kind == "ref":
            d.ref(data[0])
        elif kind == "equation":
            d.equation(data[0], data[1])
        elif kind == "refgap":
            d.y -= LEADING / 2
        elif kind == "quote":
            d.quote(data[0], data[1])
        elif kind == "rotated":
            d.rotated_page(data[0], data[1])
        elif kind == "landscape":
            d.landscape_page(data[0])
    d.save()


# ---------------------------------------------------------------------------
# Variants: EACH variant = base + EXACTLY 1 error. expected = the findings that MUST change
# status relative to base (every other finding MUST stay the same).
# ---------------------------------------------------------------------------
def _replace(content, old, new):
    return [(k, *( [new] if (d and d[0] == old) else d)) for k, *d in content]


def _drop(content, predicate):
    return [(k, *d) for k, *d in content if not predicate(k, d)]


def _front_without(front, title):
    """Removes 1 front-matter section: the heading + the following "line" rows up to the next heading."""
    out, skipping = [], False
    for kind, *d in front:
        if kind == "title":
            skipping = d[0] == title
        if not skipping:
            out.append((kind, *d))
    return out


def _sub(content, old, new):
    """Replaces the substring `old` -> `new` in every string datum of every block."""
    out = []
    for kind, *d in content:
        out.append((kind, *[(x.replace(old, new) if isinstance(x, str) else x) for x in d]))
    return out


P_GPU = ("Các mô hình chạy trên Graphics Processing Unit (GPU) để tăng tốc; GPU cũng được dùng khi kiểm tra hàng loạt "
         "tệp, và mỗi GPU xử lý một lô riêng.")
P_LSTM = "Một số nghiên cứu dùng Long Short-Term Memory (LSTM) để phân loại đoạn văn."
P_FILL = "Nội dung bổ sung dùng để kéo dài phần thân bài cho bài kiểm tra số trang tối thiểu của quy định."


def _insert_after(content, anchor_text, new_items):
    out = []
    for item in content:
        out.append(item)
        if len(item) > 1 and item[1] == anchor_text:
            out.extend(new_items)
    return out


def _abbr_lines(front, add=None, swap=None):
    """Edits the LIST OF ABBREVIATIONS section: adds the `add` row (kind,line) or swaps the 2 `swap` rows."""
    out = list(front)
    idx = next(i for i, (k, *d) in enumerate(out) if k == "title" and "VIẾT TẮT" in d[0])
    end = len(out)
    body = out[idx + 1:end]
    if add:
        body.append(add)
        body.sort(key=lambda it: it[1].split()[0].casefold())
    if swap:
        i, j = [next(n for n, it in enumerate(body) if it[1].split()[0] == t) for t in swap]
        body[i], body[j] = body[j], body[i]
    return out[:idx + 1] + body


def variants():
    V = {}
    V["font_arial_paragraph"] = dict(
        layout={**BASE_LAYOUT, "arial_first_para": True},
        expect={"FMT-FONT-01": "không đạt"},
        fault="Đoạn thân bài đầu tiên đặt phông Arial 13 thay vì Times New Roman.")
    V["margin_left_2_5cm"] = dict(
        layout={**BASE_LAYOUT, "left": 2.5},
        expect={"FMT-MARGIN-01": "không đạt"},
        fault="Lề trái 2.5cm thay vì 3.5cm (văn bản lấn vào lề).")
    V["pagenum_bottom"] = dict(
        layout={**BASE_LAYOUT, "pagenum": "bottom"},
        expect={"FMT-PAGENUM-01": "không đạt"},
        fault="Số trang đặt ở giữa, PHÍA DƯỚI thay vì phía trên.")
    no_cite = BASE_CONTENT
    for old, new in [
        (P_INTRO, P_INTRO.replace("Tran (2016) cho thấy", "Nhiều nghiên cứu cho thấy")
                         .replace("Zhang và Hanks (2018) cũng", "Một số tác giả cũng")),
        (P_PDF, P_PDF.replace("Tran và cộng sự (2019) nhấn mạnh", "Các nghiên cứu trước nhấn mạnh")
                     .replace(" (Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)", "")),
        (P_LEGAL, P_LEGAL.replace("Luật số 68/2014/QH13 và Nghị định số 23/2015/NĐ-CP", "các quy định hiện hành")),
        ("Hình 1.1 Sơ đồ kiến trúc hệ thống mẫu (Smith, 2010)", "Hình 1.1 Sơ đồ kiến trúc hệ thống mẫu"),
        (P_CH2B, P_CH2B.replace(" Hai công trình gần đây (Department of Finance and Administration, 2006; Scheinin, 2009) cũng nhận định tương tự.", "")),
    ]:
        no_cite = _replace(no_cite, old, new)
    V["no_intext_citations"] = dict(
        content=no_cite, severity={"CITE-DUTY-01/presence": "nặng", "CITE-DUTY-01/xref": "nặng"},
        expect={"CITE-DUTY-01/presence": "không đạt", "CITE-DUTY-01/xref": "không đạt",
                # knock-on: the Hình 1.1 caption loses the "(Smith, 2010)" citation, so it no longer names a source
                "TABFIG-CITATION-01": "không kiểm được",
                # knock-on: with no citations left, the 3 rules on HOW citations are written have no target (not applicable)
                "CITE-AUTHOR-COUNT-01": "không áp dụng", "CITE-INTEXT-FORMAT-01": "không áp dụng"},
        fault="Xóa mọi trích dẫn trong thân bài (kể cả trong caption), giữ nguyên Danh mục tham khảo.")
    V["uncited_reference"] = dict(
        content=BASE_CONTENT[:-1] + [("ref", "Wang, Q. (2021). Automated formatting checks for theses. Beijing, China: Science Press.")] + BASE_CONTENT[-1:],
        expect={"CITE-DUTY-01/xref": "không đạt"},
        fault="Thêm 1 mục vào Danh mục tham khảo nhưng không trích ở đâu trong bài.")
    V["ieee_reference"] = dict(
        content=_replace(BASE_CONTENT, REF_SMITH,
                         'Smith, R. (2010) "Rethinking teacher education: Teacher education in the knowledge age," AACLM Press, Sydney, Australia. [Online].'),
        # knock-on: an IEEE-shaped entry ("(Năm)" with no following period, the title in quotes, [Online]) also lacks the book type's "Nơi xuất bản: Nhà xuất bản"
        expect={"REFLIST-APA-STYLE-01": "không đạt", "REFLIST-FORMAT-BOOK-01": "không đạt"},
        fault="1 mục trong Danh mục viết theo khuôn IEEE thay vì APA (vẫn cùng tác giả/năm nên vẫn đối chiếu được).")
    V["single_subsection"] = dict(
        # only removes heading 2.2 (paragraph P_CH2B stays, now under 2.1) -- P_CH2B carries 2 citations needed for xref
        content=_drop(BASE_CONTENT, lambda k, d: k == "h" and d[0] == "2.2 So sánh các cách tiếp cận"),
        expect={"SUBSEC-MINCOUNT-01": "không đạt"},
        fault="Chương 2 chỉ còn đúng 1 tiểu mục 2.1 (xóa 2.2).")
    V["no_abbreviation_list"] = dict(
        front=_front_without(BASE_FRONT, "DANH MỤC CÁC CHỮ VIẾT TẮT"),
        expect={"ABBR-LIST-01": "không đạt", "ABBR-XREF-01/missing": "không áp dụng",
                "ABBR-XREF-01/unused": "không áp dụng", "ABBR-SORT-01": "không áp dụng"},
        fault="Xóa mục Danh mục chữ viết tắt (bài có 5 chữ viết tắt được định nghĩa). Kéo theo: đối chiếu và thứ tự "
              "không còn danh mục để kiểm.")
    V["abbr_used_before_definition"] = dict(
        content=_replace(BASE_CONTENT, P_INTRO,
                         P_INTRO.replace("hiện chủ yếu được thực hiện thủ công bởi giảng viên hướng dẫn.",
                                         "hiện chủ yếu được thực hiện thủ công trên tệp PDF bởi giảng viên hướng dẫn.")),
        expect={"ABBR-FIRSTDEF-01": "không đạt"},
        fault="Dùng 'PDF' ở đoạn đầu, trước câu định nghĩa 'Portable Document Format (PDF)'.")
    V["figure_not_mentioned"] = dict(
        content=_replace(BASE_CONTENT, P_FIG_MENTION,
                         "Kiến trúc tổng thể của hệ thống được trình bày dưới đây; tiêu đề hình được đặt phía dưới "
                         "hình, và nguồn của hình được ghi ngay trong tiêu đề theo đúng hướng dẫn trích dẫn."),
        expect={"TABFIG-MENTION-01": "không đạt"},
        fault="Xóa số hiệu 'Hình 1.1' khỏi câu văn nhắc tới hình (hình chỉ còn caption).")

    # ---- batch 2 (14th feedback round): abbreviations module ----
    V["abbr_missing_from_list"] = dict(
        content=_insert_after(BASE_CONTENT, P_CH3, [("p", P_GPU)]),
        expect={"ABBR-XREF-01/missing": "không đạt"},
        fault="Bài định nghĩa và dùng 3 lần 'GPU' nhưng Danh mục chữ viết tắt không có GPU.")
    V["abbr_unused_in_list"] = dict(
        front=_abbr_lines(BASE_FRONT, add=("line", "GPU        Graphics Processing Unit")),
        expect={"ABBR-XREF-01/unused": "không đạt"},
        fault="Danh mục có mục GPU (đặt đúng thứ tự A-B-C) nhưng thân bài không dùng GPU.")
    V["abbr_list_unsorted"] = dict(
        front=_abbr_lines(BASE_FRONT, swap=("API", "CNTT")),
        expect={"ABBR-SORT-01": "không đạt"},
        fault="Danh mục viết tắt đặt CNTT trước API (sai thứ tự A, B, C).")
    V["abbr_rare_acronym"] = dict(
        content=_insert_after(BASE_CONTENT, P_CH3, [("p", P_LSTM)]),
        front=_abbr_lines(BASE_FRONT, add=("line", "LSTM      Long Short-Term Memory")),
        expect={"ABBR-USAGE-01": "không đạt"},
        fault="Định nghĩa 'LSTM' (có trong danh mục) nhưng chỉ dùng đúng 1 lần trong cả bài.")

    # ---- batch 2: required parts + 6 functional parts ----
    for key, title, cid, sub in [
        ("no_thanks", "LỜI CẢM ƠN", "STRUCT13-THANKS-01", None),
        ("no_declaration", "LỜI CAM ĐOAN", "STRUCT13-DECLARATION-01", None),
        ("no_abstract_vi", "TÓM TẮT", "STRUCT13-ABSTRACT-01", "vi"),
        ("no_abstract_en", "ABSTRACT", "STRUCT13-ABSTRACT-01", "en"),
        ("no_toc", "MỤC LỤC", "STRUCT13-TOC-01", None),
        ("no_figure_list", "DANH MỤC HÌNH VẼ", "STRUCT13-FIGLIST-01", None),
        ("no_table_list", "DANH MỤC BẢNG BIỂU", "STRUCT13-TABLIST-01", None),
    ]:
        V[key] = dict(front=_front_without(BASE_FRONT, title),
                      expect={cid + (f"/{sub}" if sub else ""): "không đạt"},
                      fault=f"Xóa mục '{title}' khỏi phần mở đầu.")
    V["no_reference_list"] = dict(
        content=BASE_CONTENT[:next(i for i, it in enumerate(BASE_CONTENT) if it[0] == "reftitle") - 1],
        expect={"STRUCT13-REFLIST-01": "không đạt", "CITE-DUTY-01/xref": "không áp dụng",
                "REFLIST-APA-STYLE-01": "không áp dụng", "STRUCT-CONTENT-PAGECOUNT-02": "không kiểm được",
                # knock-on: with no reference list, every check on the list HAS NO TARGET (not applicable; the missing list itself
                # is counted in STRUCT13-REFLIST-01); APPENDIX/PAGECOUNT can't determine where the content ends, so they stay "?"
                "APPENDIX-01": "không kiểm được", "REFLIST-LANG-01": "không áp dụng", "REFLIST-SORT-01": "không áp dụng",
                "REFLIST-STRUCTURE-01": "không áp dụng", "LEGALDOC-FORMAT-01": "không áp dụng",
                "CAP-REFLIST-PARSE": "không áp dụng", "CAP-REFLIST-TYPE": "không áp dụng",
                **{f"REFLIST-FORMAT-{t}-01": "không áp dụng" for t in ("BOOK", "JOURNAL", "CHAPTER", "CONFERENCE", "THESIS", "ORG", "INTERNET")}},
        fault="Xóa toàn bộ Danh mục tài liệu tham khảo. Kéo theo: không còn danh mục để đối chiếu/xét kiểu APA và "
              "không xác định được điểm kết thúc nội dung để đếm trang.")
    V["missing_conclusion_part"] = dict(
        content=_drop(BASE_CONTENT, lambda k, d: (k == "chapter" and d[0] == "CHƯƠNG 6. KẾT LUẬN") or (k == "p" and d[0] == P_CH6)),
        expect={"STRUCT-01": "không đạt"},
        fault="Xóa chương KẾT LUẬN (chỉ còn 5 trong 6 phần chức năng): không tiêu đề nào ở mọi cấp mang từ khóa kết luận, các chương còn lại đều đã có chủ.")
    V["missing_overview_part"] = dict(
        content=_drop(BASE_CONTENT, lambda k, d: (k == "chapter" and d[0] == "CHƯƠNG 2. TỔNG QUAN") or (k == "h" and d[0] in ("2.1 Công cụ hiện có", "2.2 So sánh các cách tiếp cận"))),
        expect={"STRUCT-01": "không đạt"},
        fault="Bỏ chương TỔNG QUAN và các mục con 2.1, 2.2 (giữ nguyên đoạn văn để không mất trích dẫn): không tiêu đề nào còn từ khóa tổng quan.")
    V["overview_only_as_subsection"] = dict(
        content=_replace(_drop(BASE_CONTENT, lambda k, d: (k == "chapter" and d[0] == "CHƯƠNG 2. TỔNG QUAN")),
                         "2.1 Công cụ hiện có", "2.1 Các công trình liên quan"),
        expect={"STRUCT-01": "không kiểm được"},
        fault="Bỏ tiêu đề chương TỔNG QUAN nhưng mục con 2.1 đổi thành 'Các công trình liên quan' (bằng chứng yếu ở mục con) — không đủ để báo vắng, cũng không đủ để đạt.")

    # ---- batch 2: figure/table/equation numbering ----
    V["figure_number_skips"] = dict(
        content=_sub(BASE_CONTENT, "Hình 1.2", "Hình 1.3"),
        expect={"TABFIG-NUMBERING-01/figure": "không đạt"},
        fault="Hình thứ hai mang số 1.3 (nhảy số, không có 1.2); câu nhắc tới hình cũng đổi theo.")
    V["figure_duplicate_number"] = dict(
        content=_sub(BASE_CONTENT, "Hình 1.2", "Hình 1.1"),
        expect={"TABFIG-NUMBERING-01/figure": "không đạt"},
        fault="Hai hình cùng mang số 1.1 (trùng số).")
    V["figure_without_chapter_number"] = dict(
        content=_sub(_sub(BASE_CONTENT, "Hình 1.1", "Hình 1"), "Hình 1.2", "Hình 2"),
        expect={"TABFIG-NUMBERING-01/figure": "không đạt"},
        fault="Hình đánh số đơn (Hình 1, Hình 2) không gắn số chương.")
    V["table_number_skips"] = dict(
        content=_sub(BASE_CONTENT, "Bảng 1.2", "Bảng 1.3"),
        expect={"TABFIG-NUMBERING-01/table": "không đạt"},
        fault="Bảng thứ hai mang số 1.3 (nhảy số).")
    V["equation_number_skips"] = dict(
        content=_sub(BASE_CONTENT, "(1.1)", "(1.2)"),
        expect={"TABFIG-NUMBERING-01/equation": "không đạt"},
        fault="Phương trình duy nhất mang số (1.2) thay vì (1.1).")

    # ---- batch 2: caption position ----
    def _swap_caption_table(content, cap):
        out = list(content)
        i = next(n for n, it in enumerate(out) if it[0] == "caption" and it[1] == cap)
        out[i], out[i + 1] = out[i + 1], out[i]
        return out
    V["table_caption_below"] = dict(
        content=_swap_caption_table(BASE_CONTENT, "Bảng 1.1 Bảng dữ liệu mẫu (Nguồn: tác giả)"),
        expect={"TABFIG-CAPTION-POS-01": "không đạt"},
        fault="Đầu đề Bảng 1.1 đặt DƯỚI bảng (quy định: phía trên).")
    V["figure_caption_above"] = dict(
        content=_swap_figure_caption(),
        expect={"TABFIG-CAPTION-POS-01": "không đạt"},
        fault="Đầu đề Hình 1.1 đặt TRÊN hình (quy định: phía dưới).")

    # ---- batch 3 (15th feedback round): typography ----
    V["line_spacing_single"] = dict(
        layout={**BASE_LAYOUT, "leading": SINGLE_LEADING},
        expect={"FMT-LINESPACING-01": "không đạt"},
        fault="Dãn dòng đơn (14.95pt) thay vì 1.5 dòng (22.42pt).")
    V["no_first_line_indent"] = dict(
        layout={**BASE_LAYOUT, "indent": False},
        expect={"FMT-INDENT-01": "không đạt"},
        fault="Đoạn văn không lùi dòng đầu (0pt thay vì 1 tab = 36pt).")

    # ---- batch 3: subheadings, table/figure sources, appendix ----
    V["subsection_too_deep"] = dict(
        content=_insert_after(BASE_CONTENT, P_API, [("h3", "1.1.2.1.1 Mức sâu thứ tư"), ("p", P_FILL),
                                                    ("h3", "1.1.2.1.2 Mức sâu thứ tư (tiếp)"), ("p", P_FILL)]),
        expect={"SUBSEC-DEPTH-01": "không đạt"},
        fault="Thêm 2 tiểu mục đánh số 5 phần (1.1.2.1.1, 1.1.2.1.2) — sâu 4 cấp dưới chương.")
    V["caption_external_source_uncited"] = dict(
        content=_replace(BASE_CONTENT, "Hình 1.2 Luồng xử lý một lần kiểm tra (Nguồn: tác giả)",
                         "Hình 1.2 Luồng xử lý một lần kiểm tra (Nguồn: Internet)"),
        expect={"TABFIG-CITATION-01": "không đạt"},
        fault="Caption Hình 1.2 ghi 'Nguồn: Internet' không kèm trích dẫn đầy đủ.")
    def _with_appendix(pages):
        fill = []
        for _ in range(pages):
            fill += [("pagebreak",), ("p", P_FILL)]
        return BASE_CONTENT + [("pagebreak",), ("reftitle", "PHỤ LỤC")] + [("p", P_FILL)] + fill
    V["appendix_thicker_than_main"] = dict(
        content=_with_appendix(0),  # the real page count is reset in all_variants() from the main page count
        expect={"APPENDIX-01": "không đạt"},
        fault="Phụ lục dày hơn phần chính (main + 2 trang).")

    # ---- lo 3: danh muc tai lieu tham khao ----
    def _move(content, ref, after_ref):
        out = [it for it in content if not (it[0] == "ref" and it[1] == ref)]
        i = next(n for n, it in enumerate(out) if it[0] == "ref" and it[1] == after_ref)
        return out[:i + 1] + [("ref", ref)] + out[i + 1:]
    V["reflist_languages_interleaved"] = dict(
        content=_move(BASE_CONTENT, REF_TRAN2019, REF_RICHARDS),
        expect={"REFLIST-LANG-01": "không đạt"},
        fault="Một mục tiếng Việt (Tran 2019) bị đặt xen giữa khối tiếng nước ngoài.")
    def _swap_refs(content, a, b):
        out = list(content)
        i = next(n for n, it in enumerate(out) if it[0] == "ref" and it[1] == a)
        j = next(n for n, it in enumerate(out) if it[0] == "ref" and it[1] == b)
        out[i], out[j] = out[j], out[i]
        return out
    V["reflist_not_alphabetical"] = dict(
        content=_swap_refs(BASE_CONTENT, REF_SIMON, REF_SMITH),
        expect={"REFLIST-SORT-01": "không đạt"},
        fault="Smith đứng trước Simon (sai thứ tự ABC theo họ tác giả).")
    for key, ref, new, cid, what in [
        ("ref_book_missing_place", REF_SMITH, REF_SMITH.replace("Sydney, Australia: ", ""), "REFLIST-FORMAT-BOOK-01", "sách thiếu nơi xuất bản"),
        ("ref_journal_missing_pages", REF_ZHANG, REF_ZHANG.replace(", 45-60.", "."), "REFLIST-FORMAT-JOURNAL-01", "bài báo thiếu số trang"),
        ("ref_chapter_missing_pages", REF_RICHARDS, REF_RICHARDS.replace(" (pp. 29-43)", ""), "REFLIST-FORMAT-CHAPTER-01", "chương sách thiếu (pp. trang)"),
        ("ref_conference_missing_publisher", REF_SCHEININ, REF_SCHEININ.replace(" Melbourne, Australia: ACER.", ""), "REFLIST-FORMAT-CONFERENCE-01", "kỷ yếu thiếu nơi/nhà xuất bản"),
        ("ref_thesis_missing_institution", REF_DUDDLE, REF_DUDDLE.replace("University of Sydney, Australia.", "Australia."), "REFLIST-FORMAT-THESIS-01", "luận văn thiếu cơ sở đào tạo"),
        ("ref_org_missing_publisher", REF_DEPT, REF_DEPT.replace(" Canberra, Australia: Author.", ""), "REFLIST-FORMAT-ORG-01", "tài liệu tổ chức thiếu nơi/nhà xuất bản"),
        ("ref_internet_missing_access_date", REF_SIMON, REF_SIMON.replace("Retrieved March 21, 2011, from the Reserve Bank of Australia website: ", ""), "REFLIST-FORMAT-INTERNET-01", "tài liệu internet thiếu thời gian truy cập"),
    ]:
        V[key] = dict(content=_replace(BASE_CONTENT, ref, new), expect={cid: "không đạt"}, fault=f"Mục {what}.")

    # ---- batch 4 (16th feedback round): cover, paper size, citations, legal documents, not applicable, dependencies ----
    no_faculty = [l for l in COVER_LINES if not l[0].startswith("FACULTY")]
    V["cover_missing_faculty_line"] = dict(
        front=[("cover", no_faculty)] + BASE_FRONT[1:],
        expect={"STRUCT13-COVER-01": "không đạt"}, severity={"STRUCT13-COVER-01": "bắt buộc"},
        fault="Bìa chính thiếu dòng 'FACULTY OF …'.")
    def _abstract_pages(title, lines_after):
        i = next(n for n, it in enumerate(BASE_FRONT) if it[0] == "title" and it[1] == title)
        return BASE_FRONT[:i + 2] + lines_after + BASE_FRONT[i + 2:]
    _fill = ("line", "Nội dung tóm tắt kéo dài thêm để chiếm nhiều trang của phần mở đầu.")
    V["abstract_vi_3_pages"] = dict(
        front=_abstract_pages("TÓM TẮT", [("pagebreak",), _fill, ("pagebreak",), _fill]),
        expect={"STRUCT13-ABSTRACT-01/length-vi": "không đạt"},
        fault="Mục Tóm tắt (tiếng Việt) chiếm 3 trang liên tiếp thay vì 1-2.")
    V["abstract_en_2_pages"] = dict(
        front=_abstract_pages("ABSTRACT", [("pagebreak",), _fill]),
        expect={},
        fault="(đối chứng dương) Abstract chiếm đúng 2 trang — vẫn đạt, không finding nào đổi.")
    V["cover_labor_spelling"] = dict(
        front=[("cover", [(t.replace("LABOUR", "LABOR"), z, b) for t, z, b in COVER_LINES])] + BASE_FRONT[1:],
        expect={"STRUCT13-COVER-01": "không đạt"}, severity={"STRUCT13-COVER-01": "khuyến nghị / lệch nhẹ"},
        fault="Bìa chính ghi 'LABOR' thay vì 'LABOUR' (lệch chính tả so với dòng cố định của Mẫu 1E) — vẫn ✗ nhưng mức LỆCH NHẸ.")
    V["subcover_missing_advisor"] = dict(
        front=BASE_FRONT[:1] + [("cover", [l for l in SUBCOVER_LINES if l[0] not in ("Advised by", "Dr. Tran Van B")])] + BASE_FRONT[2:],
        expect={"STRUCT13-SUBCOVER-01": "không đạt"},
        fault="Bìa phụ thiếu dòng 'Advised by' và tên người hướng dẫn.")
    V["subcover_absent"] = dict(
        front=BASE_FRONT[:1] + BASE_FRONT[2:],
        expect={"STRUCT13-SUBCOVER-01": "không đạt"},
        fault="Không có trang bìa phụ (sau bìa chính là Lời cảm ơn).")
    V["page_size_short_a4"] = dict(
        layout={**BASE_LAYOUT, "pagesize": (595.28, 792.0)},
        expect={"FMT-PAGESIZE-01": "không đạt"},
        fault="Khổ giấy 210×279mm (cao 792pt kiểu Letter) thay vì A4 297mm.")
    _tail = BASE_CONTENT
    V["landscape_page_without_table"] = dict(
        content=_tail + [("landscape", ["PHỤ LỤC A", "Trang này nằm ngang nhưng chỉ có văn bản, không có bảng hay hình nào."])],
        expect={"FMT-PAGESIZE-01": "không đạt"},
        fault="Một trang A4 nằm ngang chỉ chứa văn bản (không bảng/hình).")
    V["landscape_page_with_table"] = dict(
        content=_tail + [("landscape", ["PHỤ LỤC A", "Bảng A.1 Bảng kết quả chi tiết trình bày theo chiều ngang khổ giấy"])],
        expect={"FMT-TABLE-ORIENT-01": "không kiểm được"},
        fault="Trang A4 nằm ngang chứa bảng — PDF không cho biết chiều in, không xác định được đầu bảng.")
    _rot = ["Bảng A.1 Kết quả chi tiết trình bày theo chiều ngang", "Cột 1        Cột 2        Cột 3        Cột 4"]
    V["table_rotated_head_left"] = dict(
        content=_tail + [("rotated", _rot, "up")],
        expect={"FMT-TABLE-ORIENT-01": "đạt"},
        fault="(đối chứng dương) Trang bảng xoay ngang, đầu bảng ở lề TRÁI.")
    V["table_rotated_head_right"] = dict(
        content=_tail + [("rotated", _rot, "down")],
        expect={"FMT-TABLE-ORIENT-01": "không đạt"},
        fault="Trang bảng xoay ngang nhưng đầu bảng ở lề PHẢI.")
    V["cite_three_authors_listed"] = dict(
        content=_sub(BASE_CONTENT, "Tran và cộng sự (2019)", "Tran, Nguyen và Le (2019)"),
        expect={"CITE-AUTHOR-COUNT-01": "không đạt"},
        fault="'Tran, Nguyen và Le (2019)' liệt kê 3 tác giả thay vì 'Tran và cộng sự (2019)'.")
    V["cite_group_unordered"] = dict(
        content=_sub(BASE_CONTENT, "(Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)",
                     "(Simon, Smith & West, 2009; Richards, 1997; Duddle, 2009)"),
        expect={"CITE-INTEXT-FORMAT-01": "không đạt"},
        fault="Nhóm trích dẫn trong ngoặc đơn không theo thứ tự năm xuất bản.")
    V["cite_group_comma_separated"] = dict(
        content=_sub(BASE_CONTENT, "(Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)",
                     "(Richards, 1997, Duddle, 2009; Simon, Smith & West, 2009)"),
        # 3F round 1 (owner decision 2026-11-24): the in-text matcher reads BOTH sources of "(A, 1997, B, 2009)", so A and B
        # count as cited and CITE-DUTY-01/xref passes. The wrong separator is a PRESENTATION error, reported on its own by
        # CITE-INTEXT-FORMAT-01 (still «không đạt»), not mixed into matching. Before 3F: the knock-on xref «không đạt»
        # (the form didn't match the APA citation pattern, so A/B were not counted as cited).
        expect={"CITE-INTEXT-FORMAT-01": "không đạt", "CITE-DUTY-01/xref": "đạt"},
        fault="Hai tài liệu trong cùng ngoặc đơn ngăn bằng dấu phẩy thay vì chấm phẩy.")
    Q_TEXT = ("Đây là một đoạn trích dẫn nguyên văn khá dài dùng để kiểm tra quy định về trích dẫn dài trong khóa luận, gồm nhiều "
              "câu liên tiếp mô tả cách công cụ đọc tệp định dạng tài liệu rồi so sánh từng thuộc tính của văn bản với quy định "
              "hiện hành, sau đó báo lại cho giảng viên những điểm chưa phù hợp kèm theo số liệu cụ thể của từng điều khoản.")
    def _with_quote(kind_item):
        out = []
        for it in BASE_CONTENT:
            out.append(it)
            if len(it) > 1 and it[1] == P_CH2B:
                out.extend(kind_item)
        return out
    V["longquote_inline"] = dict(
        content=_sub(BASE_CONTENT, P_CH2B, P_CH2B + " Tác giả khẳng định rằng “" + Q_TEXT + "” và kết luận đó được dùng làm cơ sở cho các chương sau."),
        expect={"CITE-LONGQUOTE-01": "không đạt"},
        fault="Trích dẫn nguyên văn 60+ từ nằm ngay trong đoạn văn, trong ngoặc kép.")
    V["longquote_block_correct"] = dict(
        content=_with_quote([("quote", Q_TEXT, 2.0)]),
        expect={"CITE-LONGQUOTE-01": "đạt"},
        fault="(đối chứng dương) Khối trích dài đúng quy cách: đoạn riêng, nghiêng, lùi 2cm, không ngoặc kép.")
    V["longquote_block_indent_1cm"] = dict(
        content=_with_quote([("quote", Q_TEXT, 1.0)]),
        expect={"CITE-LONGQUOTE-01": "không đạt"},
        fault="Khối trích dài tách đoạn, nghiêng nhưng chỉ lùi 1cm thay vì 2cm.")
    V["longquote_block_quoted"] = dict(
        content=_with_quote([("quote", "“" + Q_TEXT + "”", 2.0)]),
        expect={"CITE-LONGQUOTE-01": "không đạt"},
        fault="Khối trích dài đúng lùi 2cm, nghiêng nhưng còn dấu ngoặc kép ở đầu và cuối.")
    V["legal_section_heading_missing"] = dict(
        content=_drop(BASE_CONTENT, lambda k, d: k == "refsub" and d[0] == "Văn bản quy phạm pháp luật"),
        expect={"REFLIST-STRUCTURE-01": "không đạt"},
        fault="Bỏ tiêu đề mục 'Văn bản quy phạm pháp luật' (các văn bản vẫn còn trong danh mục).")
    V["legal_law_missing_date"] = dict(
        content=_replace(BASE_CONTENT, "Luật Doanh nghiệp (Luật số 68/2014/QH13) ngày 26/12/2014.",
                         "Luật Doanh nghiệp (Luật số 68/2014/QH13)."),
        expect={"LEGALDOC-FORMAT-01": "không đạt"},
        fault="Đạo luật thiếu ngày ban hành.")
    V["legal_decree_missing_issuer"] = dict(
        content=_replace(BASE_CONTENT, "Nghị định số 23/2015/NĐ-CP của Chính phủ ngày 16/02/2015 về cấp bản sao từ sổ gốc.",
                         "Nghị định số 23/2015/NĐ-CP ngày 16/02/2015 về cấp bản sao từ sổ gốc."),
        expect={"LEGALDOC-FORMAT-01": "không đạt"},
        fault="Văn bản dưới luật thiếu cơ quan ban hành ('của Chính phủ').")
    # ---- not applicable: nothing to check (NA differs from UNK) ----
    no_thesis = _drop(BASE_CONTENT, lambda k, d: k == "ref" and d[0] == REF_DUDDLE)
    V["no_thesis_source"] = dict(
        content=_sub(no_thesis, "(Richards, 1997; Duddle, 2009; Simon, Smith & West, 2009)", "(Richards, 1997; Simon, Smith & West, 2009)"),
        expect={"REFLIST-FORMAT-THESIS-01": "không áp dụng"},
        fault="(đối chứng NA) Danh mục không có luận văn nào — quy tắc định dạng luận văn không có đối tượng.")
    # ---- dependencies: the root is broken -> every dependent finding is 'not checkable because of <root>' ----
    unparsable = [it for it in BASE_CONTENT if not (it[0] in ("ref", "refsub"))]
    idx = next(i for i, it in enumerate(unparsable) if it[0] == "reftitle")
    unparsable = unparsable[:idx + 1] + [("line_ref", t) for t in (
        "Bigtable: A Distributed Storage System for Structured Data", "Principles of Distributed Database Systems",
        "Database System Concepts", "Distributed Database Systems")]
    V["reflist_unparsable"] = dict(
        content=[("ref", it[1]) if it[0] == "line_ref" else it for it in unparsable],
        expect={"CAP-REFLIST-PARSE": "không kiểm được", "CAP-REFLIST-TYPE": "không kiểm được",
                "REFLIST-APA-STYLE-01": "không đạt", "REFLIST-LANG-01": "không kiểm được", "REFLIST-SORT-01": "không kiểm được",
                "REFLIST-STRUCTURE-01": "không áp dụng", "LEGALDOC-FORMAT-01": "không áp dụng",
                **{f"REFLIST-FORMAT-{t}-01": "không kiểm được" for t in ("BOOK", "JOURNAL", "CHAPTER", "CONFERENCE", "THESIS", "ORG", "INTERNET")},
                "CITE-DUTY-01/xref": "không đạt"},
        fault="Danh mục chỉ còn 4 tên sách trần, không theo mẫu nào (như P2P): không tách được mục.")
    return V


def _swap_figure_caption():
    """Places the Hình 1.1 caption BEFORE the figure block (everything else unchanged)."""
    out = list(BASE_CONTENT)
    i = next(n for n, it in enumerate(out) if it[0] == "figure" and out[n + 1][1].startswith("Hình 1.1"))
    out[i], out[i + 1] = out[i + 1], out[i]
    # New page before the caption so the caption and the figure are on the SAME PAGE (otherwise the figure is pushed to the
    # next page and the measurement can't pair the two blocks -- the 15th feedback round's fixture hit exactly this)
    out.insert(i, ("pagebreak",))
    return out


def long_variants(n_base_pages):
    """Length variants (not considering 'nothing else reported' for the rest -- they share the base,
    only adding padding pages): pages_40 (enough) and pages_39 (1 page short)."""
    def padded(total):
        k = total - n_base_pages
        fill = []
        for _ in range(k):
            fill += [("pagebreak",), ("p", P_FILL)]
        idx = next(i for i, it in enumerate(BASE_CONTENT) if it[0] == "pagebreak" and BASE_CONTENT[i + 1][0] == "reftitle")
        return BASE_CONTENT[:idx] + fill + BASE_CONTENT[idx:]
    return {
        "pages_40": dict(content=padded(40), expect={"STRUCT-CONTENT-PAGECOUNT-02": "đạt"},
                         fault="Nội dung chính đúng 40 trang (đủ tối thiểu)."),
        "pages_39": dict(content=padded(39), expect={"STRUCT-CONTENT-PAGECOUNT-02": "không đạt"},
                         fault="Nội dung chính 39 trang (thiếu 1 trang so với tối thiểu 40)."),
    }


# ---------------------------------------------------------------------------
# A .docx with the same base content -- for a HUMAN to open in real Word and export to PDF.
# Only that PDF is used to calibrate typography (the pt values of "1.5 lines" and of
# "1 tab" as computed BY Word itself), and to rerun the 10 checks with the
# BASE_EXPECTED expectations on 1 PDF really exported from Word.
#   - Line spacing: line_spacing = 1.5 (Word's ONE_POINT_FIVE enum), NOT
#     a self-chosen pt value.
#   - First-line indent: a REAL TAB character at the start of the paragraph (Word decides
#     the width from the default tab stop), NOT first_line_indent = 1.27cm.
# ---------------------------------------------------------------------------
def render_docx(path, front, content):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    from PIL import Image, ImageDraw

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(13)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Times New Roman")
    st.paragraph_format.line_spacing = 1.5
    st.paragraph_format.space_after = Pt(0)

    def setup(section, fmt, start=None):
        section.page_width, section.page_height = Cm(21.0), Cm(29.7)
        section.top_margin, section.bottom_margin = Cm(3.5), Cm(3.0)
        section.left_margin, section.right_margin = Cm(3.5), Cm(2.0)
        pg = OxmlElement("w:pgNumType")
        pg.set(qn("w:fmt"), fmt)
        if start is not None:
            pg.set(qn("w:start"), str(start))
        section._sectPr.append(pg)

    def page_field(par):
        run = par.add_run()
        for tag, attr in (("w:fldChar", "begin"), ("w:instrText", None), ("w:fldChar", "end")):
            el = OxmlElement(tag)
            if attr:
                el.set(qn("w:fldCharType"), attr)
            else:
                el.set(qn("xml:space"), "preserve")
                el.text = "PAGE"
            run._r.append(el)

    def para(text, bold=False, size=13, align=None, first_tab=False, hanging=False):
        p = doc.add_paragraph()
        if align:
            p.alignment = align
        if hanging:
            p.paragraph_format.left_indent, p.paragraph_format.first_line_indent = Cm(1.27), Cm(-1.27)
        r = p.add_run(("\t" if first_tab else "") + text)
        r.bold, r.font.size = bold, Pt(size)
        return p

    setup(doc.sections[0], "lowerRoman", 1)
    hp = doc.sections[0].header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    page_field(hp)

    for kind, *d in front:
        if kind == "title":
            para(d[0], bold=True, size=16, align=WD_ALIGN_PARAGRAPH.CENTER)
        else:
            para(d[0])

    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    setup(sec, "decimal", 1)

    img_path = Path(path).with_suffix(".figure.png")
    im = Image.new("RGB", (900, 360), "white")
    dr = ImageDraw.Draw(im)
    dr.rectangle([4, 4, 895, 355], outline="black", width=4)
    dr.rectangle([150, 90, 420, 270], outline="black", width=4)
    im.save(img_path)

    J = WD_ALIGN_PARAGRAPH.JUSTIFY
    for kind, *d in content:
        if kind in ("chapter", "reftitle"):
            para(d[0], bold=True, size=16, align=WD_ALIGN_PARAGRAPH.CENTER)
        elif kind in ("h", "h3", "refsub"):
            para(d[0], bold=True, size=14)
        elif kind == "p":
            para(d[0], align=J, first_tab=True)
        elif kind == "caption":
            para(d[0], bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
        elif kind == "table":
            rows = d[0]
            t = doc.add_table(rows=len(rows), cols=len(rows[0]))
            t.style = "Table Grid"
            for i, row in enumerate(rows):
                for k, cell in enumerate(row):
                    t.rows[i].cells[k].text = cell
        elif kind == "figure":
            doc.add_paragraph().add_run().add_picture(str(img_path), width=Cm(10))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "equation":
            p = doc.add_paragraph()
            p.paragraph_format.tab_stops.add_tab_stop(Cm(8.25), 1)   # 1 = CENTER
            p.paragraph_format.tab_stops.add_tab_stop(Cm(15.5), 2)   # 2 = RIGHT
            p.add_run("	" + d[0] + "	" + d[1])
        elif kind == "pagebreak":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        elif kind == "ref":
            para(d[0], hanging=True)
    doc.save(str(path))
    img_path.unlink(missing_ok=True)  # the image is embedded in the docx, the temp file isn't needed
    return path


def base_content_pages():
    """The number of main-content pages of base, measured by the check ITSELF (checker/compliance_checks_v1)."""
    import fitz
    from checker.compliance_checks_v1 import content_page_count
    import tempfile
    tmp = Path(tempfile.mkdtemp()) / "_count.pdf"   # NEVER writes into eval/fixtures (round 25, task 5)
    render(tmp, BASE_FRONT, BASE_CONTENT, BASE_LAYOUT)
    d = fitz.open(str(tmp))
    n = content_page_count(d)
    from checker import compliance_checks_v1 as _cc
    _cc._CLASSIFY_CACHE.pop(id(d), None)
    d.close()
    tmp.unlink()
    return n


def all_variants():
    v = variants()
    n = base_content_pages()
    v.update(long_variants(n))
    # knock-on: with no Tóm tắt/Abstract section there's no length to check (not applicable)
    v["no_abstract_vi"]["expect"]["STRUCT13-ABSTRACT-01/length-vi"] = "không áp dụng"
    v["no_abstract_en"]["expect"]["STRUCT13-ABSTRACT-01/length-en"] = "không áp dụng"
    # an appendix longer than the main part: main + 2 pages (only counted after the "PHỤ LỤC" line)
    fill = []
    for _ in range(n + 2):
        fill += [("pagebreak",), ("p", P_FILL)]
    v["appendix_thicker_than_main"]["content"] = BASE_CONTENT + [("pagebreak",), ("reftitle", "PHỤ LỤC"), ("p", P_FILL)] + fill
    return v


def build_all(out_dir=None):
    """Builds base + variants. out_dir=None = OVERWRITES eval/fixtures/seeded (only when deliberately regenerating with
    `python eval/build_seeded_fixtures.py`). Tests MUST pass a temp folder: running tests must not touch git-tracked files in
    eval/fixtures (round 25, task 5)."""
    out = Path(out_dir) if out_dir else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    render(out / "base.pdf", BASE_FRONT, BASE_CONTENT, BASE_LAYOUT)
    for name, v in all_variants().items():
        render(out / f"{name}.pdf", v.get("front", BASE_FRONT), v.get("content", BASE_CONTENT),
               v.get("layout", BASE_LAYOUT))
    render_docx((OUT_DIR.parent if out == OUT_DIR else out) / "golden_thesis_2026-09-24.docx", [it for it in BASE_FRONT if it[0] != "cover"], BASE_CONTENT)
    return out


if __name__ == "__main__":
    print("Wrote", build_all())
