# -*- coding: utf-8 -*-
"""1.2.0: the rubric part of the result page in English. The `content` block of the JSON stores the system's own texts in
Vietnamese (where the rubric interpretation came from, «chưa kiểm chứng …», the reason a criterion or a question is not
checkable, the QĐ 2020 finding messages). With the English UI every such SYSTEM text is shown in English; a text taken
from the rubric file (the criterion, its source cell) and the essay's own text are shown unchanged. DISPLAY ONLY: the
JSON is never changed.

    content_for(content, lang) -> the block to display (the same object for "vi"; a translated copy for "en")

A system text with no English form here (a QĐ 2020 clause outside the citation / reference-list groups, a future
message) is replaced by a fixed English sentence, never shown in Vietnamese on the English page.
"""
import copy
import re

# where the rubric interpretation came from (checker/one_step_check.header_text, checker/rubric_interpret.get_or_build)
_HEADER = [
    (re.compile(r"^Rubric do máy tự hiểu, chưa có người duyệt"), "Rubric interpreted by the machine, not reviewed by a person"),
    (re.compile(r"^Rubric đã được duyệt \(phiên bản (.+?), phiên (.+?), mã băm (.+?)\)"),
     r"Rubric reviewed by a person (version \1, session \2, hash \3)"),
]
_HEADER_EDITS = re.compile(r" — có (\d+) sửa trên trang kết quả$")
_HOW = [
    (re.compile(r"^máy tự hiểu \(chưa có cách hiểu nào cho file này\)$"),
     "interpreted by the machine (no interpretation existed for this file)"),
    (re.compile(r"^dùng lại cách hiểu đã lưu cho file này \(phiên bản cách hiểu (.+)\)$"),
     r"reused the interpretation saved for this file (interpretation version \1)"),
    (re.compile(r"^dùng lại cách hiểu đã lưu \(phiên bản cách hiểu (.+), dựa trên bản người duyệt (.+)\)$"),
     r"reused the saved interpretation (interpretation version \1, based on the reviewed version \2)"),
    (re.compile(r"^dùng bản người duyệt phiên bản (.+) \(phiên (.+), mã băm (.+)\)$"),
     r"used the reviewed version \1 (session \2, hash \3)"),
    (re.compile(r"^đo: bỏ qua bản người duyệt và cách hiểu đã lưu, KHÔNG lưu$"),
     "measurement: ignored the reviewed version and the saved interpretations, NOT saved"),
]
# checker/content_evidence
_NOTE = {"chưa kiểm chứng — chỉ kiểm sự có mặt của bằng chứng theo cách tìm, không đánh giá nội dung/chất lượng":
         "not checked for correctness — only whether evidence is present, found by the search rules; the content and "
         "its quality are not judged"}
_QUESTION_REASON = {
    "không xác định được chương nội dung của báo cáo (không thấy tiêu đề chương)":
        "the report's content chapters could not be identified (no chapter headings found)",
    "không kiểm được — chưa có cách tìm cho câu hỏi này": "not checkable — no search rule for this question yet",
    "không kiểm được — câu hỏi cần người chấm đánh giá": "not checkable — the question needs the grader's judgement",
}
# checker/rubric_criterion_rewrite.REASONS (why a criterion is not checkable)
_REASON = {"ngoài phạm vi file báo cáo": "outside the scope of the report file", "cần vấn đáp": "needs an oral defence",
           "cần mã nguồn": "needs the source code", "cần đánh giá chất lượng của người chấm": "needs the grader's quality judgement",
           "tham chiếu văn bản khác": "refers to another document", "cần công cụ đạo văn": "needs a plagiarism tool",
           "khác": "other"}
_ROW_ERROR = {"chưa chạy QĐ 2020": "the QĐ 2020 checks were not run",
              "chưa dựng chỉ mục báo cáo": "the report's index could not be built"}

# QĐ 2020 findings of the reference-list and citation groups (checker/compliance_checks_v1), the «not met» messages
_SOURCE_TYPE = {"sách": "book", "bài báo tạp chí": "journal article", "chương sách": "book chapter",
                "kỷ yếu hội nghị": "conference paper", "khóa luận/luận văn": "thesis", "tổ chức làm tác giả": "organization as author",
                "tài liệu internet": "internet source"}
