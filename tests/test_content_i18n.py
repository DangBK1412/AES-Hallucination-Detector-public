# -*- coding: utf-8 -*-
"""1.2.0: content_i18n — the rubric part's SYSTEM texts in English on the English page; texts from the rubric file
stay as written; the JSON is never changed. Data: tests/fixtures/demo_rubric_content.json (the `content` block of the
self-authored demo essay + the self-authored demo rubric tests/fixtures/demo_rubric.xlsx, interpreted by the local
model, recorded 2026-11-28 with the 1.2.0 code: QĐ 2020 clauses on the source checker's entries, CITE-DUTY-01 for
reference only) and self-authored finding messages built from the templates of
checker/compliance_checks_v1."""
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import content_i18n as ci  # noqa: E402

VI_LETTERS = re.compile(r"[àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]", re.I)
CONTENT = json.loads((ROOT / "tests" / "fixtures" / "demo_rubric_content.json").read_text(encoding="utf-8"))


def _system_texts(c):
    """Every system text the result page shows from a content block."""
    out = [c.get("header"), c.get("how"), c.get("message")]
    for r in c["rows"]:
        x = r["evaluation"]
        out += [x.get("note"), x.get("error"), x.get("reason") if x.get("type") == "unsupported" else None]
        out += [i["message"] for i in x.get("issues") or []]
        out += [q.get("reason") for q in x.get("questions") or []]
    return [t for t in out if t]


def test_vi_unchanged():
    assert ci.content_for(CONTENT, "vi") is CONTENT


def test_demo_en():
    before = copy.deepcopy(CONTENT)
    en = ci.content_for(CONTENT, "en")
    assert CONTENT == before, "the JSON must not change"
    texts = _system_texts(en)
    assert len(texts) >= 15, texts
    bad = [t for t in texts if VI_LETTERS.search(t) or t in (ci.TEXT_FALLBACK, ci.FINDING_FALLBACK)]
    assert not bad, bad                                     # every demo text has its real English form
    assert en["header"] == "Rubric interpreted by the machine, not reviewed by a person"
    issues = {i["clause_id"]: i["message"] for r in en["rows"] for i in r["evaluation"].get("issues") or []}
    assert issues["REFLIST-SORT-01"].startswith("6 pairs of consecutive entries are NOT in alphabetical order")
    assert issues["REFLIST-FORMAT-CONFERENCE-01"].startswith("1/1 conference paper entries lack a required field ((Year), "
                                                             "paper title, editors (Ed.), (pp. pages), Place: Publisher)")
    unsupported = [r["evaluation"] for r in en["rows"] if r["evaluation"]["type"] == "unsupported"]
    assert unsupported and unsupported[0]["reason"] == "needs an oral defence"
    # the rubric's own texts are unchanged
    for a, b in zip(CONTENT["rows"], en["rows"]):
        assert a["criterion"] == b["criterion"]
        assert [q["question"] for q in a["evaluation"].get("questions") or []] == \
               [q["question"] for q in b["evaluation"].get("questions") or []]


