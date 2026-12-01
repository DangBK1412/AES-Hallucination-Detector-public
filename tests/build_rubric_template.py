# -*- coding: utf-8 -*-
"""
Builds the table-rubric TEMPLATE file (2C-3, task 4): static/rubric_template.xlsx -- a "Rubric" sheet with one criterion per
row (columns: Tiêu chí | Mô tả | Mức 1..4 | Ghi chú; header row only, the user fills it in), and a "Hướng dẫn" (instructions)
sheet (text, not a criteria table). Read by checker/rubric_table_parse.parse_xlsx_template_rubric (via parse_xlsx_rubric_any).
    python eval/build_rubric_template.py
"""
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "rubric_template.xlsx"
HEADERS = ["Tiêu chí", "Mô tả", "Mức 1", "Mức 2", "Mức 3", "Mức 4", "Ghi chú"]
GUIDE = [
    "MẪU RUBRIC DẠNG BẢNG — mỗi hàng một tiêu chí.",
    "Điền rubric vào sheet 'Rubric', bắt đầu từ hàng 2, KHÔNG đổi tên các cột ở hàng 1.",
    "Cột 'Tiêu chí': tên/câu tiêu chí (bắt buộc). Hàng có cột này trống sẽ bị bỏ qua.",
    "Cột 'Mô tả': giải thích thêm tiêu chí (không bắt buộc).",
    "Cột 'Mức 1'..'Mức 4': mô tả từng mức nếu rubric có mức (không bắt buộc, có thể thêm cột 'Mức 5'...).",
    "Cột 'Ghi chú': ghi chú hành chính, không dùng để kiểm (không bắt buộc).",
    "Ví dụ một hàng: Tiêu chí = 'Trích dẫn nguồn tài liệu tham khảo'; Mô tả = 'Mọi nguồn trong danh mục đều được trích trong bài'.",
    "Rubric dạng văn bản tự do (PDF/DOCX) vẫn dùng được nhưng chỉ ở mức thử nghiệm; chép vào mẫu này cho kết quả tốt nhất.",
]


def build(out=OUT):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rubric"
    ws.append(HEADERS)
    for i, w in enumerate([40, 50, 25, 25, 25, 25, 25], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
        c.alignment = Alignment(wrap_text=True)
    g = wb.create_sheet("Hướng dẫn")
    g.column_dimensions["A"].width = 120
    for line in GUIDE:
        g.append([line])
    out.parent.mkdir(exist_ok=True)
    wb.save(out)
    return out


if __name__ == "__main__":
    print(build())