_FIELD = {"(Năm)": "(Year)", "tên sách": "book title", "Nơi xuất bản: Nhà xuất bản": "Place: Publisher", "tên bài": "article title",
          "Volume(Số)": "Volume(Issue)", "số trang": "pages", "tên chương": "chapter title", "biên tập viên (Ed.)": "editors (Ed.)",
          "(pp. trang)": "(pp. pages)", "tên bài báo cáo": "paper title", "tên luận văn": "thesis title", "(Thể loại)": "(Type)",
          "cơ sở đào tạo": "institution", "quốc gia": "country", "tên tài liệu": "document title",
          "thời gian truy cập": "access date", "đường dẫn": "URL"}


def _fields(s):
    names = [n.strip() for n in re.split(r", (?=\(|[a-zA-ZÀ-ỹ])", s)]
    return ", ".join(_FIELD.get(n, n) for n in names) if all(n in _FIELD for n in names) else None


def _format_fail(m):
    t, f = _SOURCE_TYPE.get(m.group(3)), _fields(m.group(4))
    if t is None or f is None:
        return None
    return f"{m.group(1)}/{m.group(2)} {t} entries lack a required field ({f})."


_FINDING = [
    (r"^0 trích dẫn trong thân bài \(APA=0, IEEE hợp lệ=0, văn bản pháp luật=0\) trong khi Danh mục tham khảo có (\d+) mục"
     r" — các nguồn được liệt kê nhưng không được trích ở bất kỳ đâu\.$",
     r"0 citations in the body (APA 0, valid IEEE 0, legal documents 0) while the reference list has \1 entries — the "
     r"sources are listed but never cited."),
    (r"^(\d+) mục \((.+?); (\d+) mục nghi bị gộp\), (\d+) nguồn được trích trong bài: (\d+) mục trong danh mục KHÔNG được "
     r"trích, (\d+) trích dẫn KHÔNG có trong danh mục\.$",
     r"\1 entries (split by \2; \3 suspected merged), \4 sources cited in the body: \5 list entries not cited, \6 "
     r"citations not found in the list."),
    (r"^Danh mục có (\d+) dòng, KHÔNG dòng nào khớp khuôn APA 'Tác giả\. \(Năm\)\.' \(cũng không theo IEEE — danh sách tên "
     r"tài liệu trần\)\.$",
     r"The reference list has \1 lines and NONE matches the APA pattern 'Author. (Year).' (nor IEEE — a bare list of titles)."),
    (r"^(\d+) mục: (\d+) APA, (\d+) IEEE, (\d+) không khớp khuôn nào, (\d+) nghi bị gộp \(không phân loại được\)\.$",
     r"\1 entries: \2 APA, \3 IEEE, \4 matching no pattern, \5 suspected merged (not classified)."),
    (r"^KHÔNG thấy dòng tiêu đề 'REFERENCES'/'DANH MỤC TÀI LIỆU THAM KHẢO'\.$",
     r"No reference-list heading line found ('REFERENCES' or its Vietnamese form)."),
    (r"^Tiếng Việt và tiếng nước ngoài đan xen nhau, không tách khối: (\d+) mục tiếng Việt, (\d+) mục nước ngoài, (\d+) khối "
     r"liên tiếp \(cần (\d+)\)\.$",
     r"Vietnamese and foreign-language entries are interleaved, not in separate blocks: \1 Vietnamese, \2 foreign, \3 "
     r"consecutive blocks (\4 expected)."),
    (r"^(\d+) cặp mục liên tiếp KHÔNG xếp ABC theo họ tác giả \(so sánh bỏ dấu, trong từng khối ngôn ngữ\)\.$",
     r"\1 pairs of consecutive entries are NOT in alphabetical order of the author's surname (accents ignored, within each "
     r"language block)."),
    (r"^(\d+)/(\d+) mục (.+?) thiếu trường bắt buộc \((.+)\)\.$", _format_fail),
    (r"^(\d+)/(\d+) trích dẫn dạng 'Họ \(Năm\)' liệt kê ≥3 tác giả \(quy định: ≥3 tác giả viết 'Họ tác giả 1 và cộng sự "
     r"\(Năm\)'\)\.$",
     r"\1/\2 'Surname (Year)' citations list 3 or more authors (rule: with 3 or more authors write 'First surname et al. "
     r"(Year)')."),
    (r"^(\d+) nhóm trích dẫn nhiều tài liệu trong cùng ngoặc đơn sai quy cách \(phải cách nhau dấu chấm phẩy, theo thứ tự năm "
     r"xuất bản\)\.$",
     r"\1 groups of several works in one pair of parentheses are not in the required form (separated by semicolons, in "
     r"order of publication year)."),
    (r"^(\d+) trích dẫn dài sai quy cách \(ngưỡng 'dài' = (\d+) từ, dự án đặt theo APA\)\.$",
     r"\1 long quotations are not in the required form ('long' = \2 words, the project's threshold, after APA)."),
    (r"^Có (\d+) văn bản quy phạm pháp luật trong danh mục nhưng KHÔNG có tiêu đề mục 'Văn bản quy phạm pháp luật' đứng "
     r"trước chúng\.$",
     r"The list has \1 legal documents but NO 'legal documents' sub-heading before them."),
    (r"^Tài liệu tham khảo thường xen giữa các văn bản quy phạm pháp luật \(phải tách 2 mục\)\.$",
     r"Ordinary references are mixed in among the legal documents (they must be in 2 separate parts)."),
    (r"^(\d+)/(\d+) văn bản quy phạm pháp luật sai khuôn dạng quy định .*$",
     r"\1/\2 legal documents are not in the required form."),
]
_FINDING = [(re.compile(p, re.S), r) for p, r in _FINDING]
FINDING_FALLBACK = "not met; the detailed message is only available in the Vietnamese interface."
TEXT_FALLBACK = "(details only available in the Vietnamese interface)"


