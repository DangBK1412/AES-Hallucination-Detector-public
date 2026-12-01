# -*- coding: utf-8 -*-
"""
SELF-AUTHORED rubrics only for TESTING THE MECHANISM of the rubric reader (round 33 "2A-2", task 6a) — NOT evidence that
the reader works on real users' rubrics (the author and the reader's developer are the same person). Each PDF's first
page states CLEARLY:
    "FIXTURE — TỰ SOẠN, KHÔNG DÙNG ĐỂ ĐÁNH GIÁ" (self-authored fixture, not for evaluation)
Built into a temp folder (not eval/fixtures/seeded/ — so they don't mix with the real compliance-measurement fixtures).

    python eval/build_rubric_fixtures.py
"""
from pathlib import Path

import docx

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from tests.build_seeded_fixtures import font_path as _font_path  # noqa: E402  -- 1.0.0: Windows fonts or Liberation (Linux)
try:
    pdfmetrics.registerFont(TTFont("TimesNewRoman", str(_font_path("TNR"))))
except Exception:
    pass  # already registered by an earlier import (reportlab raises when a name is registered twice)

OUT_DIR = Path(__file__).resolve().parent.parent / "eval_scratch" / "rubric_fixtures"
OUT_DIR.mkdir(parents=True, exist_ok=True)

HEADER = "FIXTURE — TỰ SOẠN, KHÔNG DÙNG ĐỂ ĐÁNH GIÁ"
STYLE = ParagraphStyle("body", fontName="TimesNewRoman", fontSize=13, leading=20)
HEADER_STYLE = ParagraphStyle("header", fontName="TimesNewRoman", fontSize=14, leading=20, textColor="red")


def _write_doc(path, paragraphs, table_rows=None):
    doc = SimpleDocTemplate(str(path), pagesize=A4, topMargin=2 * cm, bottomMargin=2 * cm, leftMargin=2 * cm, rightMargin=2 * cm)
    flow = [Paragraph(HEADER, HEADER_STYLE), Spacer(1, 12)]
    for p in paragraphs:
        flow.append(Paragraph(p, STYLE))
        flow.append(Spacer(1, 6))
    if table_rows:
        t = Table(table_rows)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black"), ("FONTNAME", (0, 0), (-1, -1), "TimesNewRoman")]))
        flow.append(t)
    doc.build(flow)


def build_unclear_stream():
    """The 'chưa rõ luồng' (stream unclear) branch: no signal of any of the 3 streams (only general formatting requirements)."""
    path = OUT_DIR / "unclear_stream.pdf"
    _write_doc(path, [
        "Quy định trình bày tài liệu.",
        "Cỡ chữ thân bài là 13pt, phông Times New Roman.",
        "Lề trái 3.5cm, lề phải 2.0cm, lề trên 3.5cm, lề dưới 3.0cm.",
        "Giãn dòng 1.5 lần.",
    ])
    return path


def build_unsupported_value():
    """The 'giá trị chưa hỗ trợ' (unsupported value) branch: a requirement no catalogue function matches (ink colour, not a
    standard size/margin/font)."""
    path = OUT_DIR / "unsupported_value.pdf"
    _write_doc(path, [
        "FIXTURE — rubric khóa luận tốt nghiệp (QĐ 2020, tự soạn để test).",
        "Mọi trang phải được in bằng MỰC MÀU XANH DA TRỜI, không dùng mực đen hay mực màu khác.",
        "Bìa phải dán nhãn hologram chống giả ở góc trên bên phải.",
    ])
    return path


def build_not_found_quote_source():
    """Source for the 'a verbatim sentence that isn't found is dropped' branch -- the test itself builds a sentence NOT in
    this file when checking (no separate PDF needed, just 1 normal PDF to get a real 'extracted' and then try locate() on a
    made-up sentence)."""
    path = OUT_DIR / "not_found_quote_source.pdf"
    _write_doc(path, ["Đây là rubric khóa luận tốt nghiệp (QĐ 2020, tự soạn để test). Cỡ chữ thân bài là 13pt."])
    return path


