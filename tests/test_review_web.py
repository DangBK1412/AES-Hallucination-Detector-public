# -*- coding: utf-8 -*-
"""
test_review_web.py -- the /review page (merging the compliance lane + the content lane), NORMAL mode and BLIND mode.
The CONTENT lane runs pipeline5 through a cloud LLM, so the test REPLACES `app._run_background_audit` with a fake that has
progress and a format MATCHING the REAL audit (cross-checked against a real run of eval/run_review_real.py: a claim has no
severity key — severity is a key of by_severity —, and has a confidence_note).
Everything else (PDF→sections, page/paragraph location, the compliance lane, save/reopen, display, labels) runs FOR REAL.
    python test_review_web.py
"""
import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens a measurement/testing page (development mode, 2F-1)
import io
import json
import re
import sys
import time
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-06: a temporary, self-cleaning upload folder; never writes to the real uploads/
import app as app_module  # noqa: E402
import compliance_web  # noqa: E402
import review_web  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402

SEEDED = ROOT / "tests" / "fixtures" / "seeded"
client = app_module.app.test_client()
app_module.app.config["TESTING"] = True
REAL_SENTENCE = "Tran (2016) cho thấy trong những năm gần đây sự tiến bộ vượt bậc của khoa học kỹ thuật"   # a REAL sentence in base.pdf (P_INTRO)


def _claims():
    def c(t, text, sec, sev, reason):
        return {"claim": text, "claim_vi": text, "reason": reason, "reason_vi": reason, "section_title": sec, "claim_type": t,
                "suggested_action": "add citation", "confidence": 0.5, "confidence_note": "", "review_flag": False, "review_reason": ""}
    by = {"high": [], "medium": [], "low": []}
    for i in range(13):   # 13 different sections -> 13 groups, not merged
        sev = ["high", "medium", "low"][i % 3]
        by[sev].append(c("opinion_attribution", f"Claim số {i} về ý kiến: nội dung khẳng định cần nguồn.", f"SECTION-{i}", sev, f"Lý do riêng {i}"))
    for i in range(4):    # 4 claims of the same type, same section, same page (locatable), identical reason -> merged into 1 group
        by["medium"].append(c("design_specification", REAL_SENTENCE + (" " if i else ""), "1.1 Lý do", "medium", "It describes what will be covered."))
    by["low"].append(c("factual_error", "Câu sai sự thật giả lập không có trong PDF.", "SECTION-X", "low", "Lý do sai sự thật"))
    return by


class FakeAudit:
    mode = "ok"

    def __call__(self, report_id, json_path, log_path):
        A = app_module.AUDIT_JOBS
        if self.mode == "error":
            time.sleep(0.3)
            with app_module._AUDIT_LOCK:
                A[report_id].update(status="error", error="Chưa có OPENAI_API_KEY")
            return
        for done in (0, 2, 4):
            with app_module._AUDIT_LOCK:
                A[report_id].update(done=done, total=10)
            time.sleep(1.6)
        with app_module._AUDIT_LOCK:
            A[report_id].update(status="done", by_severity=_claims(), excluded=[{"claim": "x"}], n_claims=18, failed_chunks=1,
                                failed_chunk_sections=["S"], done=10, total=10, elapsed_seconds=7)


def post_pdf(path, name=None):
    r = client.post("/review/scan", data={"file": (io.BytesIO(open(path, "rb").read()), name or Path(path).name)}, content_type="multipart/form-data")
    assert r.status_code == 302, r.status_code
    return r.headers["Location"].rstrip("/").split("/")[-1]


def wait(job, both=True, timeout=300):
    t0, seen = time.time(), []
    while time.time() - t0 < timeout:
        s = client.get(f"/review/{job}/status.json").get_json()
        seen.append(s)
        if s["compliance"] not in ("queued", "running") and (not both or s["content"] not in ("queued", "running")):
            return s, seen
        time.sleep(0.5)
    raise AssertionError("timed out")


