# -*- coding: utf-8 -*-
"""3B-5 tasks 1–3: the ANNOTATED PDF. The self-authored demo essay (eval/fixtures/demo_essay.pdf) + recorded lookup
responses (eval/fixtures/demo_essay_responses.json, replayed), under eval/net_guard (0 outbound connections). A temp
folder, never writing to the real uploads/.
    python eval/test_annotated_pdf.py
  a. the number of annotations in the PDF = highlighted entries + highlighted sentences; colors match the status; notes
     carry the Vietnamese status; Unverifiable entries aren't highlighted; pdf_boxes are filled in; validate() passes;
     the original file isn't modified
  b. an entry that can't be located in the PDF -> skipped, counted in run.annotation, the job still finishes
  c. web: the uploaded file is deleted, the annotated PDF stays in the job folder and can be downloaded
     (GET /r/<job>.pdf); the result page has the buttons «Download annotated PDF», «Delete this result», and the line
     «Results and the annotated file self-delete after 24 hours…»; simulating 25 hours for only the annotated file ->
     the annotated file is cleaned up (the JSON remains); 3B-7: result.json at 25 hours -> the whole job folder is gone;
     the delete button -> both the PDF and the JSON are gone
"""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fitz  # noqa: E402
from flask import Flask  # noqa: E402

import unified_web  # noqa: E402
from checker import lookup_replay  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker import pdf_annotate  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
TMP = Path(tempfile.mkdtemp(prefix="test_annotated_pdf_"))


def _annots(path):
    out = []
    with fitz.open(str(path)) as doc:
        for p in doc:
            for a in p.annots():
                out.append({"page": p.number + 1, "type": a.type[1], "color": tuple(round(x, 2) for x in a.colors["stroke"]),
                            "note": a.info["content"], "kind": a.info["subject"]})
    return out


def _run_demo(out_pdf, extra_ref=False):
    orig = osc.references

    def refs_plus(ctx, fallback=True):
        refs = orig(ctx, fallback=fallback)
        return refs + [{"raw": "Zylberstein, Q. (2031). A reference that is not printed anywhere in this essay. Nowhere "
                               "Journal, 1(1), 1-2.", "title": "A reference that is not printed anywhere in this essay",
                        "authors": ["Zylberstein, Q."], "year": "2031", "doi": None, "url": None}]
    if extra_ref:
        osc.references = refs_plus
    try:
        with net_guard.block_external() as att, lookup_replay.replay(str(REPLAY)), \
                contextlib.redirect_stdout(io.StringIO()):
            res = run_unified(PDF, online_lookup=True, annotated_pdf=out_pdf)
    finally:
        osc.references = orig
    assert att == [], att
    validate(res)
    return res


