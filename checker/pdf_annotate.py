# -*- coding: utf-8 -*-
"""3B-5 task 1: ANNOTATED PDF — highlights directly on a COPY of the submitted file based on verification results
(the "annotate" step of run_unified).

  - Reference-list entries: highlighted by status (Hallucinated red, Not found orange, Suspicious / Needs
    verification yellow, Verified light green; Cannot be checked NOT highlighted), with a popup note: the
    Vietnamese status label, the reason, the closest candidate.
  - The in-text citation sentence for a Hallucinated / Not found entry: highlighted the same color, with the note
    "Cites entry [n] – <status>".
  - Location: pdf_highlight.locate_text_bboxes (pdfplumber, top-left origin coordinates like PyMuPDF; doesn't use
    MuPDF so no lock is needed). An entry/sentence that can't be located -> skipped and COUNTED, without breaking
    the job.
  - Every fitz operation is inside PYMUPDF_LOCK. The original file is never modified (opened read-only, saved to a
    different file).
"""
import re

from pdf_highlight import extract_words_per_page, locate_text_bboxes

# status -> (Vietnamese label, highlight RGB color 0-1 or None = not highlighted). Labels match static/i18n/vi.json (kl.*).
STATUS_STYLE = {
    "HALLUCINATED": ("Bịa", (0.96, 0.36, 0.36)),
    "NOT_FOUND": ("Không tìm thấy", (1.0, 0.65, 0.25)),
    "SUSPICIOUS": ("Nghi vấn", (1.0, 0.9, 0.25)),
    "NEEDS_VERIFICATION": ("Cần xác minh", (1.0, 0.9, 0.25)),
    "VERIFIED": ("Đã xác minh", (0.72, 0.93, 0.72)),
    "UNVERIFIABLE": ("Không kiểm được", None),
}
SENTENCE_STATUSES = ("HALLUCINATED", "NOT_FOUND")       # only these two statuses get the in-text citation sentence highlighted too
AI_COLOR = (0.74, 0.55, 0.98)                            # 3B-6: purple — AI-flagged sentences (kept distinct from citation colors)
ANNOT_TITLE = "Kiểm tra trích dẫn"
REF_WINDOW = 10                                          # a longer-than-default search window: entries with the same leading author look alike
SENT_WINDOW = 8
IN_TEXT_KINDS = ("matched", "matched_raw")             # 3F round 2: the in-text citations whose sentence is located
_LEAD = re.compile(r"^\s*(?:[-*•]\s+|\[\d+\]\s*|\d{1,3}\.\s+)")
_MD = re.compile(r"[*_`#]+")


def status_label(status):
    return STATUS_STYLE.get(status, (status, None))[0]


def _clean(text):
    return re.sub(r"\s+", " ", _MD.sub("", _LEAD.sub("", text or ""))).strip()


def _boxes(found, kind):
    return [{"page": b["page"], "bbox": [round(b["x0"], 1), round(b["top"], 1), round(b["x1"], 1), round(b["bottom"], 1)],
             "kind": kind} for b in found]


def _ref_note(n, c):
    bm = c.get("best_match")
    cand = (f"«{bm['title']}» — {bm['source']}" if bm and bm.get("title") else "không có")
    return f"[{n}] {status_label(c['status'])}\nLý do: {c.get('reason') or '—'}\nỨng viên gần nhất: {cand}"


