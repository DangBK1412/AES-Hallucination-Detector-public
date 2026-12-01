# -*- coding: utf-8 -*-
"""
Builds a SELF-AUTHORED demo rubric (tests/fixtures/demo_rubric.xlsx) in the official one-criterion-per-row template
(static/rubric_template.xlsx, read by checker/rubric_table_parse.parse_xlsx_template_rubric). Four rows chosen to hit
the three row kinds: a citation row (→ "kiểm theo nhóm QĐ 2020", group trich_dan, by the keyword rule), two content rows
(→ "nội dung", questions + evidence search) and an oral-defense row (→ "không kiểm được", reason "cần vấn đáp"). The
row kinds for the last three come from the local LLM, so they can differ by model version. Used for
docs/LLM_RUBRIC_OUTPUT.md and its screenshots; no real rubric content.
    python tests/build_demo_rubric.py
"""
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "demo_rubric.xlsx"
HEADERS = ["Tiêu chí", "Mô tả", "Mức 1", "Mức 2", "Mức 3", "Mức 4", "Ghi chú"]
ROWS = [
    ["Trích dẫn và tài liệu tham khảo", "Mọi nguồn trong danh mục tài liệu tham khảo đều được trích dẫn trong bài",
     "Thiếu nhiều trích dẫn", "Thiếu một số trích dẫn", "Gần đủ trích dẫn", "Trích dẫn đầy đủ", ""],
    ["Lý do chọn đề tài", "Bài nêu rõ lý do chọn đề tài và mục tiêu nghiên cứu",
     "Không nêu", "Nêu sơ sài", "Nêu khá rõ", "Nêu rõ ràng", ""],
    ["Đánh giá kết quả", "Bài có phần thực nghiệm và so sánh kết quả với phương pháp khác",
     "Không có", "Có nhưng thiếu số liệu", "Có số liệu", "Có số liệu và so sánh", ""],
    ["Trả lời câu hỏi của hội đồng", "Sinh viên trả lời vấn đáp trước hội đồng",
     "Không trả lời được", "Trả lời một phần", "Trả lời khá", "Trả lời tốt", "Chấm tại buổi bảo vệ"],
]


def build(out=OUT):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rubric"
    ws.append(HEADERS)
    for r in ROWS:
        ws.append(r)
    out.parent.mkdir(exist_ok=True)
    wb.save(out)
    return out


if __name__ == "__main__":
    print(build())