def test_a_annotations_match_statuses():
    sha_before = hashlib.sha256(PDF.read_bytes()).hexdigest()
    out = TMP / "demo_danh_dau.pdf"
    res = _run_demo(out)
    ann = res["run"]["annotation"]
    cits = res["citations"]
    colored = [c for c in cits if pdf_annotate.STATUS_STYLE[c["status"]][1] is not None]
    sent = [c for c in cits if c["status"] in pdf_annotate.SENTENCE_STATUSES and c["context_sentence"]]
    annots = _annots(out)
    assert ann["file"] == out.name and ann["refs_not_located"] == 0 and ann["sentences_not_located"] == 0, ann
    assert ann["refs_annotated"] == len(colored) and ann["sentences_annotated"] == len(sent), ann
    assert len(annots) == ann["annotations"] == ann["refs_annotated"] + ann["sentences_annotated"], (len(annots), ann)
    assert all(a["type"] == "Highlight" for a in annots)
    refs = [a for a in annots if a["kind"] == "reference"]
    for c, a in zip(colored, refs):                         # annotation order = entry order in the reference list
        label, color = pdf_annotate.STATUS_STYLE[c["status"]]
        assert a["color"] == tuple(round(x, 2) for x in color), (c["status"], a["color"])
        assert a["note"].split("\n")[0].endswith(label) and "Lý do: " in a["note"] and "Ứng viên gần nhất: " in a["note"]
    for a in (a for a in annots if a["kind"] == "sentence"):
        assert a["note"].startswith("Trích dẫn tới mục [") and a["note"].split(" – ")[1] in ("Bịa", "Không tìm thấy"), a
        assert a["color"] in {(0.96, 0.36, 0.36), (1.0, 0.65, 0.25)}
    # red / orange / yellow / light green all appear on the demo; Unverifiable is never highlighted
    assert {pdf_annotate.STATUS_STYLE[c["status"]][0] for c in colored} >= {"Bịa", "Không tìm thấy", "Cần xác minh",
                                                                           "Đã xác minh"}
    assert all(c["pdf_boxes"] and all(b["kind"] == "reference" for b in c["pdf_boxes"][:1]) for c in cits)
    assert all(any(b["kind"] == "sentence" for b in c["pdf_boxes"]) for c in sent)
    ref_page = {b["page"] for c in cits for b in c["pdf_boxes"] if b["kind"] == "reference"}
    assert ref_page == {2} and {a["page"] for a in annots if a["kind"] == "sentence"} == {1}, ref_page
    assert hashlib.sha256(PDF.read_bytes()).hexdigest() == sha_before                      # the original file isn't modified
    print(f"a. {len(annots)} annotations = {ann['refs_annotated']} entries + {ann['sentences_annotated']} sentences; colors "
          f"match the status, notes in Vietnamese; {len(cits)}/{len(cits)} entries have pdf_boxes; validate() passes; "
          f"original file intact -- pass")


def test_b_unlocatable_item_counted():
    out = TMP / "demo_danh_dau_b.pdf"
    res = _run_demo(out, extra_ref=True)
    ann = res["run"]["annotation"]
    assert len(res["citations"]) == 11 and res["citations"][-1]["pdf_boxes"] == [], res["citations"][-1]["pdf_boxes"]
    assert ann["refs_not_located"] == 1 and ann["annotations"] == len(_annots(out)), ann
    assert not [e for e in res["errors"] if e["step"] == "annotate"], res["errors"]
    assert res["overview"]["citation_score"] is not None
    print(f"b. an entry not in the PDF -> skipped, refs_not_located = 1, {ann['annotations']} annotations, job finished -- pass")