def locate(pdf_path, citations, in_text=None):
    """Fills in citations[i]['pdf_boxes'] (page 1-based, bbox [x0, y0, x1, y1] in PDF points, kind reference|sentence).
    3F round 2: `in_text` (the in_text block's citations) -> fills the pdf_boxes of each MATCHED in-text citation
    (matched / matched_raw; kind «sentence»), for the result page only: no highlight job, not counted.
    -> a list of highlight jobs [{page, rects, color, note, kind, n}] + counts."""
    pages = extract_words_per_page(str(pdf_path))
    marks, stats = [], {"refs_annotated": 0, "sentences_annotated": 0, "refs_not_located": 0, "sentences_not_located": 0}
    ref_pages = []
    for n, c in enumerate(citations, 1):
        found = locate_text_bboxes(pages, _clean(c.get("raw")), window_words=REF_WINDOW,
                                   trim_to_length=True) if c.get("raw") else []
        c["pdf_boxes"] = _boxes(found, "reference")
        if not found:
            stats["refs_not_located"] += 1
            continue
        ref_pages.append(found[0]["page"])
        label, color = STATUS_STYLE.get(c.get("status"), (c.get("status"), None))
        if color:
            marks.append({"n": n, "kind": "reference", "boxes": c["pdf_boxes"], "color": color, "note": _ref_note(n, c)})
            stats["refs_annotated"] += 1
    # in-text citation sentences in the body: only search on the pages BEFORE (and including the page that opens) the reference list
    body_pages = [p for p in pages if not ref_pages or p["page"] <= min(ref_pages)]
    for n, c in enumerate(citations, 1):
        if c.get("status") not in SENTENCE_STATUSES or not c.get("context_sentence"):
            continue
        found = locate_text_bboxes(body_pages, _clean(c["context_sentence"]), window_words=SENT_WINDOW,
                                   trim_to_length=True)
        if not found:
            stats["sentences_not_located"] += 1
            continue
        boxes = _boxes(found, "sentence")
        c["pdf_boxes"] = c["pdf_boxes"] + boxes
        marks.append({"n": n, "kind": "sentence", "boxes": boxes, "color": STATUS_STYLE[c["status"]][1],
                      "note": f"Trích dẫn tới mục [{n}] – {status_label(c['status'])}"})
        stats["sentences_annotated"] += 1
    found_of = {}                                        # one search per distinct sentence
    for it in in_text or []:
        if it.get("kind") not in IN_TEXT_KINDS or not it.get("sentence"):
            it["pdf_boxes"] = []
            continue
        s = _clean(it["sentence"])
        if s not in found_of:
            found_of[s] = _boxes(locate_text_bboxes(body_pages, s, window_words=SENT_WINDOW, trim_to_length=True),
                                 "sentence")
        it["pdf_boxes"] = [dict(b) for b in found_of[s]]
    return marks, stats


def ai_marks(items):
    """3B-6: AI-flagged sentences (ai_comment.items, already has pdf_boxes) -> purple highlight jobs, with the note
    "AI comment: <reason>"."""
    return [{"n": i, "kind": "ai", "boxes": it["pdf_boxes"], "color": AI_COLOR,
             "note": f"Nhận xét AI: {it.get('reason_vi') or 'câu có thể thiếu nguồn'}"}   # 3B-7: the issue type isn't recorded
            for i, it in enumerate(items or [], 1) if it.get("pdf_boxes")]


def write_annotated(pdf_path, out_path, marks):
    """Highlights `marks` onto a COPY of pdf_path, saves to out_path. -> number of annotations added."""
    import fitz
    from pymupdf_lock import PYMUPDF_LOCK
    n_annots = 0
    with PYMUPDF_LOCK:
        doc = fitz.open(str(pdf_path))
        try:
            for m in marks:
                by_page = {}
                for b in m["boxes"]:
                    by_page.setdefault(b["page"], []).append(fitz.Rect(*b["bbox"]))
                for pno, rects in sorted(by_page.items()):
                    page = doc[pno - 1]
                    annot = page.add_highlight_annot(rects)
                    annot.set_colors(stroke=m["color"])
                    annot.set_info(title=ANNOT_TITLE, content=m["note"], subject=m["kind"])
                    annot.update()
                    r = rects[0]
                    annot.set_popup(fitz.Rect(r.x1 + 4, r.y0, min(r.x1 + 224, page.rect.x1), r.y0 + 120))
                    n_annots += 1
            doc.save(str(out_path), garbage=1, deflate=True)
        finally:
            doc.close()
    return n_annots