FINDINGS = {   # self-authored messages in the exact form of compliance_checks_v1 (FAIL), -> the English start expected
    "0 trích dẫn trong thân bài (APA=0, IEEE hợp lệ=0, văn bản pháp luật=0) trong khi Danh mục tham khảo có 7 mục — các "
    "nguồn được liệt kê nhưng không được trích ở bất kỳ đâu.": "0 citations in the body",
    "Danh mục có 9 dòng, KHÔNG dòng nào khớp khuôn APA 'Tác giả. (Năm).' (cũng không theo IEEE — danh sách tên tài liệu "
    "trần).": "The reference list has 9 lines",
    "12 mục: 9 APA, 2 IEEE, 1 không khớp khuôn nào, 0 nghi bị gộp (không phân loại được).": "12 entries: 9 APA, 2 IEEE",
    "KHÔNG thấy dòng tiêu đề 'REFERENCES'/'DANH MỤC TÀI LIỆU THAM KHẢO'.": "No reference-list heading line found",
    "Tiếng Việt và tiếng nước ngoài đan xen nhau, không tách khối: 3 mục tiếng Việt, 4 mục nước ngoài, 5 khối liên tiếp "
    "(cần 2).": "Vietnamese and foreign-language entries are interleaved",
    "2 cặp mục liên tiếp KHÔNG xếp ABC theo họ tác giả (so sánh bỏ dấu, trong từng khối ngôn ngữ).": "2 pairs of consecutive",
    "1/2 mục sách thiếu trường bắt buộc ((Năm), tên sách, Nơi xuất bản: Nhà xuất bản).":
        "1/2 book entries lack a required field ((Year), book title, Place: Publisher).",
    "1/1 mục bài báo tạp chí thiếu trường bắt buộc ((Năm), tên bài, Volume(Số), số trang).":
        "1/1 journal article entries lack a required field ((Year), article title, Volume(Issue), pages).",
    "1/1 mục chương sách thiếu trường bắt buộc ((Năm), tên chương, biên tập viên (Ed.), (pp. trang), Nơi xuất bản: Nhà "
    "xuất bản).": "1/1 book chapter entries lack",
    "1/3 mục kỷ yếu hội nghị thiếu trường bắt buộc ((Năm), tên bài báo cáo, biên tập viên (Ed.), (pp. trang), Nơi xuất "
    "bản: Nhà xuất bản).": "1/3 conference paper entries lack",
    "1/1 mục khóa luận/luận văn thiếu trường bắt buộc ((Năm), tên luận văn, (Thể loại), cơ sở đào tạo, quốc gia).":
        "1/1 thesis entries lack a required field ((Year), thesis title, (Type), institution, country).",
    "2/2 mục tổ chức làm tác giả thiếu trường bắt buộc ((Năm), tên tài liệu, Nơi xuất bản: Nhà xuất bản).":
        "2/2 organization as author entries lack",
    "3/3 mục tài liệu internet thiếu trường bắt buộc ((Năm), tên tài liệu, thời gian truy cập, đường dẫn).":
        "3/3 internet source entries lack",
    "2/5 trích dẫn dạng 'Họ (Năm)' liệt kê ≥3 tác giả (quy định: ≥3 tác giả viết 'Họ tác giả 1 và cộng sự (Năm)').":
        "2/5 'Surname (Year)' citations",
    "1 nhóm trích dẫn nhiều tài liệu trong cùng ngoặc đơn sai quy cách (phải cách nhau dấu chấm phẩy, theo thứ tự năm "
    "xuất bản).": "1 groups of several works",
    "1 trích dẫn dài sai quy cách (ngưỡng 'dài' = 40 từ, dự án đặt theo APA).": "1 long quotations",
    "Có 2 văn bản quy phạm pháp luật trong danh mục nhưng KHÔNG có tiêu đề mục 'Văn bản quy phạm pháp luật' đứng trước "
    "chúng.": "The list has 2 legal documents",
    "Tài liệu tham khảo thường xen giữa các văn bản quy phạm pháp luật (phải tách 2 mục).": "Ordinary references are mixed",
    "1/2 văn bản quy phạm pháp luật sai khuôn dạng quy định (Luật: 'Tên (Luật số …) ngày d/m/yyyy'; dưới luật: 'Loại số "
    "… của <cơ quan> ngày d/m/yyyy').": "1/2 legal documents are not in the required form.",
}


def test_finding_templates():
    for vi, en in FINDINGS.items():
        out = ci.finding_en(vi)
        assert out.startswith(en) and not VI_LETTERS.search(out), (vi, out)


def test_fallbacks():
    # a clause outside the citation groups / an unknown text -> a fixed English sentence, never the Vietnamese text
    assert ci.finding_en("Lề trái 2,5 cm, phải là 3 cm.") == ci.FINDING_FALLBACK
    c = {"rubric_used": True, "header": "Rubric đã được duyệt (phiên bản 3, phiên abcd1234, mã băm 9f9f) — có 2 sửa trên "
                                        "trang kết quả", "how": "một cách hiểu mới", "status": "done", "rows": [
        {"criterion": {"quote": "Tiêu chí tự soạn"}, "evaluation": {"type": "unsupported", "reason": "lý do lạ",
                                                                  "reason_detail": "Quy chế đồ án"}}]}
    en = ci.content_for(c, "en")
    assert en["header"] == "Rubric reviewed by a person (version 3, session abcd1234, hash 9f9f) — 2 edit(s) on the result page"
    assert en["how"] == ci.TEXT_FALLBACK and en["rows"][0]["evaluation"]["reason"] == ci.TEXT_FALLBACK
    assert en["rows"][0]["evaluation"]["reason_detail"] == "Quy chế đồ án"     # written by a person: unchanged


if __name__ == "__main__":
    test_vi_unchanged()
    test_demo_en()
    test_finding_templates()
    test_fallbacks()
    print("test_content_i18n: demo content block + 19 finding templates + fallbacks -- ALL PASS")