def _app(upload):
    app = Flask("test_annotated_pdf", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "test-annotated-pdf"
    app.config["TESTING"] = True
    app.context_processor(lambda: {"lab_mode": False})
    unified_web.register(app, upload)
    return app.test_client()


def test_c_web_storage_and_delete():
    upload = str(TMP / "uploads")
    client = _app(upload)
    os.environ["CITATION_REPLAY"] = str(REPLAY)
    try:
        with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
            with open(PDF, "rb") as f:
                r = client.post("/run", data={"pdf": (f, "bai_demo.pdf"), "online_lookup": "on"},
                                content_type="multipart/form-data")
            job = r.headers["Location"].rstrip("/").split("/r/")[1]
            t0 = time.time()
            while time.time() - t0 < 600:
                st = client.get(f"/r/{job}/status").get_json()
                if st["status"] in ("done", "error"):
                    break
                time.sleep(0.5)
    finally:
        os.environ.pop("CITATION_REPLAY", None)
    assert att == [] and st["status"] == "done", (att, st)
    d = os.path.join(upload, "unified", job)
    assert sorted(os.listdir(d)) == [unified_web.ANNOTATED_NAME, "result.json", "state.json"], os.listdir(d)
    assert st["steps"]["annotate"]["state"] == "xong", st["steps"]
    pdf = client.get(f"/r/{job}.pdf")
    assert pdf.status_code == 200 and pdf.data[:5] == b"%PDF-" and "attachment" in pdf.headers["Content-Disposition"]
    pdf.close()                                             # Windows: an open file can't be deleted (the next cleanup deletes it)
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)       # 3C: English mode
    for s in ("Download annotated PDF", "Delete this result",
              "The result and the annotated file will be deleted automatically after 24 hours.",
              f'action="/r/{job}/delete"', "13 annotations (10 reference entries, 3 citing sentences)"):
        assert s in html, s
    # 3C: the PDF is viewed right on the page (version 3: pdf.js renders from the xem.pdf route) — served «inline», the same file in the job folder
    assert f'data-pdf="/r/{job}/xem.pdf"' in html and "/static/vendor/pdfjs/" in html
    view = client.get(f"/r/{job}/xem.pdf")
    assert view.status_code == 200 and view.data[:5] == b"%PDF-" and "attachment" not in view.headers.get("Content-Disposition", "")
    view.close()
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)         # 3C: the Vietnamese counterpart
    for s in ("Tải PDF đã tô", "Xóa bài ngay", "Kết quả và bản PDF đã tô tự xóa sau 24 giờ.", f'action="/r/{job}/delete"',
              "13 chỗ tô (10 mục trong danh mục, 3 câu trích trong bài)"):
        assert s in vi, s
    # simulating 24 hours: the annotated file was written 25 hours ago -> the next cleanup deletes it, the JSON remains
    p = os.path.join(d, unified_web.ANNOTATED_NAME)
    assert unified_web.cleanup_expired(upload) == 0 and os.path.isfile(p)
    old = time.time() - 25 * 3600
    os.utime(p, (old, old))
    _app(upload)                                            # "restarting the app" -> cleans up on register
    assert not os.path.isfile(p) and os.path.isfile(os.path.join(d, "result.json"))
    assert client.get(f"/r/{job}.pdf").status_code == 404
    html = client.get(f"/r/{job}?lang=en").get_data(as_text=True)
    assert 'id="no-pdf"' in html and "Download annotated PDF" not in html and "xem.pdf" not in html
    assert client.get(f"/r/{job}/xem.pdf").status_code == 404
    vi = client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
    assert 'id="no-pdf"' in vi and "Tải PDF đã tô" not in vi
    # the delete button: both the PDF (if still there) and the JSON are gone
    with open(p, "wb") as f:
        f.write(b"%PDF-1.4 gia")
    r = client.post(f"/r/{job}/delete")
    assert r.status_code == 302 and not os.path.exists(d), os.listdir(d) if os.path.exists(d) else None
    assert client.get(f"/r/{job}.json").status_code == 404 and client.get(f"/r/{job}.pdf").status_code == 404
    # 3B-7 task 1: result.json older than 24 hours -> the whole job folder is cleaned up; the page reports not found
    with net_guard.block_external(), contextlib.redirect_stdout(io.StringIO()):
        with open(PDF, "rb") as f:
            r = client.post("/run", data={"pdf": (f, "bai_demo.pdf")}, content_type="multipart/form-data")
        job2 = r.headers["Location"].rstrip("/").split("/r/")[1]
        t0 = time.time()
        while client.get(f"/r/{job2}/status").get_json()["status"] not in ("done", "error") and time.time() - t0 < 600:
            time.sleep(0.5)
    d2 = os.path.join(upload, "unified", job2)
    for name in os.listdir(d2):
        os.utime(os.path.join(d2, name), (old, old))
    assert unified_web.cleanup_expired(upload) == 1 and not os.path.exists(d2)
    assert client.get(f"/r/{job2}.json").status_code == 404
    assert client.get(f"/r/{job2}").status_code == 302
    print("c. upload deleted, annotated PDF downloadable, the page has download / delete buttons + the 24-hour line; an "
          "annotated file at 25 hours -> cleaned up (JSON remains); result.json at 25 hours -> the whole job folder gone; "
          "the delete button -> both PDF and JSON gone -- pass")


if __name__ == "__main__":
    test_a_annotations_match_statuses()
    test_b_unlocatable_item_counted()
    test_c_web_storage_and_delete()
    print("ALL PASS")