def build_table_3col():
    """A 3-column table scoring sheet (criterion, description, level achieved) -- the 'table rubric' branch."""
    path = OUT_DIR / "table_3col.pdf"
    rows = [["Tiêu chí", "Mô tả", "Mức đạt"],
            ["Cỡ chữ", "Thân bài 13pt, Times New Roman", "Đạt/Không đạt"],
            ["Lề trang", "Trái 3.5cm, phải 2.0cm, trên 3.5cm, dưới 3.0cm", "Đạt/Không đạt"],
            ["Số trang nội dung", "Tối thiểu 40 trang, không kể phụ lục", "Đạt/Không đạt"]]
    _write_doc(path, ["FIXTURE — phiếu chấm khóa luận tốt nghiệp (QĐ 2020, tự soạn để test cơ chế đọc bảng)."], table_rows=rows)
    return path


def build_space_loss_fixture():
    """Reproduces the measurement bug found in round "2A-2d" Task 1: a PDF exported from Word may encode the gap between 2
    words PURELY as a position offset (the Td operator/whitespace in the content stream), WITHOUT a real space character
    -- fitz get_text("text")/"words" only joins CHARACTERS THAT EXIST, so it glues the 2 words together ("lềtrên"). Uses
    the low-level canvas (reportlab.pdfgen) to draw 2 strings ("Lề" and "trên") at 2 X positions separated by a gap the
    width of 1 space, but WITHOUT putting a ' ' character into any content stream -- exactly the bug mechanism measured on
    docs/Huong_dan_trinh_bay_khoa_luan_TN.pdf (see eval/changes/2026-10-07_rubric_space_reconstruction.md)."""
    from reportlab.pdfgen import canvas as pdfcanvas
    path = OUT_DIR / "space_loss.pdf"
    c = pdfcanvas.Canvas(str(path), pagesize=A4)
    c.setFont("TimesNewRoman", 14)
    c.drawString(2 * cm, 27 * cm, HEADER)
    c.setFont("TimesNewRoman", 13)
    y = 25 * cm
    space_w = pdfmetrics.stringWidth(" ", "TimesNewRoman", 13)
    x = 2 * cm
    c.drawString(x, y, "Lề")
    x += pdfmetrics.stringWidth("Lề", "TimesNewRoman", 13) + space_w  # jump the position = the width of 1 space, WITHOUT drawing a ' ' character
    c.drawString(x, y, "trên 3.5 cm")
    c.showPage()
    c.save()
    return path


def build_table_rubric_alt_labels_fixture():
    """A table rubric (criterion + score-level row + description row) using labels COMPLETELY DIFFERENT from the faculty's
    real file ("Score:", "Level description" instead of "Điểm =", "Tiêu chí =") -- round "2A-3" task 2: proves that
    checker/rubric_table_parse.py recognizes by STRUCTURE (a numeric-value row + a text description row right after the
    criterion row), NOT hard-coded to the real file's Vietnamese labels."""
    import openpyxl
    path = OUT_DIR / "table_rubric_alt_labels.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "GradingSheet"
    ws["A1"] = HEADER
    ws["A3"] = "Formatting Group"
    ws["C3"], ws["D3"], ws["E3"] = 1, 2, 3  # a GROUP row with numbers right above its main row (like the real file's "Điểm thái
                                            # độ"/1..5) -- MUST NOT be mistaken for a criterion (the next row is bool)
    ws["A4"] = "Code Quality"
    ws["B4"] = "Reviewer1"
    ws["C4"], ws["D4"], ws["E4"] = False, True, False
    ws["A5"] = "Score:"
    ws["C5"], ws["D5"], ws["E5"] = 0.0, 0.5, 1.0
    ws["A6"] = "Level description"
    ws["C6"], ws["D6"], ws["E6"] = "Poor structure", "Acceptable", "Excellent"
    ws["A8"] = "Documentation Completeness"
    ws["B8"] = "Reviewer2"
    ws["C8"], ws["D8"] = False, True
    ws["A9"] = "Score:"
    ws["C9"], ws["D9"] = 0.0, 2.0
    ws["A10"] = "Level description"
    ws["C10"], ws["D10"] = "Missing", "Complete"
    wb.save(str(path))
    return path


