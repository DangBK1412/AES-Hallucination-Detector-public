# -*- coding: utf-8 -*-
"""
Reads xlsx/docx rubrics DIRECTLY (round "2A-2e", task 2) -- not via PDF, the text taken exactly from cells/paragraphs
(openpyxl/python-docx), nothing lost through an intermediate PDF rendering layer. Returns THE SAME "extracted" contract as
checker/rubric_pdf_reader.py (`{"kind", "pages", "error", "classify"}`) so everything after it (stream detection,
normative-sentence filtering, the LLM choosing numbers, review, saving, hashing) IS SHARED with PDF, with NO further changes
needed in those steps.

Unlike PDF: the `page` of each "pages" element (and of each unit split by rubric_unit_split.py) holds a LOCATION STRING
("Sheet1!B47", "đoạn 12", "bảng 1 ô 2,3") instead of a page number -- rubric_unit_split.py treats "page" as an arbitrary
label, not assuming a number, so nothing needs changing there.

xlsx: each ROW with text (after reading merged cells once -- openpyxl by default returns None for every cell that isn't the
anchor cell of a merged range, so plainly reading `cell.value` already "reads it once") is its own "page" (`page` = the
location of the FIRST cell with text on that row) -- keeping label–content pairs on the same row as 1 unit with context
(joined with " | ", the same convention used for PDF table rows). Multi-line cells: keeps the `\n` in the cell value --
rubric_unit_split.py splits a "page" into units by LINE (`text.split("\n")`) and then by sentence, so it automatically
"splits by line" with no special code.

docx: each PARAGRAPH is 1 "page" (`page` = "đoạn <n>"); each TABLE CELL is its own "page" (`page` = "bảng <t> ô <r>,<c>"),
merged cells (python-docx returns the same Cell for every merged position) are read only once via the set of seen `_tc`.
"""
from pathlib import Path

import docx
import openpyxl


def read_xlsx(path):
    """-> {'kind': 'xlsx', 'pages': [...], 'error': str|None, 'classify': {...}}."""
    try:
        wb = openpyxl.load_workbook(str(path), data_only=True)
    except Exception as e:
        return {"kind": "xlsx", "pages": [], "error": f"Không đọc được file xlsx: {e}",
                "classify": {"kind": "xlsx", "reason": "lỗi đọc file", "pages_without_text": []}}
    pages = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            cells = [(c.coordinate, str(c.value).strip()) for c in row if c.value is not None and str(c.value).strip()]
            if not cells:
                continue
            loc = f"{ws.title}!{cells[0][0]}"
            text = cells[0][1] if len(cells) == 1 else " | ".join(v for _, v in cells)
            pages.append({"page": loc, "text": text, "tables": []})
    if not pages:
        return {"kind": "xlsx", "pages": [], "error": "File xlsx không có nội dung nào.",
                "classify": {"kind": "xlsx", "reason": "rỗng", "pages_without_text": []}}
    reason = f"{len(wb.worksheets)} sheet, {len(pages)} hàng có chữ — đọc trực tiếp bằng openpyxl (không qua PDF)."
    return {"kind": "xlsx", "pages": pages, "error": None,
            "classify": {"kind": "xlsx", "reason": reason, "pages_without_text": [], "n_sheets": len(wb.worksheets)}}


def read_docx(path):
    """-> {'kind': 'docx', 'pages': [...], 'error': str|None, 'classify': {...}}."""
    try:
        d = docx.Document(str(path))
    except Exception as e:
        return {"kind": "docx", "pages": [], "error": f"Không đọc được file docx: {e}",
                "classify": {"kind": "docx", "reason": "lỗi đọc file", "pages_without_text": []}}
    pages = []
    for i, para in enumerate(d.paragraphs, start=1):
        text = para.text.strip()
        if text:
            pages.append({"page": f"đoạn {i}", "text": text, "tables": []})
    seen_tc = set()
    for ti, table in enumerate(d.tables, start=1):
        for ri, row in enumerate(table.rows, start=1):
            for ci, cell in enumerate(row.cells, start=1):
                if id(cell._tc) in seen_tc:
                    continue  # a merged cell (python-docx returns the SAME Cell for every merged position) -- read once
                seen_tc.add(id(cell._tc))
                text = cell.text.strip()
                if text:
                    pages.append({"page": f"bảng {ti} ô {ri},{ci}", "text": text, "tables": []})
    if not pages:
        return {"kind": "docx", "pages": [], "error": "File docx không có nội dung nào.",
                "classify": {"kind": "docx", "reason": "rỗng", "pages_without_text": []}}
    reason = f"{len(d.paragraphs)} đoạn, {len(d.tables)} bảng — đọc trực tiếp bằng python-docx (không qua PDF)."
    return {"kind": "docx", "pages": pages, "error": None,
            "classify": {"kind": "docx", "reason": reason, "pages_without_text": [],
                         "n_paragraphs": len(d.paragraphs), "n_tables": len(d.tables)}}


def classify_and_extract(path):
    """-> (classify, extracted) -- routes by the file's EXTENSION (round "2A-2e", task 2): .xlsx/.docx are read directly
    (the functions in this module), .pdf uses checker/rubric_pdf_reader.py as before (3 forms text/table/scan)."""
    from checker import rubric_pdf_reader as rpr
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        classify = rpr.classify_rubric_pdf(path)
        extracted = rpr.extract_rubric(path, kind=classify["kind"])
        return classify, extracted
    if ext == ".xlsx":
        extracted = read_xlsx(path)
        return extracted["classify"], extracted
    if ext == ".docx":
        extracted = read_docx(path)
        return extracted["classify"], extracted
    classify = {"kind": "unsupported", "reason": f"Định dạng {ext or '(không rõ)'} chưa được hỗ trợ.",
               "pages_without_text": []}
    extracted = {"kind": "unsupported", "pages": [],
                "error": "Chỉ hỗ trợ PDF, XLSX, DOCX. Hãy tải lại rubric ở một trong 3 định dạng này.",
                "classify": classify}
    return classify, extracted