def main():
    real_audit = app_module._run_background_audit
    fake = FakeAudit()
    app_module._run_background_audit = fake
    try:
        pdf = SEEDED / "base.pdf"
        job = post_pdf(pdf)
        deadline = time.time() + 120
        while True:
            s = client.get(f"/review/{job}/status.json").get_json()
            if s["compliance"] == "done":
                break
            assert time.time() < deadline
            time.sleep(0.3)
        page = client.get(f"/review/{job}").get_data(as_text=True)
        assert "Làn 1" in page and "Làn 2" in page and "đạt ✓" in page
        if s["content"] in ("queued", "running"):
            assert "Còn khoảng" in page, "a running content lane must show 'còn khoảng N phút' (about N minutes left)"
        s, seen = wait(job)
        assert s["content"] == "done" and s["compliance"] == "done", s
        etas = [x["eta"] for x in seen if x.get("eta")]
        assert any(re.search(r"còn khoảng \d+ phút", e, re.I) for e in etas) and any("tiến độ hiện tại" in e for e in etas), etas
        web = client.get(f"/compliance/{job}/result.json").get_json()["findings"]
        # round 33b, task 2: /review shares compliance_web.start_job -- it now runs through the stream's rubric_path (defaulting
        # to the thesis stream when not matching corpus_doc_type.json), no longer the parameterless cc.run_all(pdf) as before.
        from checker import doc_type as dt
        from checker import stream_profile_loader as spl
        direct = cc.run_all(pdf, rubric_path=spl.rubric_path_for_stream(dt.STREAM_THESIS))
        if json.dumps(web, sort_keys=True, ensure_ascii=False) != json.dumps(direct, sort_keys=True, ensure_ascii=False):
            for x, y in zip(web, direct):
                if x != y:
                    print("DIFFERENT:", cc.label(x), x["status"], y["status"], "|", x["message"][:150], "|", y["message"][:150])
        assert json.dumps(web, sort_keys=True, ensure_ascii=False) == json.dumps(direct, sort_keys=True, ensure_ascii=False), "the compliance lane differs from run_all"
        html = client.get(f"/review/{job}").get_data(as_text=True)
        body = [f for f in direct if not f["clause_id"].startswith("CAP-")]
        for f in body:
            assert cc.label(f) in html, f"missing {cc.label(f)}"
        for st in ("đạt", "không đạt", "không áp dụng", "không kiểm được"):
            assert re.search(rf"<b>{sum(1 for f in body if f['status'] == st)}</b>", html)
        assert not re.search(r"\d+\s*/\s*10\b", html) and "điểm tổng" in html and "MiniCheck p=" not in html   # NLI isn't present; the heading layer only appears as "things to check by eye"
        # ---- Task 3: duplicate-source merging + before/after counts ----
        assert "Ý kiến/quan điểm chưa dẫn nguồn</strong> — 13 nhóm (13 phát hiện" in html
        assert "Xem thêm 3 nhóm (3 phát hiện)" in html
        assert "Danh sách vấn đề: 14 nhóm (14 phát hiện gốc" in html, "after separating out the no-action-needed type: 13+1 groups"
        # ---- Things to check by eye (the heading layer): only for chapters that DO exist, not a violation verdict ----
        assert "Việc cần xem bằng mắt" in html and "KHÔNG phải kết luận vi phạm" in html and "cần kiểm tay" in html
        assert "Không tìm thấy mục nào trong" in html and "Clopper" in html and "57–100%" in html and "48–100%" in html
        # ---- Task 2: the no_action_needed type moved out of the main list ----
        assert "Ghi nhận, không cần sửa" in html and "Máy còn ghi nhận 4 mục" in html
        main_part, noted_part = html.split("Ghi nhận, không cần sửa", 1)
        assert "Đặc tả thiết kế" not in main_part.split("Làn 2", 1)[1] and "Đặc tả thiết kế" in noted_part
        # merging: 4 claims of the same type/section/page -> 1 group, the identical reason is stated outright
        assert "4 phát hiện cùng loại, cùng mục, cùng trang" in noted_part and "giống hệt ở cả 4" in noted_part
        # ---- Task 1: evidence: page, the paragraph with the highlighted sentence, a PDF link to the right page, a page image ----
        assert re.search(r"<strong>Trang \d+</strong>", noted_part) and "Mở PDF đúng trang" in noted_part and "#page=" in noted_part
        assert "<mark>" in noted_part and "Tran (2016)" in noted_part and "/page/" in noted_part
        assert "Không định vị được câu này" in html, "a claim not in the PDF must clearly say it couldn't be located, never make something up"
        assert client.get(f"/review/{job}/pdf").mimetype == "application/pdf"
        assert client.get(f"/review/{job}/page/1.png").mimetype == "image/png"
        # ---- 3D (release/1.0): the thesis's label collection (lab mode) was removed -> the page no longer has grading / error-report forms ----
        assert "Câu hỏi 1 — phân loại" not in html and "/feedback" not in html and "/blind" not in html and "/free" not in html
        # ---- Task 5 (fixed 2026-10-17): per-type accuracy based on 95 labels likely written by an agent -> HIDDEN ----
        assert "73%" not in html and "22/30" not in html and "Loại này đúng khoảng" not in html
        assert re.search(r'<details class="ctype">', html) and not re.search(r'<details class="ctype" open', html)
        assert "THIẾU claim" in html
        # ---- reopening after losing memory ----
        review_web.REVIEWS.clear()
        compliance_web.JOBS.clear()
        again = client.get(f"/review/{job}")
        assert again.status_code == 200 and "14 nhóm" in again.get_data(as_text=True)
        loc = client.get(f"/review/{job}?view=location").get_data(as_text=True)
        assert "Theo vị trí trong bài" in loc and "Xác định" in loc and "Ước lượng" in loc
        # ---- 3D (release/1.0): the label-collection / blind-grading / manual-grading-queue routes were removed ----
        for path in (f"/review/{job}/blind", "/review2d1", "/review2c5", "/verify2e", "/reviewp2p"):
            assert client.get(path).status_code == 404, path
        for path in (f"/review/{job}/feedback", f"/review/{job}/free"):
            assert client.post(path, data={}).status_code in (404, 405), path
        print("  labeling routes removed: OK")

        fake.mode = "error"
        job2 = post_pdf(pdf, "b.pdf")
        s2, _ = wait(job2)
        assert s2["compliance"] == "done" and s2["content"] == "error"
        h2 = client.get(f"/review/{job2}").get_data(as_text=True)
        assert "Làn tuân thủ không bị ảnh hưởng" in h2 and "OPENAI_API_KEY" in h2 and "đạt ✓" in h2
        fake.mode = "ok"
    finally:
        app_module._run_background_audit = real_audit

    tmp = Path(UPLOADS) / "_scanned_review.pdf"
    src = fitz.open(str(SEEDED / "base.pdf"))
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=50)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, pixmap=pix)
    out.save(str(tmp))
    try:
        job3 = post_pdf(tmp, "scan.pdf")
        s3, _ = wait(job3)
        assert s3["compliance"] == "no_text_layer" and s3["content"] == "no_text_layer", s3
        h3 = client.get(f"/review/{job3}").get_data(as_text=True)
        assert "không có lớp chữ" in h3 and "KHÔNG phải kết luận" in h3 and "STRUCT13" not in h3 and "FMT-" not in h3
        print("  PDF without a text layer: OK")
    finally:
        tmp.unlink(missing_ok=True)
    print("\nAll test_review_web.py tests passed.")


def test_eta_text_unit():
    st = {"done": 2, "total": 10, "started": 1000.0}
    t = review_web.eta_text(st, now=1060.0)
    assert "Còn khoảng 4 phút" in t and "2/10" in t
    assert "Còn khoảng 1 phút" in review_web.eta_text({"done": 0, "total": 0, "started": None})
    print("test_eta_text_unit -- passed")


if __name__ == "__main__":
    test_eta_text_unit()
    main()