def render_as_scanned_copy(src_path, dst_path, dpi=150):
    """Opens a PDF with a text layer, renders each page to an IMAGE, and packs them back into a PDF WITHOUT a text layer
    (simulating a scan) -- uses fitz, no external service call."""
    import fitz
    src = fitz.open(str(src_path))
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi)
        new_page = out.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, pixmap=pix)
    out.save(str(dst_path))
    out.close()
    src.close()
    return dst_path


def build_xlsx_fixture():
    """A self-authored xlsx rubric (round "2A-2e", task 2) -- with a MERGED CELL (A1:C1) and a MULTI-LINE CELL (B6 holds 2
    lines with different requirements) to test the direct-read mechanism (not via PDF)."""
    import openpyxl
    path = OUT_DIR / "rubric_fixture.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "DeCuong"
    ws["A1"] = HEADER
    ws.merge_cells("A1:C1")
    ws["A3"], ws["B3"] = "Ngôn ngữ trình bày:", "Hệ CLC/ĐHTA: Tiếng Anh. Hệ còn lại: Tiếng Việt."
    ws["A4"], ws["B4"] = "Cỡ chữ:", "13pt, phông Times New Roman."
    ws["A5"], ws["B5"] = "Lề trang:", "trái 3.5cm, phải 2.0cm, trên 3.5cm, dưới 3.0cm."
    ws["A6"] = "Nội dung báo cáo phải có:"
    ws["B6"] = "Tối thiểu 30 trang nội dung.\nPhải nộp kèm thư mục mã nguồn source code đầy đủ."
    ws["A8"] = "Thể thức trình bày: xem Quy định trình bày, Mẫu báo cáo (văn bản riêng)."
    ws["A10"] = "OK"  # a short unit on 1 row -- nothing to merge, MUST be KEPT (Task 1)
    wb.save(str(path))
    return path


def build_docx_fixture():
    """A self-authored docx rubric (round "2A-2e", task 2) -- with a table that has a horizontally MERGED CELL (2 columns)
    to test reading it once."""
    d = docx.Document()
    d.add_paragraph(HEADER)
    d.add_paragraph("Yêu cầu chi tiết về định dạng văn bản báo cáo như sau: phông chữ Times New Roman, cỡ 13pt, "
                    "giãn dòng 1.5 lần.")
    d.add_paragraph("Báo cáo hằng tuần nộp qua hệ thống quản lý đồ án, không tính vào file báo cáo cuối kỳ.")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(0, 0).text = "Thời gian thuyết trình: 15 phút mỗi nhóm."
    table.cell(1, 0).text = "Ngôn ngữ"
    table.cell(1, 1).text = "Tiếng Việt hoặc Tiếng Anh theo hệ đào tạo."
    path = OUT_DIR / "rubric_fixture.docx"
    d.save(str(path))
    return path


def main():
    paths = {
        "unclear_stream": build_unclear_stream(),
        "unsupported_value": build_unsupported_value(),
        "not_found_quote_source": build_not_found_quote_source(),
        "table_3col": build_table_3col(),
        "space_loss": build_space_loss_fixture(),
        "xlsx_fixture": build_xlsx_fixture(),
        "docx_fixture": build_docx_fixture(),
        "table_rubric_alt_labels": build_table_rubric_alt_labels_fixture(),
    }
    paths["table_3col_scanned"] = render_as_scanned_copy(paths["table_3col"], OUT_DIR / "table_3col_scanned.pdf")
    for name, p in paths.items():
        print(f"{name}: {p}")


EXPECTED = ("unclear_stream.pdf", "unsupported_value.pdf", "not_found_quote_source.pdf", "table_3col.pdf", "space_loss.pdf",
            "rubric_fixture.xlsx", "rubric_fixture.docx", "table_rubric_alt_labels.xlsx", "table_3col_scanned.pdf")


def ensure():
    """release/1.0: the fixture folder is .gitignored -> a clean clone doesn't have it. If any file is missing, rebuilds the
    WHOLE set (deterministic)."""
    if any(not (OUT_DIR / n).is_file() for n in EXPECTED):
        main()
    return OUT_DIR


if __name__ == "__main__":
    main()