def _by_patterns(text, table, fallback):
    for pat, rep in table:
        m = pat.match(text)
        if m:
            out = rep(m) if callable(rep) else m.expand(rep)
            if out:
                return out
    return fallback


def finding_en(message):
    """One QĐ 2020 finding message -> English (a fixed sentence if it has no English form)."""
    return _by_patterns(message or "", _FINDING, FINDING_FALLBACK) if message else message


def header_en(text):
    if not text:
        return text
    m = _HEADER_EDITS.search(text)
    base = _HEADER_EDITS.sub("", text)
    out = _by_patterns(base, _HEADER, TEXT_FALLBACK)
    return out + (f" — {m.group(1)} edit(s) on the result page" if m else "")


def _lookup(text, table):
    return table.get(text, TEXT_FALLBACK) if text else text


def content_for(content, lang, message_en=None):
    """The `content` block to display in `lang` (see the module docstring)."""
    if lang != "en" or not content:
        return content
    c = copy.deepcopy(content)
    c["header"] = header_en(c.get("header"))
    c["how"] = _by_patterns(c["how"], _HOW, TEXT_FALLBACK) if c.get("how") else c.get("how")
    if c.get("message"):
        en = message_en(c["message"]) if message_en else c["message"]
        c["message"] = en if en != c["message"] else TEXT_FALLBACK
    for r in c.get("rows") or []:
        x = r.get("evaluation") or {}
        if x.get("error"):
            x["error"] = _lookup(x["error"], _ROW_ERROR)
        if x.get("note"):
            x["note"] = _lookup(x["note"], _NOTE)
        if x.get("type") == "unsupported":
            x["reason"] = _lookup(x.get("reason"), _REASON)      # reason_detail (a document name / note) stays as written
        for i in x.get("issues") or []:                    # the «not met» findings (the only ones shown)
            i["message"] = finding_en(i.get("message"))
        for q in x.get("questions") or []:
            if q.get("reason"):
                q["reason"] = _QUESTION_REASON.get(q["reason"], TEXT_FALLBACK)
    return c
