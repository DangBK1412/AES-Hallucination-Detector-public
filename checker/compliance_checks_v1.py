# -*- coding: utf-8 -*-
"""
The first batch of compliance clauses (10 clauses) -- REAL check functions.

HISTORY:
  1st feedback round (2026-09-23): the first version.
  2nd feedback round (2026-09-24): (1) FMT-FONT-01 only applies to the "body" group, after span classification
    (checker/span_classifier.py); (2) TABFIG-MENTION-01 fixed a regex that wrongly split "Figure 10" into id "1.0";
    (3) the RELIABILITY PRINCIPLE: any conclusion below "high" confidence returns "unverifiable" with a reason,
    never "fail" -- applied across all 10 clauses (see each function).

EVERY FUNCTION RETURNS list[dict], each dict one finding:
    {"clause_id", "sub" (optional), "status": "pass"|"fail"|"unverifiable" (đạt|không đạt|không kiểm được),
     "message", "evidence"}

THE 3-STATE PRINCIPLE (applies to every function):
  "fail" (không đạt)          ONLY when a DEFINITE violation is found.
  "pass" (đạt)                ONLY when compliance is PROVEN (not just "no violation seen").
  "unverifiable" (không kiểm được)  every other case -- with the reason given in message.

EVERY PROJECT-SPECIFIC THRESHOLD is declared in the constants block below (PROJECT_*),
not scattered through the functions.

HOW TO RUN (on all 3 theses, prints a results table):
    python checker/compliance_checks_v1.py
"""
import contextlib
import contextvars
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
import unicodedata
from pathlib import Path

import fitz

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from checker.citation_presence_check import APA_CITATION_PATTERN, LEGAL_DOC_PATTERN
from checker.span_classifier import classify_document, text_of
from citation_extractor import parse_references

from pymupdf_lock import PYMUPDF_LOCK, pymupdf_session   # the ONE lock for every PyMuPDF access from the web layer (see pymupdf_lock.py)

PASS, FAIL, UNK, NA = "đạt", "không đạt", "không kiểm được", "không áp dụng"
# NA  = the clause has NO matching object to check (e.g. the reference list has no books -> the book-formatting rule doesn't apply).
# UNK = the clause DOES apply but the tool can't determine the outcome (a borderline case; the reference list couldn't be split into entries).
CM = 28.3465

# ---- Values TAKEN FROM THE REGULATION (docs/huong_dan_extracted_text.txt line 26) ----
MARGIN_SPEC = {"left": 3.5, "right": 2.0, "top": 3.5, "bottom": 3.0}
FONT_SPEC_SIZE = 13.0

# ---- TOLERANCE: derived from measured data, never picked arbitrarily (3rd feedback round, task 1) ----
# Principle: measured noise (a) < tolerance (c) < 1/2 the smallest real difference that must be caught (b). If
# (a) >= (b), the clause returns "unverifiable" -- tolerance is never set wide enough to let it slip through. The
# full table (with data sources) is in eval/compliance_registry_2026-09-23.json under "tolerance_policy" and in
# eval/tolerance_policy_2026-09-24.md.
TOLERANCE_POLICY = {
    "FMT-FONT-01": dict(
        quantity="cỡ chữ thân bài", unit="% của 13pt", tol=0.02,
        noise="0.31% (P2P đo 12.96pt) đến 0.77% (WPS đo 12.9pt); 3 luận văn Word: 13.0pt", noise_max=0.0077,
        min_diff="12pt so với 13pt = 7.7%", min_diff_value=0.077,
        rationale="±2% (0.26pt): rộng hơn nhiễu lớn nhất 2.6 lần, hẹp hơn nửa (3.85%) khác biệt 12pt/13pt."),
    "FMT-MARGIN-01": dict(
        quantity="lề trái/trên/phải", unit="cm", tol=0.15,
        noise="trái/trên ≤0.04cm (3 luận văn Word), phải ≤0.12cm (mép phải không đều), WPS ≤0.06cm", noise_max=0.12,
        min_diff="0.5cm (vd lề 3.0 thay vì 3.5)", min_diff_value=0.5,
        rationale="±0.15cm: rộng hơn nhiễu 0.12cm, hẹp hơn nửa (0.25cm) khác biệt 0.5cm. Lề dưới vẫn '?' vì lý do khác "
                  "(chỉ trang đầy mới lộ lề dưới; sai số phương pháp ~0.7cm > dung sai), không phải do dung sai."),
    "FMT-LINESPACING-01": dict(
        quantity="khoảng cách baseline cùng đoạn", unit="pt", tol=0.45,
        noise="độ tản trong bài p10-p90 ≤0.14pt (bai_B), MAD ≤0.01pt; giữa 4 nguồn 22.42-22.44pt (0.02pt)", noise_max=0.14,
        min_diff="dãn 1.4 thay vì 1.5 lần = 1.495pt", min_diff_value=1.495,
        rationale="±0.45pt: rộng hơn nhiễu 0.14pt gần 3.2 lần, hẹp hơn nửa (0.75pt) khác biệt 1.4 vs 1.5."),
    "FMT-INDENT-01": dict(
        quantity="độ lùi dòng đầu đoạn", unit="pt", tol=2.0,
        noise="0pt: cả 3 luận văn + WPS đo đúng 36.0pt (MAD 0)", noise_max=0.0,
        min_diff="lùi 1cm (28.35pt) thay vì 1 tab (36pt) = 7.65pt", min_diff_value=7.65,
        rationale="±2pt: nhiễu đo bằng 0; hẹp hơn nửa (3.8pt) khác biệt 1cm vs 1 tab."),
    "FMT-PAGESIZE-01": dict(
        quantity="chiều rộng/cao trang", unit="pt", tol=2.0,
        noise="baocao2 596×842 so với A4 595.28×841.89 lệch 0.73pt; bai_B/P2P/WPS lệch ≤0.05pt", noise_max=0.73,
        min_diff="Letter 612×792 lệch 16.7pt chiều rộng (và 49.9pt chiều cao)", min_diff_value=16.7,
        rationale="±2pt: rộng hơn nhiễu 0.73pt gần 3 lần, hẹp hơn nửa (8.35pt) khác biệt A4/Letter."),
    "TABFIG-CAPTION-POS-01": dict(
        quantity="khe hở giữa caption và bảng/hình", unit="pt", tol=2.0,
        noise="không đo thấy chồng lấn nào trên 235 cặp caption-đối tượng (khe hở nhỏ nhất 0.68pt); làm tròn bbox ≤1pt", noise_max=1.0,
        min_diff="caption ở phía đối diện: khoảng cách ≥ chiều cao dòng caption ≈14pt", min_diff_value=14.0,
        rationale="cho phép chồng lấn ≤2pt khi xác định phía; hẹp hơn nửa (7pt) khác biệt phía trên/dưới."),
}
for _k, _p in TOLERANCE_POLICY.items():  # (d): noise >= the real difference -> the tolerance must not be set that wide
    assert _p["noise_max"] * (1 if _p["unit"] != "% của 13pt" else 1) < _p["min_diff_value"], f"{_k}: noise >= smallest difference"
    assert _p["tol"] < _p["min_diff_value"] / 2, f"{_k}: tolerance is not less than half the smallest difference"
    assert _p["noise_max"] < _p["tol"], f"{_k}: tolerance is not wider than the observed noise"
FONT_TOL_REL = TOLERANCE_POLICY["FMT-FONT-01"]["tol"]
MARGIN_TOL_CM = TOLERANCE_POLICY["FMT-MARGIN-01"]["tol"]
LINE_PITCH_TOL_PT = TOLERANCE_POLICY["FMT-LINESPACING-01"]["tol"]
INDENT_TOL_PT = TOLERANCE_POLICY["FMT-INDENT-01"]["tol"]
CAPTION_OVERLAP_TOL_PT = TOLERANCE_POLICY["TABFIG-CAPTION-POS-01"]["tol"]
PAGE_SIZE_TOL_PT = TOLERANCE_POLICY["FMT-PAGESIZE-01"]["tol"]
A4_PT = (595.276, 841.89)   # 210 x 297 mm
# A MEASURED typography constant (eval/typography_constants_2026-09-24.json): 3 Word theses + WPS converge on it.
TNR_SINGLE_LINE_RATIO = 1.1499   # a single TNR 13pt line = 14.949pt (the single-line cap, found on baocao2)
# A FIXED calibration point for TNR_SINGLE_LINE_RATIO (NOT a rubric parameter -- this is a FACT about how the
# constant above was measured, it doesn't change per rubric). Round 33, task 2: check_line_spacing COMPARES the
# current FONT_SPEC_SIZE/FONT_NAME (from the rubric) against these 2 values -- if they differ, it returns
# "unverifiable", NEVER uses a constant measured for a different font/size to conclude pass/fail.
TNR_CALIBRATED_FONT = "Times New Roman"
TNR_CALIBRATED_SIZE = 13.0
FONT_NAME = "Times New Roman"    # overridden from check_font.font_name (QĐ 2020 default) -- NOT YET used to
                                  # recognize the font (_is_times_13 still hard-codes "timesnewroman"), ONLY used as
                                  # a declared value to compare against TNR_CALIBRATED_FONT in check_line_spacing
                                  # (task 2's scope, see NOTES).
LINE_SPACING_MULTIPLE = 1.5
FIRST_LINE_INDENT_PT = 36.0      # Word's default 1 tab (0.5 inch); baocao2/bai_B/P2P/WPS are all 36.0

# ---- PROJECT-SPECIFIC thresholds (not in the regulation, not a measurement tolerance) ----
PROJECT_MIN_BODY_CHARS = 500           # below this, the body text is treated as not extractable
PROJECT_MARGIN_MIN_BODY_LINES = 3      # a page with fewer than 3 body-text lines isn't used to measure the margin
PROJECT_JUSTIFY_EDGE_PT = 1.5          # a line "touches the right margin" if its distance to the right edge is <= 1.5pt
PROJECT_JUSTIFY_MIN_FRACTION = 0.5     # >=50% of long lines touching the right margin => the text is justified on both sides
PROJECT_PAGENUM_BAND = 0.12            # the top/bottom 12% band of the page searched for a page number
PROJECT_PAGENUM_MIN_COVERAGE = 0.3     # >=30% of pages having a page number counts as "numbered"
PROJECT_PAGENUM_CENTER_TOL = 0.15      # |x_center/width - 0.5| < 0.15 => centered
PROJECT_PAGENUM_MIN_CENTERED = 0.7     # >=70% of the found page numbers must be centered
ACRONYM_THRESHOLD = 5                  # "too many abbreviations" -- ABBR-LIST-01
PROJECT_ACRONYM_NOISE_FACTOR = 2       # the heuristic count must be >= 2x the threshold to be treated as definitely over it

CONTENT_TEXT_CATEGORIES = {"body", "heading", "caption", "table", "figure_text"}

_CLASSIFY_CACHE = {}


def _classified(doc):
    # Keep a STRONG REFERENCE to doc in the cache so id(doc) can't be reused by a different doc while this one is
    # still cached (a 3rd-feedback-round bug: a fixture's content_page_count() left a cache entry, and a later doc
    # that reused the same id wrongly picked up the previous doc's result -- causing flaky results between runs).
    # Compares the actual OBJECT, not just the id.
    key = id(doc)
    hit = _CLASSIFY_CACHE.get(key)
    if hit is None or hit[0] is not doc:
        hit = (doc, classify_document(doc))
        _CLASSIFY_CACHE[key] = hit
    return hit[1]


def _raw_text(doc):
    return "\n".join(page.get_text("text") for page in doc)


def _f(clause_id, status, message, evidence=None, sub=None, blocked_by=None):
    d = {"clause_id": clause_id, "status": status, "message": message, "evidence": evidence or []}
    if sub:
        d["sub"] = sub
    if blocked_by:
        d["blocked_by"] = blocked_by
    return d


def _no_content_start(clause_id, sub=None):
    return _f(clause_id, UNK, "Không xác định được trang bắt đầu nội dung (CHƯƠNG 1/CHAPTER 1) nên không tách "
                               "được thân bài khỏi bìa/mục lục.", sub=sub)


# =============================================================================
# FMT-FONT-01
# =============================================================================
# The old version (round 12) had NO % threshold at all: returned "pass" if the MOST COMMON font contained
# "times" and the MOST COMMON size was 13 (a majority rule, undeclared). P2P's 80.6% was the share of just the
# REGULAR-weight glyph "TimesNewRomanPSMT" -- bold/italic Times was counted as "wrong font". This version: only
# applies to the "body" group, requires 100%.
def _is_times_13(span):
    return ("timesnewroman" in span["font"].lower().replace(" ", "").replace("-", "")
            and abs(span["size"] - FONT_SPEC_SIZE) <= FONT_SPEC_SIZE * FONT_TOL_REL)


def check_font(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("FMT-FONT-01")]
    body = [s for s in spans if s["category"] == "body"]
    n_body = sum(len(s["text"]) for s in body)
    if n_body < PROJECT_MIN_BODY_CHARS:
        return [_f("FMT-FONT-01", UNK, f"Chỉ phân loại được {n_body} ký tự thân bài (< {PROJECT_MIN_BODY_CHARS}) "
                                        f"— không đủ tin cậy.")]
    bad = [s for s in body if not _is_times_13(s)]
    n_bad = sum(len(s["text"]) for s in bad)
    excluded = Counter()
    for s in spans:
        if s["category"] != "body":
            excluded[s["category"]] += len(s["text"])
    clusters, examples = Counter(), {}
    for s in bad:
        k = (s["font"], s["size"])
        clusters[k] += len(s["text"])
        examples.setdefault(k, f"tr.{s['page']}: {s['line_text'][:60]!r}")
    sizes = sorted(s["size"] for s in body for _ in range(1))
    size_msg = (f"cỡ chữ thân bài {sizes[0]:.2f}–{sizes[-1]:.2f}pt (trung vị {statistics.median(sizes):.2f}), chuẩn "
                f"{FONT_SPEC_SIZE:g}pt, dung sai ±{100 * FONT_TOL_REL:g}% (±{FONT_SPEC_SIZE * FONT_TOL_REL:.2f}pt). ")
    return [_f(
        "FMT-FONT-01", PASS if n_bad == 0 else FAIL,
        size_msg + f"Thân bài {n_body} ký tự: {n_body - n_bad} ({100 * (n_body - n_bad) / n_body:.2f}%) Times New Roman 13pt, "
        f"{n_bad} ký tự sai. Loại khỏi mẫu số: " + ", ".join(f"{k}={v}" for k, v in excluded.most_common()) + ".",
        [f"{v} ký tự {k[0]} {k[1]}pt — {examples[k]}" for k, v in clusters.most_common(10)],
    )]


# =============================================================================
# FMT-MARGIN-01
# =============================================================================
# Reliability is UNEVEN across the 4 edges:
#  - Text ENCROACHING on the margin (measured margin < required - tolerance): a DEFINITE violation on any edge.
#  - Left/top: every page starts at the margin -> a measured margin larger than required is also a definite violation.
#  - Right: only definite when the text is justified on both sides (lines end flush at the same edge); left-aligned
#    text (ragged right) can measure a larger right margin than the real one -> "unverifiable".
#  - Bottom: a short page (end of chapter, a figure pushed to the next page) makes the measured bottom margin larger
#    than the real one; even a "full" page typically ends about a line short of the margin
#    (~0.7-0.8cm at 1.5 line spacing) > tolerance -> can NEVER prove "pass", only prove "encroaching".
def check_margins(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("FMT-MARGIN-01")]
    by_page = {}
    for s in spans:
        if s["category"] in CONTENT_TEXT_CATEGORIES | {"code", "bullet_glyph"}:
            by_page.setdefault(s["page"], []).append(s)
    # Only a page with >= PROJECT_MARGIN_MIN_BODY_LINES lines of body text "votes" on
    # the margin: a page with just a screenshot + a centered caption (P2P has 19/37
    # pages like this) measures a left margin of ~6cm, dragging the median to 3.82cm
    # even though the real margin is 3.5cm.
    body_lines = Counter()
    for s in spans:
        if s["category"] == "body":
            body_lines[(s["page"], s["line_id"])] += 1
    lines_per_page = Counter(p for p, _ in body_lines)
    by_page = {p: ss for p, ss in by_page.items() if lines_per_page[p] >= PROJECT_MARGIN_MIN_BODY_LINES}
    if not by_page:
        return [_f("FMT-MARGIN-01", UNK, f"Không có trang nào có ≥{PROJECT_MARGIN_MIN_BODY_LINES} dòng thân bài để đo lề.")]
    left, right, top, bottom = [], [], [], []
    long_line_edges, page_max_x1 = [], {}
    for p, ss in by_page.items():
        page = doc[p - 1]
        x0 = min(s["bbox"][0] for s in ss); x1 = max(s["bbox"][2] for s in ss)
        y0 = min(s["bbox"][1] for s in ss); y1 = max(s["bbox"][3] for s in ss)
        left.append(x0); right.append(page.rect.width - x1)
        top.append(y0); bottom.append(page.rect.height - y1)
        page_max_x1[p] = x1
        lines = {}
        for s in ss:
            if s["category"] == "body":
                lines.setdefault(s["line_id"], []).append(s)
        for group in lines.values():
            if len(group[0]["line_text"]) >= 60:
                long_line_edges.append((p, max(s["bbox"][2] for s in group)))
    justified_frac = (sum(1 for p, e in long_line_edges if page_max_x1[p] - e <= PROJECT_JUSTIFY_EDGE_PT)
                      / len(long_line_edges)) if long_line_edges else 0.0
    is_justified = justified_frac >= PROJECT_JUSTIFY_MIN_FRACTION

    m = {"left": statistics.median(left) / CM, "top": statistics.median(top) / CM,
         "right": statistics.median(right) / CM,
         "bottom": sorted(bottom)[max(0, int(len(bottom) * 0.05))] / CM}  # trang "day" nhat
    tol = MARGIN_TOL_CM
    verdict, reason = {}, {}
    for side, v in m.items():
        spec = MARGIN_SPEC[side]
        if v < spec - tol:
            verdict[side], reason[side] = FAIL, f"lấn lề ({v:.2f} < {spec})"
        elif side in ("left", "top"):
            verdict[side] = PASS if v <= spec + tol else FAIL
            reason[side] = f"{v:.2f}cm" + ("" if verdict[side] == PASS else f" > {spec}")
        elif side == "right":
            if v <= spec + tol:
                verdict[side], reason[side] = PASS, f"{v:.2f}cm"
            elif is_justified:
                verdict[side], reason[side] = FAIL, f"{v:.2f}cm > {spec} (văn bản căn đều, mép phải xác định)"
            else:
                verdict[side], reason[side] = UNK, (f"{v:.2f}cm > {spec} nhưng văn bản không căn đều 2 bên "
                                                    f"({100 * justified_frac:.0f}% dòng dài chạm mép) — không tách được "
                                                    f"lề thật khỏi khoảng trống cuối dòng")
        else:  # bottom
            verdict[side], reason[side] = UNK, (f"trang đầy nhất cách đáy {v:.2f}cm — không lấn lề, nhưng trang cuối "
                                                f"chương/trang bị hình đẩy làm lề dưới đo được lớn hơn lề thật, và "
                                                f"trang đầy cũng chỉ kết thúc trong khoảng 1 dòng (~0.7cm > dung sai "
                                                f"{tol}cm) trước lề — không chứng minh được lề dưới đúng {spec}cm")
    if FAIL in verdict.values():
        status = FAIL
    elif UNK in verdict.values():
        status = UNK
    else:
        status = PASS
    names = {"left": "trái", "right": "phải", "top": "trên", "bottom": "dưới"}
    msg = "; ".join(f"{names[s]} [{verdict[s]}]: {reason[s]}" for s in ("left", "right", "top", "bottom"))
    return [_f("FMT-MARGIN-01", status, msg + f". Quy định {MARGIN_SPEC}cm, dung sai ±{MARGIN_TOL_CM}cm.",
               [f"{k}={v:.3f}cm" for k, v in m.items()] + [f"justified_frac={justified_frac:.2f}"])]


# =============================================================================
# FMT-PAGENUM-01
# =============================================================================
def check_page_number(doc):
    n_top = n_bottom = n_top_centered = 0
    examples_top, examples_bottom = [], []
    total_chars = 0
    for i, page in enumerate(doc):
        r = page.rect
        found_top = found_bottom = False
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                text = "".join(s["text"] for s in l["spans"]).strip()
                total_chars += len(text)
                if not text or not re.fullmatch(r"\d{1,4}", text):
                    continue
                y0, y1 = l["bbox"][1], l["bbox"][3]
                rel_x = (l["bbox"][0] + l["bbox"][2]) / 2 / r.width
                if y0 < r.height * PROJECT_PAGENUM_BAND:
                    found_top = True
                    if abs(rel_x - 0.5) < PROJECT_PAGENUM_CENTER_TOL:
                        n_top_centered += 1
                    elif len(examples_top) < 3:
                        examples_top.append((i + 1, text, round(rel_x, 2)))
                elif y1 > r.height * (1 - PROJECT_PAGENUM_BAND):
                    found_bottom = True
                    if len(examples_bottom) < 3:
                        examples_bottom.append((i + 1, text, round(rel_x, 2)))
        n_top += found_top
        n_bottom += found_bottom
    n_pages = len(doc)
    ev = [f"top={n_top}/{n_pages}", f"bottom={n_bottom}/{n_pages}", f"top_centered={n_top_centered}"]
    if total_chars < 200 * max(1, n_pages // 10):
        return [_f("FMT-PAGENUM-01", UNK, "PDF gần như không có text layer — số trang có thể là ảnh, không đo được.", ev)]
    cov_top, cov_bottom = n_top / n_pages, n_bottom / n_pages
    if cov_top < PROJECT_PAGENUM_MIN_COVERAGE and cov_bottom < PROJECT_PAGENUM_MIN_COVERAGE:
        return [_f("FMT-PAGENUM-01", FAIL, f"Không đánh số trang: chỉ {n_top}/{n_pages} trang có số ở vùng trên, "
                                            f"{n_bottom}/{n_pages} ở vùng dưới (text layer thật, không phải bản scan).", ev)]
    if cov_bottom > cov_top:
        return [_f("FMT-PAGENUM-01", FAIL, f"Có số trang nhưng đặt SAI CHỖ: ở vùng dưới {n_bottom}/{n_pages} trang, "
                                            f"quy định là giữa, phía trên. VD: {examples_bottom}", ev)]
    if n_top_centered / max(1, n_top) >= PROJECT_PAGENUM_MIN_CENTERED:
        return [_f("FMT-PAGENUM-01", PASS, f"Số trang ở giữa, phía trên: {n_top_centered}/{n_top} trang có số được "
                                            f"căn giữa ({n_top}/{n_pages} trang có số).", ev)]
    return [_f("FMT-PAGENUM-01", FAIL, f"Số trang ở phía trên nhưng không căn giữa: chỉ {n_top_centered}/{n_top} "
                                        f"trang căn giữa. VD lệch: {examples_top}", ev)]


# =============================================================================
# The reference list -- extraction + format classification (shared
# by CITE-DUTY-01's two-way cross-check and REFLIST-APA-STYLE-01)
# =============================================================================
_REF_SUBHEADS = {"english", "vietnamese", "tiếng việt", "tiếng anh", "tiếng nước ngoài",
                 "văn bản quy phạm pháp luật", "tài liệu tham khảo", "references"}
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
# APA: "Author. (Year)." or "(Year, Month)." / "(Year, Month Day)." right after the author block
APA_ENTRY_SIGNAL = re.compile(
    r"^[^()]{1,200}?\((?:19|20)\d{2}[a-z]?(?:,\s*[A-Za-zÀ-ỹ]+(?:\s+\d{1,2})?)?\)\s*\."
)
# IEEE: author with an abbreviated first name ("P. Lewis"), a title in quotation marks ending
# with a comma inside the quotes, or an "[Online]" label.
_IEEE_SIGNALS = [
    re.compile(r"^(?:[A-ZÀ-Ỹ]\.[\s-]*){1,3}[A-ZÀ-Ỹ][a-zà-ỹ]"),
    re.compile(r"[\"“][^\"”]{3,},[\"”]"),
    re.compile(r"\[Online\]", re.IGNORECASE),
]


def classify_reference_style(raw):
    if APA_ENTRY_SIGNAL.match(raw.strip()):
        return "apa"
    if any(p.search(raw) for p in _IEEE_SIGNALS):
        return "ieee"
    return "none"


# An APA "entry marker": "(Year)." / "(Year, Month)." / "(Month Year)." -- a valid single entry has EXACTLY ONE
# marker. Originally used "count of distinct years >= 2", but eval/test_reflist_style.py caught 3 VALID APA
# examples, straight from the regulation itself, being wrongly flagged as merged (an access date "Retrieved March
# 21, 2011", a year inside a title "(1992-1996)") -- switched to counting markers instead.
_ENTRY_HEADER = re.compile(r"\((?:[A-Za-zÀ-ỹ]+\s+)?(?:19|20)\d{2}[a-z]?(?:,\s*[^()]{1,20})?\)\s*\.")


def _is_merged(raw):
    """An 'entry' with >= 2 "(Year)." markers -> suspected to be several entries merged into one (already seen on
    bai_B: parse_references() merged 4 entries into 1: "(2010).", "(October 2015).", "(2021).", "(2020)."""
    return len(_ENTRY_HEADER.findall(raw)) >= 2 or raw.count("[Online]") >= 2


# 1.2.0: the reference list of the SOURCE checker (checker/one_step_check.references), set by a caller that has one
# (one_step_check.run_check, i.e. the rubric part of the result page and /check): every reference-list clause then
# counts the same entries as the source part of the page. Not set (the /compliance flow) -> the split below, unchanged.
_SHARED_ENTRIES = contextvars.ContextVar("shared_reference_entries", default=None)


@contextlib.contextmanager
def shared_reference_entries(entries):
    """Within the block, reference_entries() returns `entries` (raw entry texts) when the document has a reference-list
    heading. An empty list -> no effect."""
    token = _SHARED_ENTRIES.set(list(entries) or None)
    try:
        yield
    finally:
        _SHARED_ENTRIES.reset(token)


def reference_entries(doc):
    """Returns (entries, method, has_section). method = 'parse_references' | 'source_checker' (1.2.0, the list given
    with shared_reference_entries) | 'line_fallback' | None. The fallback is used when parse_references() couldn't
    split out any entry but the REFERENCES section STILL EXISTS (e.g. P2P: a bare list of titles, following no
    particular format)."""
    spans, meta = _classified(doc)
    if meta["back_matter"] is None:
        # No REFERENCES/DANH MUC TAI LIEU THAM KHAO heading line: parse_references() would scan the WHOLE document
        # text and return in-sentence citations as "entries" (a no_reference_list fixture caught this) -- that
        # result isn't trusted.
        return [], None, False
    # strip page-number-only lines (e.g. a "7" at the start of the next page) from the text before splitting entries
    # -- otherwise the page number sticks to the end of the previous page's last entry ("... Science Press. 7") and breaks a required field
    shared = _SHARED_ENTRIES.get()
    refs = ([{"raw": e} for e in shared] if shared
            else parse_references(re.sub(r"(?m)^[ \t]*\d{1,4}[ \t]*\n", "", _raw_text(doc))))
    back_text = text_of(spans, {"back_matter"})
    lines = [l.strip() for l in back_text.split("\n")]
    if refs:
        entries = [r.get("raw", "") for r in refs]
        # parse_references() SKIPS a legal-document reference entry (section 2.6.1: "Law ... (Law
        # No. 68/2014/QH13) dated ...") -- it isn't in the "Author (Year)" form. Added back
        # from the reference-list text so the two-way cross-check can see them (found by
        # a seeded-error fixture: a compliant base was wrongly reported as "an entry not cited").
        have = {m.group() for e in entries for m in LEGAL_DOC_PATTERN.finditer(e)}
        for l in lines:
            m = LEGAL_DOC_PATTERN.search(l)
            if m and m.group() not in have:
                entries.append(l)
                have.add(m.group())
        return entries, ("source_checker" if shared else "parse_references"), True
    if not lines or meta["back_matter"] is None:
        return [], None, False
    entries = []
    for l in lines[1:]:  # line 0 is the REFERENCES heading
        if not l or l.lower() in _REF_SUBHEADS or re.fullmatch(r"\d{1,4}", l):
            continue
        if entries and entries[-1].endswith(("-", "/")):
            entries[-1] += l
        else:
            entries.append(l)
    return entries, "line_fallback", True


# =============================================================================
# CITE-DUTY-01 -- (a) has in-body citations, (b) two-way cross-check against the reference list
# =============================================================================
_IEEE_MARK = re.compile(r"\[(\d{1,3})(?:\s*[-,–]\s*(\d{1,3}))*\]")


# 3F round 1: why a citation is not matched, in CITE-DUTY-01's evidence (checker/in_text_citations reasons)
_XREF_REASON = {"not_in_list": "không có mục nào gần", "year_differs": "lệch năm với mục",
                "surname_differs": "lệch chính tả họ với mục", "year_letter_differs": "lệch chữ sau năm với mục",
                "ambiguous_year_letter": "không rõ mục nào, thiếu chữ sau năm",
                "authors_differ": "lệch tác giả với mục",
                "ambiguous_same_author_year": "không rõ mục nào, cùng tác giả đầu và năm",
                "number_out_of_range": "số vượt số mục", "no_entry_with_number": "không có mục mang số này",
                "cited_by_title": "trích bằng tên tài liệu thay vì tác giả, mục"}


def check_intext_citation_and_xref(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("CITE-DUTY-01", "presence"), _no_content_start("CITE-DUTY-01", "xref")]
    body_text = text_of(spans, {"body", "heading", "caption", "table"})  # does NOT include code/figures/cover/reference list
    # Collapse every run of whitespace (including line breaks) to a single space: a line break
    # landing IN THE MIDDLE of "và cộng sự" ("and colleagues") made the regex miss "Tran và\ncộng sự (2019)"
    # (a seeded-error fixture caught this on the base version) -- the line-break position is essentially
    # random, depending on line width, so real theses hit this too.
    body_text = re.sub(r"\s+", " ", body_text)
    entries, method, has_section = reference_entries(doc)
    apa = [m.group() for m in APA_CITATION_PATTERN.finditer(body_text)]
    legal = LEGAL_DOC_PATTERN.findall(body_text)
    # [n] is only an IEEE citation if it points to a REAL entry in the list (1..N) --
    # excludes "[137]" from a SQL error log in P2P (P2P's list only has 5 entries).
    ieee_valid, ieee_rejected = [], []
    for m in _IEEE_MARK.finditer(body_text):
        nums = [int(x) for x in re.findall(r"\d+", m.group())]
        (ieee_valid if entries and all(1 <= n <= len(entries) for n in nums) else ieee_rejected).append(m.group())
    n_cit = len(apa) + len(ieee_valid) + len(legal)
    ev_presence = (apa + ieee_valid + legal)[:10] + [f"loại (không trỏ vào mục TLTK nào): {x}" for x in ieee_rejected[:5]]

    if n_cit == 0 and entries:
        presence = _f("CITE-DUTY-01", FAIL, f"0 trích dẫn trong thân bài (APA=0, IEEE hợp lệ=0, văn bản pháp luật=0) "
                                            f"trong khi Danh mục tham khảo có {len(entries)} mục — các nguồn được liệt kê "
                                            f"nhưng không được trích ở bất kỳ đâu.", ev_presence, "presence")
    elif n_cit == 0:
        presence = _f("CITE-DUTY-01", UNK, "0 trích dẫn và không trích xuất được Danh mục tham khảo — không xác định "
                                           "được bài có dùng nguồn ngoài hay không.", ev_presence, "presence")
    else:
        presence = _f("CITE-DUTY-01", UNK, f"{n_cit} trích dẫn trong thân bài (APA={len(apa)}, IEEE={len(ieee_valid)}, "
                                           f"văn bản pháp luật={len(legal)}). Có trích dẫn không chứng minh MỌI ý của "
                                           f"người khác đều đã được trích — cần người chấm.", ev_presence, "presence")

    # --- (b) doi chieu 2 chieu ---
    if not entries:
        xref = _f("CITE-DUTY-01", UNK, "Không trích xuất được Danh mục tham khảo để đối chiếu.", sub="xref")
        return [presence, xref]
    clean = [(i, e) for i, e in enumerate(entries) if not _is_merged(e)]
    merged = [e for e in entries if _is_merged(e)]
    # 3F round 1: the shared matcher (checker/in_text_citations), the same one as the cited flag and the citing sentence of
    # the citation part: accent-folded surnames, year letters kept, ranges [3-5] = 3, 4, 5, a number [n] -> the entry
    # PRINTED n. A merged entry is still matched against (its first author) but is never reported as uncited.
    from checker.in_text_citations import analyze_text
    an = analyze_text(body_text, [{"raw": e} for e in entries], sentences=False)
    not_matched, seen = [], set()
    for c in an["citations"]:
        if c["kind"] != "matched" and (c["item"], c["reason_code"]) not in seen:
            seen.add((c["item"], c["reason_code"]))
            not_matched.append(c)
    # Direction A: an in-body citation -> must be in the reference list (missing_in_list, and mismatch: a near entry only)
    missing_in_list = [f"{c['item']} ({_XREF_REASON.get(c['reason_code'], c['reason_code'])}"
                       + (f": {entries[c['entry_index']][:60]}" if c["entry_index"] is not None else "") + ")"
                       for c in not_matched]
    # Direction B: a reference-list entry -> must be cited at least once
    # (an entry cited only with an error -- the near entry of a mismatch -- is reported in direction A, not here)
    never = set(an["uncited"])
    uncited = [entries[i][:80] for i, _e in clean if i in never]
    definite_A = missing_in_list if not merged else []  # if an entry is merged, its key might be inside the merged entry
    ev_x = [f"trích trong bài nhưng không có trong danh mục: {k}" for k in missing_in_list[:5]] + \
           [f"trong danh mục nhưng không được trích: {u}" for u in uncited[:5]]
    n_sources = len({c["entry_index"] for c in an["citations"] if c["kind"] == "matched"}) + len(not_matched)
    counts = (f"{len(entries)} mục ({method}; {len(merged)} mục nghi bị gộp), {n_sources} nguồn được "
              f"trích trong bài")
    if definite_A or uncited:
        xref = _f("CITE-DUTY-01", FAIL, f"{counts}: {len(uncited)} mục trong danh mục KHÔNG được trích, "
                                        f"{len(definite_A)} trích dẫn KHÔNG có trong danh mục.", ev_x, "xref")
    elif merged or missing_in_list:
        xref = _f("CITE-DUTY-01", UNK, f"{counts}: không thấy lệch trên các mục tách được, nhưng {len(merged)} mục bị "
                                       f"gộp không đối chiếu được.", ev_x, "xref")
    else:
        xref = _f("CITE-DUTY-01", PASS, f"{counts}: mọi mục đều được trích, mọi trích dẫn đều có trong danh mục.",
                  ev_x, "xref")
    return [presence, xref]


# =============================================================================
# REFLIST-APA-STYLE-01
# =============================================================================
def check_reflist_style(doc):
    entries, method, has_section = reference_entries(doc)
    # A legal-document entry follows its OWN format per section 2.6.1 (not APA) -- REFLIST-APA-STYLE-01 does
    # not apply to them.
    entries = [e for e in entries if not LEGAL_DOC_PATTERN.search(e)]
    if not has_section:
        return [_f("REFLIST-APA-STYLE-01", UNK, "Không tìm thấy phần Danh mục tài liệu tham khảo để trích xuất.")]
    if not entries:
        return [_f("REFLIST-APA-STYLE-01", UNK, "Có tiêu đề Danh mục tham khảo nhưng không trích xuất được mục nào.")]
    styles = [(e, classify_reference_style(e), _is_merged(e)) for e in entries]
    if method == "line_fallback":
        # A line-by-line split isn't reliable per entry, but if NO LINE AT ALL is in the APA form, the
        # reference list is definitely not APA.
        if not any(s == "apa" for _, s, _ in styles):
            return [_f("REFLIST-APA-STYLE-01", FAIL,
                       f"Danh mục có {len(entries)} dòng, KHÔNG dòng nào khớp khuôn APA 'Tác giả. (Năm).' "
                       f"(cũng không theo IEEE — danh sách tên tài liệu trần).", [e[:90] for e in entries[:5]])]
        return [_f("REFLIST-APA-STYLE-01", UNK, "Danh mục không tách được thành từng mục đáng tin (tách theo dòng) "
                                                "và có dòng dạng APA — không kết luận được.", [e[:90] for e in entries[:5]])]
    clean_non_apa = [(e, s) for e, s, mg in styles if not mg and s != "apa"]
    merged = [e for e, s, mg in styles if mg]
    n_apa = sum(1 for _, s, mg in styles if not mg and s == "apa")
    summary = (f"{len(entries)} mục: {n_apa} APA, {sum(1 for _, s in clean_non_apa if s == 'ieee')} IEEE, "
               f"{sum(1 for _, s in clean_non_apa if s == 'none')} không khớp khuôn nào, {len(merged)} nghi bị gộp "
               f"(không phân loại được)")
    if clean_non_apa:
        return [_f("REFLIST-APA-STYLE-01", FAIL, summary + ".", [f"[{s}] {e[:90]}" for e, s in clean_non_apa[:5]])]
    if merged:
        return [_f("REFLIST-APA-STYLE-01", UNK, summary + " — các mục tách được đều APA nhưng không kiểm được mục bị gộp.",
                   [f"[gộp] {e[:120]}" for e in merged[:3]])]
    return [_f("REFLIST-APA-STYLE-01", PASS, summary + ".")]


# =============================================================================
# SUBSEC-MINCOUNT-01
# =============================================================================
_HEADING_NUM_RE = re.compile(r"^(\d+(?:\.\d+){1,4})\.?\s+\S")


def check_subsection_mincount(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("SUBSEC-MINCOUNT-01")]
    # Only takes heading/body/front-matter lines -- NEVER from a table, figure, or code block
    # (a figure like "1.5 lines", "3.2.1" inside a table could create a fake subsection number).
    text = text_of(spans, {"heading", "body", "front_matter"})
    nums = sorted({m.group(1) for line in text.split("\n") if (m := _HEADING_NUM_RE.match(line.strip()))},
                  key=lambda s: [int(x) for x in s.split(".")])
    if not nums:
        return [_f("SUBSEC-MINCOUNT-01", UNK, "Không tìm thấy tiểu mục đánh số dạng N.M nào.")]
    violations = []
    for n in nums:
        parent = n.rsplit(".", 1)[0]
        siblings = [x for x in nums if x.rsplit(".", 1)[0] == parent]
        if len(siblings) == 1:
            violations.append(n)
    return [_f("SUBSEC-MINCOUNT-01", PASS if not violations else FAIL,
               f"{len(nums)} tiểu mục đánh số, {len(violations)} nhóm chỉ có ĐÚNG 1 tiểu mục con.", violations[:10])]


# =============================================================================
# ABBR-LIST-01 + ABBR-FIRSTDEF-01
# =============================================================================
_ACRONYM_RE = re.compile(r"\b[A-Z]{2,}\b")
_COMMON_NON_ACRONYMS = {"THE", "AND", "FOR", "WITH", "FROM", "THIS", "THAT", "ARE", "WAS", "CAN", "ALL", "NOT"}
# A structural-word vocabulary taken directly from templates 1E-9E in the regulation (lines 330-940 of
# docs/huong_dan_extracted_text.txt) -- these are capitalized headings, not abbreviations.
_TEMPLATE_STRUCTURE_WORDS = {
    "VIETNAM", "GENERAL", "CONFEDERATION", "LABOUR", "LABOR", "UNIVERSITY", "FACULTY",
    "ACKNOWLEDGMENT", "ACKNOWLEDGEMENT", "ACKNOWLEDGEMENTS", "DECLARATION", "AUTHORSHIP",
    "ABSTRACT", "CONTENTS", "ABBREVIATIONS", "CHAPTER", "REFERENCES", "APPENDIX", "TITLE",
    "MAJOR", "ADVISED", "UNDERGRADUATE", "THESIS", "INTRODUCTION", "OVERVIEW", "CONCLUSION",
    "BACKGROUND", "OBJECTIVES", "SCOPE", "METHODOLOGY", "CITY", "YEAR", "AUTHOR", "SIGNATURE",
    "CHAIRMAN", "DEAN", "COMMITTEE", "FIGURES", "TABLES", "LIST",
}
_ABBR_LIST_HEADING = re.compile(
    r"^\s*(DANH\s*M\S*C\s*C\S*C\s*(K\S*\s*HI\S*U,?\s*C\S*C\s*)?CH\S*\s*VI\S*T\s*T\S*T|(LIST\s+OF\s+)?ABBREVIATIONS)\s*$",
    re.IGNORECASE)
_FRONT_HEADING = re.compile(r"^\s*(CH(Ư|U)ƠNG|CHAPTER|DANH\s*M\S*C|LIST\s+OF|MỤC\s*LỤC|CONTENTS|TÓM\s*TẮT|ABSTRACT)\b",
                            re.IGNORECASE)


def _abbreviation_list_tokens(spans):
    """The leading token on each line inside the 'DANH MUC CAC CHU VIET TAT'/'ABBREVIATIONS' section
    (front matter), IN READING ORDER. The heading also appears in the Table of Contents as well as at the
    actual section -- takes whichever occurrence has the MOST tokens (the table of contents stops right at
    "CHAPTER 1", so it yields 0 tokens). None if this section doesn't exist."""
    lines = text_of(spans, {"front_matter"}).split("\n")
    starts = [i for i, l in enumerate(lines) if _ABBR_LIST_HEADING.match(l)]
    if not starts:
        return None
    best = []
    for start in starts:
        toks = []
        for l in lines[start + 1:]:
            if _FRONT_HEADING.match(l):
                break
            m = re.match(r"^\s*([A-ZĐ][A-ZĐ0-9&\-]{1,})\b", l)
            if m and m.group(1) not in toks:
                toks.append(m.group(1))
        if len(toks) > len(best):
            best = toks
    return best or ("nocover", None)


def _load_it_whitelist():
    path = Path(__file__).resolve().parent / "it_acronym_whitelist.txt"
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out


IT_WHITELIST = _load_it_whitelist()  # PROJECT-SPECIFIC -- see eval/it_acronym_whitelist.txt
_ROMAN = re.compile(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")
PROJECT_MIN_USES = 3  # "repeated use" (regulation 2.4) -- PROJECT-SPECIFIC: used <3 times => flagged


def _heuristic_acronyms(content_text):
    raw = Counter(a for a in _ACRONYM_RE.findall(content_text)
                  if a not in _COMMON_NON_ACRONYMS and a not in _TEMPLATE_STRUCTURE_WORDS)
    kept = {}
    for a, c in raw.items():
        if a in IT_WHITELIST:
            kept[a] = c
            continue
        # a Roman numeral (II, IV, XII...) is not an abbreviation
        if _ROMAN.fullmatch(a):
            continue
        # a word that also appears in a different case ("Chapter" vs "CHAPTER") is a capitalized heading
        if all(m.group() == a for m in re.finditer(r"\b" + re.escape(a) + r"\b", content_text, re.IGNORECASE)):
            kept[a] = c
    return kept


def _uses(token, content):
    return len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(token) + r"s?(?![A-Za-z0-9])", content))


def check_abbreviations(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start(c, sub) for c, sub in
                [("ABBR-LIST-01", None), ("ABBR-FIRSTDEF-01", None), ("ABBR-XREF-01", "missing"),
                 ("ABBR-XREF-01", "unused"), ("ABBR-SORT-01", None), ("ABBR-USAGE-01", None)]]
    content = text_of(spans, CONTENT_TEXT_CATEGORIES)  # does NOT include code, cover page, reference list, table of contents
    # A legal-document reference number ("23/2015/NĐ-CP") is not an abbreviation.
    content = LEGAL_DOC_PATTERN.sub(" ", content)
    heuristic = _heuristic_acronyms(content)
    list_tokens = _abbreviation_list_tokens(spans)  # None | an ordered list
    list_set = set(list_tokens or [])
    defined = {a for a in heuristic if re.search(r"\(" + re.escape(a) + r"s?\)", content)}
    # DEFINITELY an abbreviation: on the IT whitelist (PROJECT-SPECIFIC), OR present in the essay's own
    # abbreviation list, OR in the form "(XXX)". A token with only "all-caps" evidence
    # (none of the 3 groups above) -> "unconfirmed": not enough to conclude.
    definite = {a for a in heuristic if a in IT_WHITELIST or a in list_set or a in defined}
    unverified = set(heuristic) - definite
    n_h, n_d = len(heuristic), len(definite)
    ev_tokens = sorted(heuristic)[:25]
    tail = (f"{len(unverified)} token in hoa khác chưa xác định được có phải viết tắt "
            f"(không thuộc whitelist CNTT, không có trong danh mục, không có '(XXX)')")

    # ---- ABBR-LIST-01 ----
    if list_tokens is not None:
        lst = _f("ABBR-LIST-01", PASS, f"Có mục Danh mục chữ viết tắt ({len(list_tokens)} mục). Thân bài dùng {n_h} "
                                       f"token in hoa ({n_d} chắc chắn là viết tắt).", ev_tokens)
    elif n_d >= ACRONYM_THRESHOLD:
        lst = _f("ABBR-LIST-01", FAIL, f"KHÔNG có Danh mục chữ viết tắt trong khi có {n_d} chữ viết tắt chắc chắn "
                                       f"(whitelist CNTT hoặc '(XXX)') ≥ ngưỡng {ACRONYM_THRESHOLD} (dự án đặt).",
                 sorted(definite)[:25])
    elif n_h < ACRONYM_THRESHOLD:
        lst = _f("ABBR-LIST-01", PASS, f"Chỉ {n_h} token in hoa (< ngưỡng {ACRONYM_THRESHOLD}, dự án đặt) — không "
                                       f"bắt buộc có danh mục.", ev_tokens)
    else:
        lst = _f("ABBR-LIST-01", UNK, f"Không có danh mục; chỉ {n_d} chữ viết tắt chắc chắn (< {ACRONYM_THRESHOLD}) "
                                      f"nhưng {n_h} token in hoa — {tail}.", ev_tokens)

    # ---- ABBR-FIRSTDEF-01: checks EVERY definite token ----
    violations = []
    for a in sorted(definite):
        first_use = re.search(r"(?<![A-Za-z0-9])" + re.escape(a) + r"s?(?![A-Za-z0-9])", content)
        if not first_use:
            continue
        d = re.search(r"\(" + re.escape(a) + r"s?\)", content)
        if d is None or first_use.start() < d.start():
            violations.append(a + (" (không có định nghĩa)" if d is None else " (dùng trước khi định nghĩa)"))
    head = f"Kiểm TOÀN BỘ {n_d} chữ viết tắt chắc chắn: {len(violations)} vi phạm. {tail}."
    if violations:
        fd = _f("ABBR-FIRSTDEF-01", FAIL, head, violations[:30])
    elif unverified:
        fd = _f("ABBR-FIRSTDEF-01", UNK, head, sorted(unverified)[:25])
    else:
        fd = _f("ABBR-FIRSTDEF-01", PASS, head)

    # ---- ABBR-XREF-01 (2 chieu) ----
    if list_tokens is None:
        miss = _f("ABBR-XREF-01", NA, "Không có Danh mục chữ viết tắt nên không có gì để đối chiếu (việc vắng danh mục đã tính ở ABBR-LIST-01).", sub="missing")
        unus = _f("ABBR-XREF-01", NA, "Không có Danh mục chữ viết tắt nên không có gì để đối chiếu (việc vắng danh mục đã tính ở ABBR-LIST-01).", sub="unused")
    else:
        missing = sorted(definite - list_set)
        if missing:
            miss = _f("ABBR-XREF-01", FAIL, f"{len(missing)}/{n_d} chữ viết tắt chắc chắn dùng trong bài nhưng THIẾU "
                                            f"trong danh mục ({len(list_tokens)} mục).", missing[:30], "missing")
        elif unverified:
            miss = _f("ABBR-XREF-01", UNK, f"Mọi chữ viết tắt chắc chắn ({n_d}) đều có trong danh mục, nhưng {tail} "
                                           f"— không loại trừ được còn thiếu.", sorted(unverified)[:25], "missing")
        else:
            miss = _f("ABBR-XREF-01", PASS, f"Mọi chữ viết tắt dùng trong bài ({n_d}) đều có trong danh mục.", sub="missing")
        unused = [t for t in list_tokens if _uses(t, content) == 0]
        unus = (_f("ABBR-XREF-01", FAIL, f"{len(unused)}/{len(list_tokens)} mục trong danh mục KHÔNG xuất hiện trong bài.",
                   unused[:30], "unused") if unused else
                _f("ABBR-XREF-01", PASS, f"Cả {len(list_tokens)} mục trong danh mục đều được dùng trong bài.", sub="unused"))

    # ---- ABBR-SORT-01 ----
    if list_tokens is None or len(list_tokens) < 2:
        srt = _f("ABBR-SORT-01", NA, "Không có danh mục (việc vắng danh mục đã tính ở ABBR-LIST-01) nên không có thứ tự để kiểm." if list_tokens is None else
                 f"Danh mục chỉ có {len(list_tokens)} mục — không có thứ tự để kiểm.")
    else:
        want = sorted(list_tokens, key=str.casefold)
        if list_tokens == want:
            srt = _f("ABBR-SORT-01", PASS, f"Danh mục {len(list_tokens)} mục xếp đúng thứ tự A, B, C.")
        else:
            bad = next((f"{a} đứng trước {b}" for a, b in zip(list_tokens, list_tokens[1:]) if a.casefold() > b.casefold()), "")
            srt = _f("ABBR-SORT-01", FAIL, f"Danh mục {len(list_tokens)} mục KHÔNG xếp theo thứ tự A, B, C ({bad}).",
                     list_tokens[:30])

    # ---- ABBR-USAGE-01: only an abbreviation that's used repeatedly ----
    counts = {a: _uses(a, content) for a in definite}
    rare = sorted(a for a, c in counts.items() if c < PROJECT_MIN_USES)
    if rare:
        use = _f("ABBR-USAGE-01", FAIL, f"{len(rare)}/{n_d} chữ viết tắt chắc chắn dùng < {PROJECT_MIN_USES} lần "
                                        f"(ngưỡng 'nhiều lần' do dự án đặt; điều khoản mức khuyến nghị).",
                 [f"{a}: {counts[a]} lần" for a in rare[:30]])
    elif unverified:
        use = _f("ABBR-USAGE-01", UNK, f"Mọi chữ viết tắt chắc chắn ({n_d}) dùng ≥ {PROJECT_MIN_USES} lần, nhưng {tail}.",
                 sorted(unverified)[:25])
    else:
        use = _f("ABBR-USAGE-01", PASS, f"Mọi chữ viết tắt ({n_d}) dùng ≥ {PROJECT_MIN_USES} lần.")
    return [lst, fd, miss, unus, srt, use]


# =============================================================================
# TABFIG-MENTION-01
# =============================================================================
# Round 12: "\.?\s*" between 2 numbers -> "Figure 10" became id "1.0". Round 13: the 2nd number is ONLY split off
# when there's a PERIOD (allowing 1 space after the period -- bai_B "2. 1"); no period means a single-number id
# (P2P numbers figures 1..33).
_CAPTION_RE = re.compile(r"\b(Hình|Bảng|Figure|Table)\s+(\d+)(?:\.[ ]?(\d+))?(?!\d)")


def check_tabfig_mention(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("TABFIG-MENTION-01")]
    # Content area only: excludes "LIST OF FIGURES"/"DANH MUC HINH VE" (front matter) -- round 12 counted that
    # list too, so every figure looked "mentioned twice".
    text = text_of(spans, CONTENT_TEXT_CATEGORIES)
    by_id = {}
    for m in _CAPTION_RE.finditer(text):
        kind = "fig" if m.group(1).lower() in ("hình", "figure") else "tab"
        key = f"{kind}:{m.group(2)}" + (f".{m.group(3)}" if m.group(3) else "")
        by_id.setdefault(key, []).append(m.start())
    if not by_id:
        return [_f("TABFIG-MENTION-01", UNK, "Không tìm thấy số hiệu Hình/Bảng nào trong phần nội dung.")]
    unmentioned = [k for k, pos in by_id.items() if len(pos) < 2]
    return [_f("TABFIG-MENTION-01", PASS if not unmentioned else FAIL,
               f"{len(by_id)} hình/bảng có số hiệu, {len(unmentioned)} chỉ xuất hiện đúng 1 lần (ở caption) — "
               f"không được nhắc bằng số trong thân bài.", unmentioned[:10])]


# =============================================================================
# STRUCT13-* -- presence of the required front/back-matter sections (4th feedback round, task 4)
# =============================================================================
_SECTION_PATTERNS = {
    "THANKS": r"LỜI\s+CẢM\s+ƠN|ACKNOWLEDG(?:E)?MENTS?",
    "DECLARATION": r"LỜI\s+CAM\s+ĐOAN|CÔNG\s+TRÌNH\s+ĐƯỢC\s+HOÀN\s+THÀNH.*|DECLARATION\s+OF\s+AUTHORSHIP",
    "ABSTRACT_VI": r"TÓM\s+TẮT",
    "ABSTRACT_EN": r"ABSTRACT",
    # "TABLE OF CONTENT" (singular) on baocao2/P2P, "LIST OF IMAGES" on P2P: encountered when tested on the real corpus.
    "TOC": r"MỤC\s+LỤC|(?:TABLE\s+OF\s+)?CONTENTS?",
    "FIGLIST": r"DANH\s+MỤC\s+(?:CÁC\s+)?HÌNH(?:\s+VẼ|\s+ẢNH)?|LIST\s+OF\s+(?:FIGURES|IMAGES|ILLUSTRATIONS)",
    "TABLIST": r"DANH\s+MỤC\s+(?:CÁC\s+)?BẢNG(?:\s+BIỂU)?|LIST\s+OF\s+TABLES",
}
_SECTION_RE = {k: re.compile(r"^\s*(?:" + v + r")\s*$", re.IGNORECASE) for k, v in _SECTION_PATTERNS.items()}
_PAGE_NUM_LINE = re.compile(r"^\s*(\d{1,4}|[ivxlcdm]{1,7})\s*$", re.IGNORECASE)


def _real_section_headings(spans):
    """The set of part keys (THANKS, TOC...) whose heading appears ON ITS OWN LINE and is a REAL section: the
    next line isn't just a page number (the two-line "HEADING / 4" form of a Table of Contents entry). A heading
    followed by dots/a number on the SAME line ("ACKNOWLEDGEMENT .... ii") doesn't match the strict regex
    (which has \\s*$) -> it's a Table of Contents line, not counted."""
    lines = [l.strip() for l in text_of(spans, {"front_matter"}).split("\n")]
    lines = [l for l in lines if l]
    found = {}
    for i, l in enumerate(lines):
        for key, rx in _SECTION_RE.items():
            if rx.match(l):
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                if key != "TOC" and _PAGE_NUM_LINE.match(nxt):
                    continue  # a Table of Contents entry in the two-line "HEADING" / "page number" form
                found.setdefault(key, l)
    return found


def _caption_kinds(spans):
    kinds = set()
    for s in spans:
        if s["category"] == "caption":
            m = _CAPTION_KIND.match(s["line_text"])
            if m:
                kinds.add("fig" if m.group(1).lower() in ("hình", "figure") else "tab")
    return kinds


_CAPTION_KIND = re.compile(r"^\s*(Hình|Bảng|Figure|Table)\b", re.IGNORECASE)


def check_required_sections(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start(c, s) for c, s in [
            ("STRUCT13-THANKS-01", None), ("STRUCT13-DECLARATION-01", None), ("STRUCT13-ABSTRACT-01", "vi"),
            ("STRUCT13-ABSTRACT-01", "en"), ("STRUCT13-TOC-01", None), ("STRUCT13-FIGLIST-01", None),
            ("STRUCT13-TABLIST-01", None), ("STRUCT13-REFLIST-01", None)]]
    found = _real_section_headings(spans)
    kinds = _caption_kinds(spans)
    out = []

    def presence(cid, key, label, sub=None, required=True, note=""):
        if not required:
            return _f(cid, PASS, f"{label}: bài không có mục cần liệt kê nên không bắt buộc.", sub=sub)
        if key in found:
            return _f(cid, PASS, f"Có mục '{found[key]}' ({label}).{note}", [found[key]], sub)
        return _f(cid, FAIL, f"KHÔNG thấy mục {label} trong phần mở đầu (chỉ xét tiêu đề đứng riêng một dòng, "
                             f"không tính dòng trong Mục lục).{note}", sub=sub)

    out.append(presence("STRUCT13-THANKS-01", "THANKS", "Lời cảm ơn"))
    out.append(presence("STRUCT13-DECLARATION-01", "DECLARATION", "Lời cam đoan",
                        note=" Chữ ký không nằm trong phạm vi finding này (không kiểm được từ PDF)."))
    out.append(presence("STRUCT13-ABSTRACT-01", "ABSTRACT_VI", "Tóm tắt (tiếng Việt)", sub="vi"))
    out.append(presence("STRUCT13-ABSTRACT-01", "ABSTRACT_EN", "Abstract (tiếng Anh)", sub="en"))
    out.append(presence("STRUCT13-TOC-01", "TOC", "Mục lục"))
    out.append(presence("STRUCT13-FIGLIST-01", "FIGLIST", "Danh mục hình vẽ", required="fig" in kinds))
    out.append(presence("STRUCT13-TABLIST-01", "TABLIST", "Danh mục bảng biểu", required="tab" in kinds))
    if meta["back_matter"] is not None:
        out.append(_f("STRUCT13-REFLIST-01", PASS, "Có mục Danh mục tài liệu tham khảo."))
    else:
        out.append(_f("STRUCT13-REFLIST-01", FAIL, "KHÔNG thấy dòng tiêu đề 'REFERENCES'/'DANH MỤC TÀI LIỆU THAM KHẢO'."))
    return out


# =============================================================================
# STRUCT13-ABSTRACT-01 (sub length-vi / length-en): "Tóm tắt/Abstract ... within 1-2 pages" (docs line 183)
# =============================================================================
PROJECT_ABSTRACT_MAX_PAGES = 2  # "1-2 trang": READ AS 1-2 pages PER LANGUAGE (Tóm tắt, Abstract) -- the project's reading, the text doesn't say
_ANY_HEADING = re.compile(r"^\s*(?:[A-ZÀ-Ỹ][A-ZÀ-Ỹ0-9 ,&/\-]{3,}|DANH\s+MỤC.*)\s*$")


def _page_lines(page):
    return [l.strip() for l in page.get_text("text").split("\n") if l.strip()]


def _abstract_pages(doc, key, start):
    """The run of consecutive pages belonging to a part (Tóm tắt/Abstract), or None if no real heading was found
    in the front matter. A following page still counts as PART OF the section when its first line (ignoring a
    page number) isn't a new heading (a different part, an all-caps line...)."""
    rx = _SECTION_RE[key]
    for pi in range(start):
        lines = _page_lines(doc[pi])
        for i, l in enumerate(lines):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if rx.match(l) and not _PAGE_NUM_LINE.match(nxt):
                n = 1
                for pj in range(pi + 1, start):
                    body = [x for x in _page_lines(doc[pj]) if not _PAGE_NUM_LINE.match(x)]
                    if not body or _ANY_HEADING.match(body[0]) or any(r.match(body[0]) for r in _SECTION_RE.values()):
                        break
                    n += 1
                return n, pi + 1
    return None


def check_abstract_length(doc):
    spans, meta = _classified(doc)
    out = []
    for key, sub, label in (("ABSTRACT_VI", "length-vi", "Tóm tắt"), ("ABSTRACT_EN", "length-en", "Abstract")):
        if meta["content_start"] is None:
            out.append(_no_content_start("STRUCT13-ABSTRACT-01", sub))
            continue
        r = _abstract_pages(doc, key, meta["content_start"])
        if r is None:
            out.append(_f("STRUCT13-ABSTRACT-01", NA, f"Không có mục {label} (việc vắng mục đã tính ở STRUCT13-ABSTRACT-01) nên không có độ dài để kiểm.", sub=sub))
        elif r[0] > PROJECT_ABSTRACT_MAX_PAGES:
            out.append(_f("STRUCT13-ABSTRACT-01", FAIL, f"{label} (từ tr.{r[1]}) chiếm {r[0]} trang liên tiếp, quy định 1-2 trang.", sub=sub))
        else:
            out.append(_f("STRUCT13-ABSTRACT-01", PASS, f"{label} (từ tr.{r[1]}) chiếm {r[0]} trang (quy định 1-2 trang; hiểu là mỗi ngôn ngữ).", sub=sub))
    return out


# =============================================================================
# STRUCT-01 -- the 6 functional parts, recognized by the SEMANTIC MEANING of a chapter's title
# =============================================================================
# A PROJECT-SPECIFIC keyword mapping table (see eval/registry_feasibility_split_2026-09-23.md,
# group (b)) -- the regulation only lists the part NAMES, it doesn't specify which title strings must match.
FUNCTIONAL_PARTS = {
    "mở đầu": ["mở đầu", "đặt vấn đề", "giới thiệu", "introduction"],
    "tổng quan": ["tổng quan", "overview", "related work", "literature", "công trình liên quan", "state of the art"],
    "cơ sở lý thuyết": ["cơ sở lý thuyết", "cơ sở lí thuyết", "lý thuyết", "theoretical", "theory", "background", "foundation"],
    "phương pháp": ["phương pháp", "method", "thiết kế", "design", "implementation", "cài đặt", "phân tích", "analysis"],
    "kết quả & bàn luận": ["kết quả", "result", "đánh giá", "evaluat", "thực nghiệm", "experiment", "bàn luận", "discussion", "demo"],
    "kết luận": ["kết luận", "conclusion", "tổng kết"],
}
# EVIDENCE keywords at every heading level (project-assigned): chapter keywords plus that part's component keywords per the spec (docs lines 15-19).
PART_EVIDENCE = {
    "mở đầu": FUNCTIONAL_PARTS["mở đầu"] + ["lý do", "background", "motivation", "mục đích", "mục tiêu", "aim", "objective", "purpose", "đối tượng",
                                            "scope", "phạm vi", "ý nghĩa", "significance", "bối cảnh"],
    "tổng quan": FUNCTIONAL_PARTS["tổng quan"] + ["literature", "related", "nghiên cứu liên quan", "survey", "review", "hiện trạng", "existing"],
    "cơ sở lý thuyết": FUNCTIONAL_PARTS["cơ sở lý thuyết"] + ["cơ sở", "concept", "khái niệm", "tổng quan lý thuyết"],
    "phương pháp": FUNCTIONAL_PARTS["phương pháp"] + ["methodolog", "approach", "kiến trúc", "architecture", "thuật toán", "algorithm", "mô hình"],
    "kết quả & bàn luận": FUNCTIONAL_PARTS["kết quả & bàn luận"] + ["testing", "kiểm thử", "performance", "hiệu năng", "outcome", "final product"],
    "kết luận": FUNCTIONAL_PARTS["kết luận"] + ["future work", "hướng phát triển", "kết quả đạt được", "summary", "limitation", "hạn chế"],
}
_CHAPTER_HEADING = re.compile(r"^\s*(?:CH(?:Ư|U)ƠNG|CHAPTER)\s+(\d+|[IVXLC]+)\b[\s.:\-–—]*(.*)$", re.IGNORECASE)


def _roman_to_int(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total = 0
    for a, b in zip(s.upper(), s.upper()[1:] + " "):
        total += -vals[a] if b in vals and vals[a] < vals[b] else vals[a]
    return total


def _chapter_no(tok):
    return int(tok) if tok.isdigit() else _roman_to_int(tok)


def check_functional_parts(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("STRUCT-01")]
    chapters = []
    for l in text_of(spans, {"heading"}).split("\n"):
        m = _CHAPTER_HEADING.match(l)
        if m:
            chapters.append(l.strip())
    if not chapters:
        return [_f("STRUCT-01", UNK, "Không tìm thấy tiêu đề chương dạng CHƯƠNG N/CHAPTER N nào.")]
    missing, matched = [], {}
    for part, kws in FUNCTIONAL_PARTS.items():
        hit = next((c for c in chapters if any(k in c.lower() for k in kws)), None)
        if hit:
            matched[part] = hit
        else:
            missing.append(part)
    if not missing:
        return [_f("STRUCT-01", PASS, f"Cả 6 phần chức năng đều có chương với tiêu đề khớp từ khóa "
                                      f"({len(chapters)} chương).", [f"{k}: {v}" for k, v in matched.items()])]
    # When is it ENOUGH to conclude "fail" (round 19, task 2). A hand-checked lesson (bai_B): the chapter "Overview" has
    # section 1.1 Background, 1.2 Aim and Objective, 1.3 Purpose/Scope, 1.4 Practical significance, which IS the INTRODUCTION
    # part; "Implementation & Testing" has 5.2 Testing, which IS the RESULTS part. Looking only at CHAPTER TITLES would
    # wrongly report ✗. So evidence that a part P is present is also searched for in HEADINGS AT EVERY LEVEL
    # (chapter, section N.M, N.M.K) using the wider PART_EVIDENCE keyword set (which includes component keywords:
    # Background/Aim/Scope/Testing/Future work…).
    #  - Every missing part that has evidence in a subsection heading → PASS (the part is present as a subsection).
    #  - A part with NO evidence in any heading, while every chapter is "already claimed" (matches some functional
    #    part's keywords) → FAIL.
    #  - A part with no evidence, but some chapter remains unexplained (which could be that very part under another
    #    name) → unverifiable.
    # The clause's level is a recommendation ("typically includes"). Titles only are compared: this is STRUCTURAL
    # evidence, not content (the semantic layer TRK-005 will check each part's actual content).
    all_headings = [l.strip().lower() for l in text_of(spans, {"heading"}).split("\n") if l.strip()]
    evidenced = {p: next((h for h in all_headings if any(k in h for k in PART_EVIDENCE[p])), None) for p in missing}
    unevidenced = [p for p in missing if not evidenced[p]]
    unexplained = [c for c in chapters if not any(any(k in c.lower() for k in kws) for kws in FUNCTIONAL_PARTS.values())]
    ev = [f"{k}: {v}" for k, v in matched.items()] + [f"{p} (chỉ ở tiêu đề mục con): {evidenced[p][:70]}" for p in missing if evidenced[p]] \
        + [f"KHÔNG có bằng chứng: {p}" for p in unevidenced]
    if not unevidenced:
        # Evidence only in a subsection heading (e.g. "AI System Overview" isn't necessarily a literature review) is WEAK
        # evidence: not enough to PASS (pass = proven present), but also no basis left to report it missing -> unverifiable,
        # pending the semantic layer (TRK-005) checking the actual content.
        return [_f("STRUCT-01", UNK, f"Chưa thấy chương mang tên cho {len(missing)}/6 phần ({', '.join(missing)}) nhưng có tiêu đề mục con gợi ý phần đó "
                                     f"— bằng chứng cấu trúc yếu, chưa chứng minh được phần có mặt (cũng không có cơ sở báo vắng). "
                                     f"(Khuyến nghị 'thông thường bao gồm'.)", ev)]
    if not unexplained:
        return [_f("STRUCT-01", FAIL, f"Thiếu phần chức năng: {', '.join(unevidenced)}. Không có tiêu đề ở BẤT KỲ cấp nào (chương, mục con) chứa từ khóa của phần đó "
                                      f"(kể cả từ khóa thành phần), và cả {len(chapters)} chương đều đã khớp một phần chức năng khác nên không chương nào có thể là "
                                      f"phần thiếu dưới tên khác. (Quy định viết 'thông thường bao gồm' nên mức khuyến nghị.)", ev)]
    return [_f("STRUCT-01", UNK, f"Chưa thấy bằng chứng ở tiêu đề cho {len(unevidenced)}/6 phần: {', '.join(unevidenced)}; chưa kết luận được vì "
                                 f"{len(unexplained)}/{len(chapters)} chương không khớp phần chức năng nào ({'; '.join(c[:40] for c in unexplained[:3])}) "
                                 f"nên có thể chính là phần thiếu dưới tên khác. (Khuyến nghị 'thông thường bao gồm'.)", ev)]


# =============================================================================
# TABFIG-NUMBERING-01 -- figure/table/equation numbers prefixed by chapter number, sequential, no duplicates
# =============================================================================
_CAPTION_ID = re.compile(r"^\s*(Hình|Bảng|Figure|Table)\s+(\d+)(?:\.[ ]?(\d+))?", re.IGNORECASE)
_EQUATION_LINE = re.compile(r"=.*\((\d+)\.(\d+)\)\s*$")


def check_tabfig_numbering(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("TABFIG-NUMBERING-01", s) for s in ("figure", "table", "equation")]
    chapter, items, seen_lines = None, {"fig": [], "tab": [], "eq": []}, set()
    eq_candidates = []
    for s in spans:
        if s["line_id"] in seen_lines or s["category"] not in ("heading", "caption", "body", "table", "figure_text"):
            continue
        seen_lines.add(s["line_id"])
        line = s["line_text"]
        if s["category"] == "heading":
            m = _CHAPTER_HEADING.match(line)
            if m:
                chapter = _chapter_no(m.group(1))
        elif s["category"] == "caption":
            m = _CAPTION_ID.match(line)
            if m:
                kind = "fig" if m.group(1).lower() in ("hình", "figure") else "tab"
                items[kind].append((chapter, int(m.group(2)), int(m.group(3)) if m.group(3) else None, line[:60]))
        elif s["category"] == "body":
            m = _EQUATION_LINE.search(line)
            if m:
                items["eq"].append((chapter, int(m.group(1)), int(m.group(2)), line[:60]))
            else:
                # An equation and its (N.M) number at the right margin are often split by PyMuPDF into 2 "lines"
                # (a large horizontal gap): recognized as a line that's just "(N.M)" against the right margin,
                # on the same horizontal row as a line containing "=".
                mm = re.fullmatch(r"\((\d+)\.(\d+)\)", s["text"].strip())
                if mm and s["bbox"][2] >= 0.75 * doc[s["page"] - 1].rect.width:
                    ymid = (s["bbox"][1] + s["bbox"][3]) / 2
                    if any(t.get("page") == s["page"] and abs(t["ymid"] - ymid) < 4 and "=" in t["text"] for t in eq_candidates):
                        items["eq"].append((chapter, int(mm.group(1)), int(mm.group(2)), f"{mm.group(0)} (trang {s['page']})"))
            if "=" in s["text"]:
                eq_candidates.append({"page": s["page"], "ymid": (s["bbox"][1] + s["bbox"][3]) / 2, "text": s["text"]})
    out = []
    for kind, sub, label in (("fig", "figure", "hình"), ("tab", "table", "bảng"), ("eq", "equation", "phương trình")):
        its = items[kind]
        if not its:
            start = meta["content_start"]
            raw_pages = [doc[i] for i in range(start, len(doc))]
            raw_mention = {"fig": r"(?m)^\s*(?:Hình|Figure)\s+\d", "tab": r"(?m)^\s*(?:Bảng|Table)\s+\d"}.get(kind)
            # a check independent of the classifier: a line starting "Bảng N"/"Hình N" in raw text, or an embedded image (figure)
            has_obj = {"fig": any(x["category"] == "figure_text" for x in spans) or any(p.get_images() for p in raw_pages),
                       "tab": any(x["category"] == "table" for x in spans)}.get(kind)
            if has_obj is not None and raw_mention:
                has_obj = has_obj or any(re.search(raw_mention, p.get_text("text")) for p in raw_pages)
            if has_obj is False:
                out.append(_f("TABFIG-NUMBERING-01", NA, f"Không có {label} nào trong phần nội dung (không có caption có số hiệu và "
                                                         f"cũng không phát hiện đối tượng {label}) — không có gì để đánh số.", sub=sub))
            else:
                why = ("có đối tượng nhưng không thấy caption có số hiệu" if has_obj else
                       "chưa có bộ dò độc lập cho phương trình chưa đánh số nên không loại trừ được phương trình bị sót")
                out.append(_f("TABFIG-NUMBERING-01", UNK, f"Không tìm thấy {label} có số hiệu để kiểm ({why}).", sub=sub))
            continue
        problems = []
        per_chapter = {}
        for chap, a, b, text in its:
            if b is None:
                problems.append(f"'{text}' — số đơn ({a}), không gắn số chương")
                continue
            if chap is not None and a != chap:
                problems.append(f"'{text}' — thuộc chương {chap} nhưng mang số chương {a}")
            per_chapter.setdefault(a, []).append(b)
        for a, bs in sorted(per_chapter.items()):
            want = list(range(1, len(bs) + 1))
            if bs != want:
                dup = sorted({x for x in bs if bs.count(x) > 1})
                problems.append(f"chương {a}: thứ tự {bs} (cần {want})" + (f", trùng {dup}" if dup else ""))
        if problems:
            out.append(_f("TABFIG-NUMBERING-01", FAIL, f"{len(problems)} lỗi đánh số trên {len(its)} {label}.", problems[:10], sub))
        else:
            out.append(_f("TABFIG-NUMBERING-01", PASS, f"{len(its)} {label} đều gắn số chương, liên tục, không trùng.", sub=sub))
    return out


# =============================================================================
# TABFIG-CAPTION-POS-01 -- a table caption goes ABOVE, a figure caption goes BELOW
# =============================================================================
PROJECT_CAPTION_MAX_GAP_PT = 45  # the nearest caption within this gap is counted as "belonging to" that table/figure
_X_OVERLAP = 0.3


def _overlap_x(a, b):
    lo, hi = max(a[0], b[0]), min(a[2], b[2])
    return max(0.0, hi - lo) / max(1.0, min(a[2] - a[0], b[2] - b[0]))


def check_caption_position(doc):
    from checker.span_classifier import _table_rects, _figure_rects
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("TABFIG-CAPTION-POS-01")]
    caps = {}
    for s in spans:
        if s["category"] == "caption" and _CAPTION_KIND.match(s["line_text"]):
            k = s["line_id"]
            b = caps.setdefault(k, {"page": s["page"], "text": s["line_text"], "bbox": list(s["bbox"])})
            b["bbox"] = [min(b["bbox"][0], s["bbox"][0]), min(b["bbox"][1], s["bbox"][1]),
                         max(b["bbox"][2], s["bbox"][2]), max(b["bbox"][3], s["bbox"][3])]
    if not caps:
        return [_f("TABFIG-CAPTION-POS-01", UNK, "Không tìm thấy caption Hình/Bảng nào.")]
    page_objs = {}
    for p in sorted({c["page"] for c in caps.values()}):
        page = doc[p - 1]
        tabs = [tuple(r) for r in _table_rects(page)]
        figs = []
        for r in _figure_rects(page):
            r = tuple(r)
            if not any(_overlap_x(r, t) > 0.5 and abs(r[1] - t[1]) < 5 and abs(r[3] - t[3]) < 5 for t in tabs):
                figs.append(r)  # excludes a drawing cluster that exactly overlaps a table (the table's own ruled lines)
        page_objs[p] = (tabs, figs)
    ok, bad, unassoc = [], [], 0
    caps_list = list(caps.values())
    for c in caps_list:
        is_fig = c["text"].lower().startswith(("hình", "figure"))
        tabs, figs = page_objs[c["page"]]
        objs = figs if is_fig else tabs
        near = []  # (object, "above"/"below" relative to the caption)
        for o in objs:
            if _overlap_x(c["bbox"], o) <= _X_OVERLAP:
                continue
            if -CAPTION_OVERLAP_TOL_PT <= c["bbox"][1] - o[3] <= PROJECT_CAPTION_MAX_GAP_PT:
                near.append((o, "above"))
            elif -CAPTION_OVERLAP_TOL_PT <= o[1] - c["bbox"][3] <= PROJECT_CAPTION_MAX_GAP_PT:
                near.append((o, "below"))
        # ONLY counted when UNAMBIGUOUS: exactly 1 object near the caption, AND that object has no OTHER
        # caption (same kind, same page) within 2x the gap on the other side (a 45pt boundary isn't stable:
        # both 44.9pt and 45.3pt were seen on baocao2). Real theses often pack figures/tables ~45pt apart, so
        # one caption often sits between 2 figures (is it the caption of the figure above, or below?) --
        # geometry alone can't tell, and the first version got all 5/5 hand-checked cases wrong.
        if len(near) != 1:
            unassoc += 1
            continue
        o, side = near[0]
        other_side_gap = (lambda c2: (o[1] - c2["bbox"][3]) if side == "above" else (c2["bbox"][1] - o[3]))
        contested = any(
            c2 is not c and c2["page"] == c["page"] and c2["text"].lower().startswith(("hình", "figure")) == is_fig
            and 0 <= other_side_gap(c2) <= 2 * PROJECT_CAPTION_MAX_GAP_PT and _overlap_x(c2["bbox"], o) > _X_OVERLAP
            for c2 in caps_list)
        if contested:
            unassoc += 1
            continue
        # Figure: the object ABOVE the caption is correct. Table: the object BELOW the caption is correct.
        correct = (side == "above") if is_fig else (side == "below")
        (ok if correct else bad).append(c["text"][:50])
    n = len(ok) + len(bad)
    if bad:
        return [_f("TABFIG-CAPTION-POS-01", FAIL, f"{len(bad)}/{n} caption có bảng/hình đặt SAI phía (bảng phải ở dưới "
                                                  f"caption, hình phải ở trên caption); {unassoc} caption không ghép "
                                                  f"được với bảng/hình nào.", bad[:10])]
    if ok and not unassoc:
        return [_f("TABFIG-CAPTION-POS-01", PASS, f"Cả {n} caption đều đúng phía.")]
    if ok:
        return [_f("TABFIG-CAPTION-POS-01", UNK, f"{n} caption ghép được đều đúng phía, nhưng {unassoc} caption không ghép "
                                                  f"được với bảng/hình (bảng không kẻ ô/hình vẽ vector) — không kết luận "
                                                  f"được cho toàn bài.", ok[:5])]
    return [_f("TABFIG-CAPTION-POS-01", UNK, f"Không ghép được caption nào ({unassoc}) với bảng/hình trong "
                                              f"{PROJECT_CAPTION_MAX_GAP_PT}pt.")]


# =============================================================================
# STRUCT-CONTENT-PAGECOUNT-02 -- the main content is at least 40 pages
# =============================================================================
PROJECT_MIN_CONTENT_PAGES = 40  # the "at least 40 pages" sentence (the "ON THE FORMAT OF THE WHOLE VOLUME" section); the 80-page cap isn't checked


def content_page_count(doc):
    """The number of main-content pages: from the CHUONG 1 page to the page with the REFERENCES line;
    the REFERENCES page counts as 1 page if there's still body content above that line."""
    spans, meta = _classified(doc)
    if meta["content_start"] is None or meta["back_matter"] is None:
        return None
    start, (bp, by) = meta["content_start"], meta["back_matter"]
    partial = any(s["page"] == bp + 1 and s["category"] != "back_matter" and s["bbox"][3] <= by + 1 and
                  s["category"] in CONTENT_TEXT_CATEGORIES for s in spans)
    return (bp - start) + (1 if partial else 0)


def check_content_pages(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("STRUCT-CONTENT-PAGECOUNT-02")]
    if meta["back_matter"] is None:
        return [_f("STRUCT-CONTENT-PAGECOUNT-02", UNK, "Không tìm thấy dòng REFERENCES để xác định điểm kết thúc nội dung.")]
    n = content_page_count(doc)
    where = f"từ trang {meta['content_start'] + 1} (CHƯƠNG 1) đến trước trang {meta['back_matter'][0] + 1} (REFERENCES)"
    if n >= PROJECT_MIN_CONTENT_PAGES:
        return [_f("STRUCT-CONTENT-PAGECOUNT-02", PASS, f"Nội dung chính {n} trang {where} ≥ {PROJECT_MIN_CONTENT_PAGES}.")]
    return [_f("STRUCT-CONTENT-PAGECOUNT-02", FAIL, f"Nội dung chính chỉ {n} trang {where} < {PROJECT_MIN_CONTENT_PAGES} "
                                                     f"(quy định: tối thiểu 40 trang, không kể phụ lục).")]


# =============================================================================
# FMT-LINESPACING-01 / FMT-INDENT-01 (3rd feedback round) -- constants measured from 3 Word theses + WPS
# =============================================================================
def _body_line_records(spans):
    recs = {}
    for s in spans:
        if s["category"] not in ("body", "bullet_glyph", "heading", "caption"):
            continue
        r = recs.setdefault(s["line_id"], {"page": s["page"], "y": s["origin_y"], "x0": s["bbox"][0],
                                            "x1": s["bbox"][2], "size": s["size"], "text": s["line_text"], "bullet": False,
                                            "cat": "body" if s["category"] == "bullet_glyph" else s["category"]})
        r["x0"] = min(r["x0"], s["bbox"][0])
        r["x1"] = max(r["x1"], s["bbox"][2])
        if s["category"] == "bullet_glyph":
            r["bullet"] = True
    pages = defaultdict(list)
    for r in recs.values():
        pages[r["page"]].append(r)
    for v in pages.values():
        v.sort(key=lambda r: r["y"])
    return pages


PROJECT_MIN_PITCH_PAIRS = 30      # < 30 same-paragraph line pairs => not enough to conclude (set by the project)
PROJECT_MIN_INDENT_SAMPLES = 10   # < 10 paragraph-first lines => not enough to conclude (set by the project)
PROJECT_MAJORITY = 0.5            # >=50% of samples outside tolerance => the violation dominates (determined)
PROJECT_CONSISTENT = 0.9          # >=90% mau trong dung sai => tuan thu


def _verdict_from_fraction(cid, n, within, min_n, headline, detail, evidence):
    frac_in = within / n if n else 0
    if n < min_n:
        return _f(cid, UNK, f"{headline} — chỉ {n} mẫu (< {min_n}), không đủ để kết luận. {detail}", evidence)
    if frac_in >= PROJECT_CONSISTENT:
        return _f(cid, PASS, f"{headline} — {within}/{n} mẫu trong dung sai. {detail}", evidence)
    if 1 - frac_in >= PROJECT_MAJORITY:
        return _f(cid, FAIL, f"{headline} — {n - within}/{n} mẫu NGOÀI dung sai. {detail}", evidence)
    return _f(cid, UNK, f"{headline} — {within}/{n} mẫu trong dung sai (lẫn lộn, không bên nào chiếm ưu thế). {detail}", evidence)


def check_line_spacing(doc):
    if not _fold(FONT_NAME) == _fold(TNR_CALIBRATED_FONT) or abs(FONT_SPEC_SIZE - TNR_CALIBRATED_SIZE) > 1e-9:
        return [_f("FMT-LINESPACING-01", UNK, f"Hằng số TNR_SINGLE_LINE_RATIO={TNR_SINGLE_LINE_RATIO} chỉ hiệu chỉnh cho "
                                              f"{TNR_CALIBRATED_FONT} {TNR_CALIBRATED_SIZE:g}pt — rubric hiện yêu cầu "
                                              f"{FONT_NAME} {FONT_SPEC_SIZE:g}pt, không dùng hằng số này để kết luận "
                                              f"đạt/không đạt được (chưa đo lại cho phông/cỡ này).")]
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("FMT-LINESPACING-01")]
    pairs = []
    for pg, items in _body_line_records(spans).items():
        items = [r for r in items if r["cat"] == "body"]
        if len(items) < 3:
            continue
        maxw = max(r["x1"] - r["x0"] for r in items)
        for a, b in zip(items, items[1:]):
            gap = b["y"] - a["y"]
            if (a["x1"] - a["x0"] >= 0.9 * maxw and abs(a["size"] - b["size"]) < 0.05 and abs(a["x0"] - b["x0"]) < 40
                    and 5 < gap < 60):
                pairs.append((gap, LINE_SPACING_MULTIPLE * TNR_SINGLE_LINE_RATIO * a["size"]))
    if not pairs:
        return [_f("FMT-LINESPACING-01", UNK, "Không có cặp dòng liên tiếp cùng đoạn nào để đo khoảng cách dòng.")]
    gaps = sorted(g for g, _ in pairs)
    med = statistics.median(gaps)
    exp = statistics.median(e for _, e in pairs)
    within = sum(1 for g, e in pairs if abs(g - e) <= LINE_PITCH_TOL_PT)
    headline = (f"khoảng cách dòng thân bài trung vị {med:.2f}pt (p10–p90: {gaps[len(gaps) // 10]:.2f}–"
                f"{gaps[min(len(gaps) - 1, 9 * len(gaps) // 10)]:.2f}), chuẩn 1.5 dòng = {exp:.2f}pt "
                f"({LINE_SPACING_MULTIPLE}×{TNR_SINGLE_LINE_RATIO}×cỡ chữ), dung sai ±{LINE_PITCH_TOL_PT}pt")
    detail = f"Dãn dòng suy ra {med / (TNR_SINGLE_LINE_RATIO * statistics.median(r['size'] for p in _body_line_records(spans).values() for r in p if r['cat'] == 'body')):.2f} lần dòng đơn."
    return [_verdict_from_fraction("FMT-LINESPACING-01", len(pairs), within, PROJECT_MIN_PITCH_PAIRS, headline, detail, [])]


_LIST_START = re.compile(r"^\s*(?:[+\-–—•*·▪]\s|\d+[.)]\s|\(?[a-zA-Z][.)]\s)")


def check_first_line_indent(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("FMT-INDENT-01")]
    pages = _body_line_records(spans)
    # left margin: the mode of x0 across CONTINUATION lines (a line right after a full-width line)
    cont_x0 = []
    for items0 in pages.values():
        items = [r for r in items0 if r["cat"] == "body"]
        if len(items) < 3:
            continue
        maxw = max(r["x1"] - r["x0"] for r in items)
        for a, b in zip(items, items[1:]):
            if a["x1"] - a["x0"] >= 0.9 * maxw and abs(a["x0"] - b["x0"]) < 3 and 5 < b["y"] - a["y"] < 60:
                cont_x0.append(round(b["x0"], 0))
    if len(cont_x0) < PROJECT_MIN_PITCH_PAIRS:
        return [_f("FMT-INDENT-01", UNK, "Không xác định được lề trái thân bài (quá ít dòng tiếp nối).")]
    left = statistics.mode(cont_x0)
    indents, ev = [], []
    for pg, items in pages.items():
        bodies = [r for r in items if r["cat"] == "body"]
        maxw = max((r["x1"] - r["x0"] for r in bodies), default=0)
        for i in range(1, len(items) - 1):
            prev, cur, nxt = items[i - 1], items[i], items[i + 1]
            if cur["cat"] != "body" or nxt["cat"] != "body":
                continue
            # the line ABOVE ends a (short) paragraph, OR is a heading/caption (not body text)
            boundary = prev["cat"] != "body" or prev["x1"] - prev["x0"] < 0.8 * maxw
            if (boundary and cur["y"] - prev["y"] <= 3.5 * LINE_SPACING_MULTIPLE * TNR_SINGLE_LINE_RATIO * cur["size"]
                    and cur["x1"] - cur["x0"] >= 0.85 * maxw - (cur["x0"] - left) and nxt["y"] - cur["y"] < 40
                    and abs(nxt["x0"] - left) < 6 and not cur["bullet"] and not _LIST_START.match(cur["text"])
                    and -1 <= cur["x0"] - left < 80):
                indents.append(cur["x0"] - left)
                if abs(cur["x0"] - left - FIRST_LINE_INDENT_PT) > INDENT_TOL_PT and len(ev) < 5:
                    ev.append(f"tr.{cur['page']}: lùi {cur['x0'] - left:.1f}pt — {cur['text'][:50]!r}")
    if not indents:
        return [_f("FMT-INDENT-01", UNK, "Không tìm thấy dòng đầu đoạn nào để đo độ lùi.")]
    within = sum(1 for x in indents if abs(x - FIRST_LINE_INDENT_PT) <= INDENT_TOL_PT)
    headline = (f"độ lùi dòng đầu đoạn trung vị {statistics.median(indents):.1f}pt, chuẩn 1 tab = {FIRST_LINE_INDENT_PT:g}pt, "
                f"dung sai ±{INDENT_TOL_PT}pt (lề trái {left:.1f}pt)")
    return [_verdict_from_fraction("FMT-INDENT-01", len(indents), within, PROJECT_MIN_INDENT_SAMPLES, headline, "", ev)]


# =============================================================================
# SUBSEC-DEPTH-01 -- subsections nested at most 3 levels deep
# =============================================================================
SUBSEC_MAX_DEPTH = 3   # "e.g. 4.1.2.1" (QĐ 2020, line 1348) -- overridden from check_subsection_depth.max_depth
                        # (added round 32, initially missing a module-level default value -- in round 33b, when
                        # reload_rubric_params() reads .get(key, CURRENT_VALUE) for a child rubric that doesn't
                        # reference this function, this value needs to already exist BEFORE the first call.
def check_subsection_depth(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("SUBSEC-DEPTH-01")]
    text = text_of(spans, {"heading", "body", "front_matter"})
    nums = sorted({m.group(1) for line in text.split("\n") if (m := _HEADING_NUM_RE.match(line.strip()))})
    if not nums:
        return [_f("SUBSEC-DEPTH-01", UNK, "Không tìm thấy tiểu mục đánh số nào.")]
    too_deep = [n for n in nums if len(n.split(".")) - 1 > SUBSEC_MAX_DEPTH]  # N.M.K.L = 3 cap duoi chuong
    deepest = max(len(n.split(".")) - 1 for n in nums)
    if too_deep:
        return [_f("SUBSEC-DEPTH-01", FAIL, f"{len(too_deep)} tiểu mục sâu hơn {SUBSEC_MAX_DEPTH} cấp (sâu nhất {deepest} cấp; quy định tối đa {SUBSEC_MAX_DEPTH}, "
                                             f"vd 4.1.2.1).", too_deep[:10])]
    return [_f("SUBSEC-DEPTH-01", PASS, f"{len(nums)} tiểu mục, sâu nhất {deepest} cấp (≤ {SUBSEC_MAX_DEPTH}).")]


# =============================================================================
# TABFIG-CITATION-01 -- a table/figure taken from another source must state that source (only the CAPTION is checked)
# =============================================================================
_SELF_SOURCE = re.compile(r"(?i)nguồn\s*:\s*(?:do\s+)?(?:tác giả|tự|sinh viên|nhóm)|tác giả tự|do (?:tác giả|nhóm) (?:vẽ|thực hiện)|"
                          r"source\s*:\s*(?:the\s+)?(?:author|own)|own (?:work|design)|by the author")
_EXTERNAL_MARK = re.compile(r"(?i)nguồn\s*:|source\s*:|adapted from|reproduced from|retrieved from|lấy từ|trích từ|©|internet|google")


def check_tabfig_source(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("TABFIG-CITATION-01")]
    page_of = {}
    for s in spans:
        if s["category"] == "caption" and _CAPTION_KIND.match(s["line_text"]):
            page_of.setdefault(s["line_text"], s["page"])
    caps = list(page_of)
    if not caps:
        return [_f("TABFIG-CITATION-01", UNK, "Không tìm thấy caption Hình/Bảng nào.")]
    incomplete, undeclared, declared = [], [], 0
    for c in caps:
        cited = bool(APA_CITATION_PATTERN.search(c) or LEGAL_DOC_PATTERN.search(c) or re.search(r"https?://|\[\d{1,3}\]", c))
        if cited or _SELF_SOURCE.search(c):
            declared += 1
        elif _EXTERNAL_MARK.search(c):
            incomplete.append(f"tr.{page_of[c]}: {c[:70]}")
        else:
            undeclared.append(f"tr.{page_of[c]}: {c[:70]}")
    if incomplete:
        return [_f("TABFIG-CITATION-01", FAIL, f"{len(incomplete)}/{len(caps)} caption ghi có nguồn ngoài ('Nguồn:', 'Source:', "
                                                f"'internet'…) nhưng KHÔNG kèm trích dẫn đầy đủ (Tác giả, Năm)/URL.", incomplete[:10])]
    if not undeclared:
        return [_f("TABFIG-CITATION-01", PASS, f"Cả {len(caps)} caption đều nêu nguồn (trích dẫn hoặc tự khai 'tác giả').")]
    # A FIXED LIMITATION (round 19, task 3): this HEAVY-severity clause can't be concluded automatically — see
    # eval/known_limits_2026-09-25.md. There's no reliable deterministic signal to tell a "self-made" figure/table
    # apart from one "taken from another source": a screenshot could be the team's own or from another website; a
    # vector diagram could be redrawn or copied; there's no OCR; a caption like "MERN Stack Visualized" suggests an
    # external source but doesn't prove it. So this returns "unverifiable" and LISTS EVERY figure/table with no
    # stated source (with its page) for the instructor to review themselves — rather than letting a heavy clause go
    # silently to "?".
    return [_f("TABFIG-CITATION-01", UNK, f"KHÔNG THỂ tự động kết luận (điều khoản mức nặng, giới hạn cố định của công cụ): {declared}/{len(caps)} caption nêu nguồn; "
                                           f"{len(undeclared)} hình/bảng KHÔNG nêu nguồn nào và công cụ không phân biệt được hình/bảng đó do tác giả tự làm hay lấy từ "
                                           f"nguồn khác. Giảng viên cần tự xem danh sách dưới đây (nếu là hình/bảng của người khác mà không trích dẫn: quy định nêu "
                                           f"chế tài).", undeclared)]


# =============================================================================
# APPENDIX-01 -- the appendix should not be longer than the main body
# =============================================================================
_APPENDIX_HEADING = re.compile(r"^\s*(?:PHỤ\s+LỤC|APPENDIX|APPENDICES)\b", re.IGNORECASE)


def check_appendix(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None or meta["back_matter"] is None:
        return [_f("APPENDIX-01", UNK, "Không xác định được phần nội dung chính hoặc dòng REFERENCES.")]
    main = content_page_count(doc)
    bp = meta["back_matter"][0]
    remainder = len(doc) - bp  # tu trang REFERENCES den het (kem trang REFERENCES)
    if remainder <= main:
        return [_f("APPENDIX-01", PASS, f"Từ trang REFERENCES tới hết tài liệu chỉ {remainder} trang ≤ phần chính {main} trang "
                                         f"— phụ lục (nếu có) không thể dày hơn.")]
    start = next((s["page"] for s in spans if s["category"] == "back_matter" and _APPENDIX_HEADING.match(s["line_text"])), None)
    if start is None:
        return [_f("APPENDIX-01", UNK, f"{remainder} trang sau REFERENCES > phần chính {main} trang nhưng không tìm thấy tiêu đề "
                                        f"PHỤ LỤC/APPENDIX để tách phụ lục khỏi danh mục.")]
    app_pages = len(doc) - start + 1
    if app_pages > main:
        return [_f("APPENDIX-01", FAIL, f"Phụ lục {app_pages} trang (từ trang {start}) DÀY HƠN phần chính {main} trang.")]
    return [_f("APPENDIX-01", PASS, f"Phụ lục {app_pages} trang ≤ phần chính {main} trang.")]


# =============================================================================
# REFLIST-LANG-01 / REFLIST-SORT-01 / REFLIST-FORMAT-* (7 source types)
# =============================================================================
_VI_CHARS = re.compile(r"[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]", re.IGNORECASE)
_TITLE_AFTER_YEAR = re.compile(r"\((?:[A-Za-zÀ-ỹ]+\.?\s+)?(?:19|20)\d{2}[a-z]?(?:,\s*[^()]{1,20})?\)\s*[.,]?\s*(.+)")


def _strip_accents(s):
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if not unicodedata.combining(c))


def _entry_lang(raw):
    m = _TITLE_AFTER_YEAR.search(raw)
    if not m:
        return None
    title = re.split(r"\.\s", m.group(1), maxsplit=1)[0]
    return "vi" if len(_VI_CHARS.findall(title)) >= 2 else "foreign"


_SURNAME_INITIAL = re.compile(r"^\s*([A-ZÀ-Ỹ][\wÀ-ỹ'’\-]*(?:\s[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]*)*)\s*,\s+[A-ZÀ-Ỹ]\.")
_ORG_AUTHOR = re.compile(r"^\s*([^()]+?)\s*[.,]?\s*\((?:19|20)\d{2}")


def _sort_key(raw):
    m = _SURNAME_INITIAL.match(raw)
    if m:
        return _strip_accents(m.group(1)).casefold()
    m = _ORG_AUTHOR.match(raw)
    if m and "," not in m.group(1) and not re.search(r"\b[A-Z]\.", m.group(1)) and len(m.group(1).split()) >= 2:
        return _strip_accents(m.group(1)).casefold()
    return None


def _non_legal_entries(doc):
    entries, method, has_section = reference_entries(doc)
    return [e for e in entries if not LEGAL_DOC_PATTERN.search(e)], has_section


def check_reference_language_blocks(doc):
    entries, has_section = _non_legal_entries(doc)
    if not has_section or len(entries) < 3:
        return [_f("REFLIST-LANG-01", UNK, "Không đủ mục tham khảo (< 3) để kiểm việc xếp riêng theo ngôn ngữ.")]
    langs = [(_entry_lang(e), e) for e in entries]
    seq = [l for l, _ in langs if l]
    if len(seq) < 3:
        return [_f("REFLIST-LANG-01", UNK, "Không xác định được ngôn ngữ (tiêu đề tài liệu) của ≥3 mục.")]
    runs = 1 + sum(1 for a, b in zip(seq, seq[1:]) if a != b)
    distinct = len(set(seq))
    summary = f"{seq.count('vi')} mục tiếng Việt, {seq.count('foreign')} mục nước ngoài, {runs} khối liên tiếp"
    if runs == distinct:
        return [_f("REFLIST-LANG-01", PASS, f"Tài liệu xếp riêng theo ngôn ngữ: {summary}.")]
    return [_f("REFLIST-LANG-01", FAIL, f"Tiếng Việt và tiếng nước ngoài đan xen nhau, không tách khối: {summary} "
                                        f"(cần {distinct}).", ["".join(("V" if l == "vi" else "F") for l in seq)])]


def check_reference_sorted(doc):
    entries, has_section = _non_legal_entries(doc)
    if not has_section or len(entries) < 2:
        return [_f("REFLIST-SORT-01", UNK, "Không đủ mục tham khảo để kiểm thứ tự ABC.")]
    groups = defaultdict(list)
    bad, keyed_all, judged = [], True, 0
    for e in entries:
        lang = _entry_lang(e)
        if lang:
            groups[lang].append(e)
        else:
            keyed_all = False  # no "(Year)." -> the language block / sort key can't be determined
    for lang, es in groups.items():
        keys = [(_sort_key(e), e) for e in es]
        if any(k is None for k, _ in keys):
            keyed_all = False
        seq = [(k, e) for k, e in keys if k is not None]
        for (ka, ea), (kb, eb) in zip(seq, seq[1:]):
            judged += 1
            if ka > kb:
                bad.append(f"[{lang}] '{ea[:35]}' đứng trước '{eb[:35]}'")
    if bad:
        return [_f("REFLIST-SORT-01", FAIL, f"{len(bad)} cặp mục liên tiếp KHÔNG xếp ABC theo họ tác giả (so sánh bỏ dấu, "
                                             f"trong từng khối ngôn ngữ).", bad[:8])]
    if judged and keyed_all:
        return [_f("REFLIST-SORT-01", PASS, f"Mọi mục ({len(entries)}) xếp đúng ABC theo họ tác giả trong từng khối ngôn ngữ.")]
    return [_f("REFLIST-SORT-01", UNK, f"Không thấy cặp nào sai ({judged} cặp so sánh được) nhưng {sum(1 for e in entries if _sort_key(e) is None)} "
                                        f"mục không lấy được họ tác giả (dạng 'Họ, T.' hoặc tên tổ chức) nên chưa chứng minh được cả danh mục đúng thứ tự.")]


_YEAR_HDR = re.compile(r"\((?:[A-Za-zÀ-ỹ]+\.?\s+)?(?:19|20)\d{2}[a-z]?(?:,\s*[^()]{1,20})?\)")
_PLACE_PUB = re.compile(r"[A-ZÀ-Ỹ][\wÀ-ỹ\-]+(?:,\s*[A-ZÀ-Ỹ][\wÀ-ỹ .\-]+)?:\s+[A-ZÀ-Ỹ0-9][^.:]*\.?\s*$")
_PAGES = re.compile(r"\d+\s*[-–]\s*\d+")
_EDS = re.compile(r"\((?:Ed|Eds|Biên tập)\.?\)")
_PUB_KEYWORD = re.compile(r"\b(?:Press|Publisher|Publishing|Books|Nxb|NXB|Nhà xuất bản)\b")


# 1.2.0: an entry with a DOI is a published work cited with its identifier, not an internet source
_HAS_DOI = re.compile(r"(?i)\bdoi\.org/10\.|\bdoi:\s*10\.|\bdoi\s+10\.")


def _ref_type(raw):
    if re.search(r"https?://", raw) and not _HAS_DOI.search(raw):
        return "internet"
    if re.search(r"(?i)unpublished|luận án|luận văn|thesis|dissertation", raw):
        return "thesis"
    if _EDS.search(raw):
        return "conference" if re.search(r"(?i)proceedings|conference|symposium|workshop|kỷ yếu|hội nghị|proc\.", raw) else "chapter"
    if re.search(r"(?i)\b(?:in|trong)\b[^.]{0,120}(?:proceedings|conference|symposium|workshop|kỷ yếu|hội nghị)[^.]{0,200}\(pp?\.", raw):
        return "conference"   # a conference paper without editors (the Ed. field is still missing -> caught by the required-field check)
    if re.search(r"\b\d+\s*\(\d+[A-Za-z]?\)|\bVol\.|Tập\s+\d+|Tạp chí|\b\d+,\s*no\.\s*\d+", raw):
        return "journal"
    m = _ORG_AUTHOR.match(raw)
    if m and "," not in m.group(1) and not re.search(r"\b[A-Z]\.", m.group(1)) and len(m.group(1).split()) >= 2:
        return "org"
    if _PUB_KEYWORD.search(raw):
        return "book"
    return None


def _title_ok(raw):
    m = _TITLE_AFTER_YEAR.search(raw)
    return bool(m and len(re.split(r"\.\s", m.group(1), maxsplit=1)[0].strip()) >= 3)


# A validator table keyed by FIELD NAME (field_key) -- the CHECK FUNCTIONS stay as-is, not parameterized (round 33,
# task 1: only the "required fields" per source type were split out into the rubric, see
# check_reference_formats.ref_format_required_fields in rubric_params_registry.json).
_REF_FIELD_VALIDATORS = {
    "year": lambda r: bool(_YEAR_HDR.search(r)),
    "title": _title_ok,
    "place_pub": lambda r: bool(_PLACE_PUB.search(r)),
    # checks that volume/issue INFORMATION is present (any notation); the parenthesis notation itself is
    # REFLIST-APA-STYLE-01's job, not double-counted here
    "volume_issue": lambda r: bool(re.search(r"\d+\s*\(\d+[A-Za-z]?\)|Vol\.\s*\d+|\b\d+,\s*no\.\s*\d+", r)),
    "pages": lambda r: bool(_PAGES.search(r)),
    "editors": lambda r: bool(_EDS.search(r)),
    "pp_pages": lambda r: bool(re.search(r"\(pp\.\s*" + _PAGES.pattern, r)),
    "thesis_genre": lambda r: bool(re.search(r"\((?:Unpublished|Luận|Master|Doctoral|PhD|Bachelor)[^)]*\)", r, re.I)),
    "thesis_institution": lambda r: bool(re.search(r"(?i)University|Institute|College|Trường|Đại học|Viện",
                                                    r.split(")", 2)[-1] if r.count(")") >= 2 else r)),
    "thesis_country": lambda r: bool(re.search(r",\s*[A-ZÀ-Ỹ][\wÀ-ỹ ]+\.?\s*$", r)),
    "internet_access": lambda r: bool(re.search(r"(?i)Retrieved|Accessed|Truy cập", r)),
    "internet_url": lambda r: bool(re.search(r"https?://", r)),
}
# Structure: (clause_id, source-type label) -- NOT parameterized (not a "value" that changes per rubric, it's a fixed source-type list).
_REF_FORMAT_META = {
    "book": ("REFLIST-FORMAT-BOOK-01", "sách"),
    "journal": ("REFLIST-FORMAT-JOURNAL-01", "bài báo tạp chí"),
    "chapter": ("REFLIST-FORMAT-CHAPTER-01", "chương sách"),
    "conference": ("REFLIST-FORMAT-CONFERENCE-01", "kỷ yếu hội nghị"),
    "thesis": ("REFLIST-FORMAT-THESIS-01", "khóa luận/luận văn"),
    "org": ("REFLIST-FORMAT-ORG-01", "tổ chức làm tác giả"),
    "internet": ("REFLIST-FORMAT-INTERNET-01", "tài liệu internet"),
}
# The default is IDENTICAL to the field list before round 33 (keeps the byte gate) -- overridden by reload_rubric_params() from the rubric.
REF_FORMAT_REQUIRED_FIELDS = {
    "book": [("year", "(Năm)"), ("title", "tên sách"), ("place_pub", "Nơi xuất bản: Nhà xuất bản")],
    "journal": [("year", "(Năm)"), ("title", "tên bài"), ("volume_issue", "Volume(Số)"), ("pages", "số trang")],
    "chapter": [("year", "(Năm)"), ("title", "tên chương"), ("editors", "biên tập viên (Ed.)"),
                ("pp_pages", "(pp. trang)"), ("place_pub", "Nơi xuất bản: Nhà xuất bản")],
    "conference": [("year", "(Năm)"), ("title", "tên bài báo cáo"), ("editors", "biên tập viên (Ed.)"),
                   ("pp_pages", "(pp. trang)"), ("place_pub", "Nơi xuất bản: Nhà xuất bản")],
    "thesis": [("year", "(Năm)"), ("title", "tên luận văn"), ("thesis_genre", "(Thể loại)"),
              ("thesis_institution", "cơ sở đào tạo"), ("thesis_country", "quốc gia")],
    "org": [("year", "(Năm)"), ("title", "tên tài liệu"), ("place_pub", "Nơi xuất bản: Nhà xuất bản")],
    "internet": [("year", "(Năm)"), ("title", "tên tài liệu"), ("internet_access", "thời gian truy cập"),
                ("internet_url", "đường dẫn")],
}


def _build_ref_format_specs(required_fields):
    return {t: (_REF_FORMAT_META[t][0], _REF_FORMAT_META[t][1],
               [(label, _REF_FIELD_VALIDATORS[key]) for key, label in fields])
            for t, fields in required_fields.items()}


REF_FORMAT_SPECS = _build_ref_format_specs(REF_FORMAT_REQUIRED_FIELDS)


def check_reference_formats(doc):
    entries, has_section = _non_legal_entries(doc)
    _, method, _ = reference_entries(doc)
    # Required fields are an APA-style notion: they only make sense when the reference list was split reliably
    # (not via line_fallback) and at least 1 entry is in the APA "(Year)" form. An IEEE list is already caught by REFLIST-STYLE.
    apa_like = sum(1 for e in entries if _YEAR_HDR.search(e))
    if method is None or not entries:
        return [_f(cid, NA, "Không có Danh mục tham khảo để kiểm (việc vắng danh mục đã tính ở STRUCT13-REFLIST-01).")
                for cid, _, _ in REF_FORMAT_SPECS.values()]
    if method == "line_fallback":
        return [_f(cid, UNK, "Danh mục chỉ tách được theo từng dòng (line_fallback), ranh giới mục không đáng tin nên "
                             "không xác định được trường bắt buộc.") for cid, _, _ in REF_FORMAT_SPECS.values()]
    if apa_like == 0:
        return [_f(cid, NA, "Danh mục không theo dạng APA (không mục nào có '(Năm)') nên trường bắt buộc kiểu APA không có "
                            "đối tượng để kiểm; vi phạm kiểu trình bày đã tính ở REFLIST-APA-STYLE-01.")
                for cid, _, _ in REF_FORMAT_SPECS.values()]
    by_type = defaultdict(list)
    for e in entries:
        t = _ref_type(e)
        if t:
            by_type[t].append(e)
    out = []
    for t, (cid, label, fields) in REF_FORMAT_SPECS.items():
        es = by_type.get(t, [])
        if not es:
            n_untyped = sum(1 for e in entries if _ref_type(e) is None)
            dist = ", ".join(f"{k}={len(v)}" for k, v in by_type.items()) or "không loại nào"
            if n_untyped:
                out.append(_f(cid, UNK, f"Chưa thấy mục loại {label}, nhưng {n_untyped}/{len(entries)} mục không nhận dạng được "
                                        f"loại nguồn nên không loại trừ được (đã nhận dạng: {dist})."))
            else:
                out.append(_f(cid, NA, f"Cả {len(entries)} mục đều đã nhận dạng loại ({dist}), không mục nào là {label} — "
                                       f"không có đối tượng để kiểm."))
            continue
        missing = [f"{e[:45]}…: thiếu {', '.join(n for n, ok in fields if not ok(e))}" for e in es if any(not ok(e) for _, ok in fields)]
        if missing:
            out.append(_f(cid, FAIL, f"{len(missing)}/{len(es)} mục {label} thiếu trường bắt buộc "
                                     f"({', '.join(n for n, _ in fields)}).", missing[:6]))
        else:
            out.append(_f(cid, PASS, f"Cả {len(es)} mục {label} đủ trường bắt buộc ({', '.join(n for n, _ in fields)})."))
    return out




# =============================================================================
# BATCH 4 (5th feedback round, task 5): PAGESIZE, TABLE-ORIENT, AUTHOR-COUNT, INTEXT-FORMAT, LONGQUOTE,
# REFLIST-STRUCTURE, LEGALDOC-FORMAT, COVER, SUBCOVER
# =============================================================================
_TABFIG_LINE = re.compile(r"(?m)^\s*(?:Hình|Bảng|Figure|Table)\s+(?:[A-Z]\.)?\d")


def _page_has_tabfig(page):
    if _TABFIG_LINE.search(page.get_text("text")) or page.get_images():
        return True
    try:
        return bool(page.find_tables().tables)
    except Exception:
        return False


def check_page_size(doc):
    tol = PAGE_SIZE_TOL_PT
    bad, land, plain_land = [], [], []
    for i, page in enumerate(doc):
        w, h = page.rect.width, page.rect.height
        if abs(w - A4_PT[0]) <= tol and abs(h - A4_PT[1]) <= tol:
            continue
        if abs(w - A4_PT[1]) <= tol and abs(h - A4_PT[0]) <= tol:
            land.append(i + 1)
            if not _page_has_tabfig(page):
                plain_land.append(f"tr.{i + 1}: A4 nằm ngang, không có bảng/hình")
            continue
        bad.append(f"tr.{i + 1}: {w:.1f}×{h:.1f}pt = {w / 72 * 25.4:.0f}×{h / 72 * 25.4:.0f}mm")
    head = f"A4 = 210×297mm = {A4_PT[0]:.1f}×{A4_PT[1]:.1f}pt, dung sai ±{tol}pt"
    if bad or plain_land:
        return [_f("FMT-PAGESIZE-01", FAIL, f"{len(bad)} trang sai khổ giấy, {len(plain_land)} trang A4 nằm ngang không chứa bảng/hình "
                                             f"(quy định: A4 chiều đứng); {head}.", (bad + plain_land)[:8])]
    n = len(doc)
    extra = f"; {len(land)} trang nằm ngang chứa bảng/hình (xem TABLE-ORIENT-01)" if land else ""
    return [_f("FMT-PAGESIZE-01", PASS, f"Cả {n} trang đều A4 ({head}){extra}.")]


def check_table_orientation(doc):
    spans, meta = _classified(doc)
    start = meta["content_start"] or 0
    wrong, right, undecidable = [], [], []
    for i in range(start, len(doc)):
        page = doc[i]
        if page.rect.width > page.rect.height:
            if _page_has_tabfig(page):
                undecidable.append(i + 1)
            continue
        up = down = 0
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                dx, dy = l["dir"]
                n = sum(len(x["text"].strip()) for x in l["spans"])
                if abs(dx) < 0.2 and abs(dy) > 0.9:
                    if dy < 0:
                        up += n   # text runs bottom to top: letter tops face the page's LEFT
                    else:
                        down += n
        if up + down >= 40:
            (right if up > down else wrong).append(i + 1)
    if wrong:
        return [_f("FMT-TABLE-ORIENT-01", FAIL, f"{len(wrong)} trang có bảng/hình xoay ngang nhưng đầu bảng ở lề PHẢI của trang "
                                                 f"(chữ chạy từ trên xuống; quy định: đầu bảng ở lề trái).", [f"tr.{p}" for p in wrong[:8]])]
    if undecidable:
        return [_f("FMT-TABLE-ORIENT-01", UNK, f"{len(undecidable)} trang khổ ngang có bảng/hình (tr.{undecidable[:6]}): PDF không cho "
                                                f"biết chiều xoay khi in nên không xác định được đầu bảng ở lề nào.")]
    if right:
        return [_f("FMT-TABLE-ORIENT-01", PASS, f"{len(right)} trang có nội dung xoay ngang, đều có đầu bảng ở lề trái "
                                                 f"(chữ chạy từ dưới lên).", [f"tr.{p}" for p in right[:8]])]
    return [_f("FMT-TABLE-ORIENT-01", NA, "Không có trang nào trình bày bảng/hình theo chiều ngang (không có chữ xoay, không có trang "
                                          "khổ ngang) — điều khoản chỉ áp dụng 'nếu có'.")]


def _body_citation_text(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return None
    return re.sub(r"\s+", " ", text_of(spans, {"body", "heading", "caption", "table"}))


_SURNAME = r"[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+"
_NARRATIVE_3PLUS = re.compile(rf"\b({_SURNAME}(?:,\s*{_SURNAME})+),?\s+(?:và|and|&)\s+({_SURNAME})\s*\((?:19|20)\d{{2}}[a-z]?\)")
_NARRATIVE_ANY = re.compile(rf"\b{_SURNAME}(?:(?:,\s*{_SURNAME})*,?\s+(?:và|and|&)\s+{_SURNAME}|\s+và cộng sự|\s+et al\.?)?\s*\((?:19|20)\d{{2}}[a-z]?\)")


def check_author_count(doc):
    text = _body_citation_text(doc)
    if text is None:
        return [_no_content_start("CITE-AUTHOR-COUNT-01")]
    n_all = len(_NARRATIVE_ANY.findall(text))
    bad = [m.group() for m in _NARRATIVE_3PLUS.finditer(text)]
    if bad:
        return [_f("CITE-AUTHOR-COUNT-01", FAIL, f"{len(bad)}/{max(n_all, len(bad))} trích dẫn dạng 'Họ (Năm)' liệt kê ≥3 tác giả "
                                                  f"(quy định: ≥3 tác giả viết 'Họ tác giả 1 và cộng sự (Năm)').", bad[:8])]
    if n_all == 0:
        return [_f("CITE-AUTHOR-COUNT-01", NA, "Không có trích dẫn dạng 'Họ (Năm)' trong thân bài (chỉ áp dụng cho cách trích trong câu).")]
    return [_f("CITE-AUTHOR-COUNT-01", PASS, f"{n_all} trích dẫn dạng 'Họ (Năm)' đều dùng 1 tác giả, 2 tác giả hoặc 'và cộng sự'; "
                                              f"không trích nào liệt kê ≥3 tác giả (chỉ xét họ 1 từ).")]


_PAREN_GROUP = re.compile(r"\(([^()]{6,300})\)")
_YEAR_TOKEN = re.compile(r"(?<!\d)((?:19|20)\d{2})[a-z]?(?!\d)")
_COMMA_JOINED = re.compile(r"(?:19|20)\d{2}[a-z]?\s*,\s*[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+[^;]*?(?:19|20)\d{2}")
_SINGLE_CITE = re.compile(rf"^\s*{_SURNAME}[^;()]*?,\s*(?:19|20)\d{{2}}[a-z]?\s*$")


def check_intext_format(doc):
    text = _body_citation_text(doc)
    if text is None:
        return [_no_content_start("CITE-INTEXT-FORMAT-01")]
    bad, multi, single = [], 0, 0
    for m in _PAREN_GROUP.finditer(text):
        g = m.group(1)
        years = _YEAR_TOKEN.findall(g)
        if not years or not re.match(r"\s*[A-ZÀ-Ỹ]", g):
            continue
        segs = [x for x in g.split(";") if _YEAR_TOKEN.search(x)]
        if len(segs) >= 2:
            multi += 1
            firsts = [int(_YEAR_TOKEN.search(x).group(1)) for x in segs]
            if firsts != sorted(firsts):
                bad.append(f"({g[:70]}) — không theo thứ tự năm xuất bản")
            elif any(_COMMA_JOINED.search(x) for x in segs):
                bad.append(f"({g[:70]}) — có nhiều tài liệu ngăn bằng dấu phẩy, phải là dấu chấm phẩy")
        elif _COMMA_JOINED.search(g):
            multi += 1
            bad.append(f"({g[:70]}) — nhiều tài liệu ngăn bằng dấu phẩy, phải là dấu chấm phẩy")
        elif _SINGLE_CITE.match(g):
            single += 1
    if bad:
        return [_f("CITE-INTEXT-FORMAT-01", FAIL, f"{len(bad)} nhóm trích dẫn nhiều tài liệu trong cùng ngoặc đơn sai quy cách "
                                                    f"(phải cách nhau dấu chấm phẩy, theo thứ tự năm xuất bản).", bad[:8])]
    if multi + single == 0:
        return [_f("CITE-INTEXT-FORMAT-01", NA, "Không có trích dẫn dạng ngoặc đơn '(Tác giả, Năm)' trong thân bài.")]
    return [_f("CITE-INTEXT-FORMAT-01", PASS, f"{multi} nhóm nhiều tài liệu (dấu chấm phẩy, đúng thứ tự năm) và {single} trích dẫn "
                                               f"đơn '(Tác giả, Năm)' đều đúng quy cách.")]


PROJECT_LONGQUOTE_WORDS = 40      # "trích dẫn dài" (long quotation) -- the regulation gives no number; 40 words is APA's block-quote threshold (the project's choice)
LONGQUOTE_INDENT_PT = 2 * CM      # "lùi vào thêm 2 cm" (indented a further 2 cm)
PROJECT_QUOTE_MIN_INDENT_PT = 10  # italic lines indented ≥10pt from the left margin, ≥2 consecutive lines => treated as a block quote (set by the project)
_QUOTED = re.compile(r"[“\"]([^”\"]+)[”\"]")


def check_long_quote(doc):
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [_no_content_start("CITE-LONGQUOTE-01")]
    body = re.sub(r"\s+", " ", text_of(spans, {"body"}))
    inline = [q for q in _QUOTED.findall(body) if len(q.split()) >= PROJECT_LONGQUOTE_WORDS]
    lines = {}
    for x in spans:
        if x["category"] == "body":
            b = lines.setdefault(x["line_id"], {"x0": x["bbox"][0], "it": True, "text": x["line_text"], "page": x["page"], "y": x["bbox"][1]})
            b["x0"] = min(b["x0"], x["bbox"][0])
            b["it"] = b["it"] and bool(x["flags"] & 2)
    if not lines:
        return [_f("CITE-LONGQUOTE-01", UNK, "Không có dòng thân bài nào để xét.")]
    left = statistics.mode(round(b["x0"]) for b in lines.values() if not b["it"])
    ordered = sorted(lines.values(), key=lambda b: (b["page"], b["y"]))
    blocks, cur = [], []
    for b in ordered:
        if b["it"] and b["x0"] - left >= PROJECT_QUOTE_MIN_INDENT_PT:
            cur.append(b)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    blocks = [bl for bl in blocks if len(bl) >= 2]
    problems = []
    for q in inline:
        problems.append(f"trích dài {len(q.split())} từ nằm ngay trong đoạn văn, chưa tách đoạn riêng: “{q[:50]}…”")
    for bl in blocks:
        ind = statistics.median(b["x0"] - left for b in bl)
        txt = " ".join(b["text"] for b in bl)
        why = []
        if abs(ind - LONGQUOTE_INDENT_PT) > INDENT_TOL_PT:
            why.append(f"lùi {ind:.1f}pt, chuẩn 2cm = {LONGQUOTE_INDENT_PT:.1f}pt ±{INDENT_TOL_PT}pt")
        if re.match(r"^\s*[“\"]", txt) or re.search(r"[”\"]\s*$", txt):
            why.append("có dấu ngoặc kép ở đầu/cuối (quy định: không dùng)")
        if why:
            problems.append(f"khối trích tr.{bl[0]['page']}: " + "; ".join(why))
    if problems:
        return [_f("CITE-LONGQUOTE-01", FAIL, f"{len(problems)} trích dẫn dài sai quy cách (ngưỡng 'dài' = {PROJECT_LONGQUOTE_WORDS} từ, "
                                               f"dự án đặt theo APA).", problems[:8])]
    if not blocks:
        return [_f("CITE-LONGQUOTE-01", NA, f"Không có trích dẫn dài (≥{PROJECT_LONGQUOTE_WORDS} từ trong ngoặc kép, hoặc khối nghiêng lùi vào) "
                                            f"trong thân bài.")]
    return [_f("CITE-LONGQUOTE-01", PASS, f"{len(blocks)} khối trích dẫn dài đều tách đoạn riêng, in nghiêng, lùi 2cm ±{INDENT_TOL_PT}pt, "
                                           f"không có ngoặc kép.")]


# The default is IDENTICAL to before round 33b (keeps the byte gate) -- overridden from check_reflist_structure.legal_section_heading.
LEGAL_SECTION_HEADING = r"văn bản quy phạm pháp luật"
_LEGAL_HEAD = re.compile(r"(?i)^\s*" + LEGAL_SECTION_HEADING + r"\s*$")


def check_reflist_structure(doc):
    spans, meta = _classified(doc)
    if meta["back_matter"] is None:
        return [_f("REFLIST-STRUCTURE-01", NA, "Không có Danh mục tham khảo (việc vắng danh mục đã tính ở STRUCT13-REFLIST-01).")]
    lines = [l.strip() for l in text_of(spans, {"back_matter"}).split("\n") if l.strip()]
    head_idx = next((i for i, l in enumerate(lines) if _LEGAL_HEAD.match(l)), None)
    legal_idx = [i for i, l in enumerate(lines) if LEGAL_DOC_PATTERN.search(l)]
    if not legal_idx:
        return [_f("REFLIST-STRUCTURE-01", NA, "Danh mục không có văn bản quy phạm pháp luật nào (mục này 'nếu có') — không có gì để kiểm.")]
    if head_idx is None or head_idx > legal_idx[0]:
        return [_f("REFLIST-STRUCTURE-01", FAIL, f"Có {len(legal_idx)} văn bản quy phạm pháp luật trong danh mục nhưng KHÔNG có tiêu đề mục "
                                                  f"'Văn bản quy phạm pháp luật' đứng trước chúng.", [lines[i][:80] for i in legal_idx[:4]])]
    other = [i for i in range(len(lines)) if i > head_idx and i not in legal_idx and _entry_lang(lines[i]) and i < legal_idx[-1]]
    if other:
        return [_f("REFLIST-STRUCTURE-01", FAIL, "Tài liệu tham khảo thường xen giữa các văn bản quy phạm pháp luật (phải tách 2 mục).",
                   [lines[i][:80] for i in other[:4]])]
    return [_f("REFLIST-STRUCTURE-01", PASS, f"Có tiêu đề 'Văn bản quy phạm pháp luật' đứng trước {len(legal_idx)} văn bản, "
                                              f"không có tài liệu khác xen giữa.")]


# The default is IDENTICAL to before round 33b (keeps the byte gate) -- overridden from check_legal_format.law_format_pattern/sublaw_format_pattern.
LAW_FORMAT_PATTERN = r"^\s*(?:Luật|Bộ luật)\s+[^()]+\((?:Luật|Bộ luật)\s+số\s+[^)]+\)\s+ngày\s+\d{1,2}/\d{1,2}/\d{4}"
SUBLAW_FORMAT_PATTERN = r"^\s*(?:Nghị định|Thông tư(?: liên tịch)?|Quyết định|Nghị quyết|Chỉ thị|Pháp lệnh)\s+số\s+\S+\s+của\s+.+?\s+ngày\s+\d{1,2}/\d{1,2}/\d{4}"
_LAW = re.compile(LAW_FORMAT_PATTERN)
_SUBLAW = re.compile(SUBLAW_FORMAT_PATTERN)


def check_legal_format(doc):
    entries, method, has_section = reference_entries(doc)
    legal = [e.strip() for e in entries if LEGAL_DOC_PATTERN.search(e)]
    if not legal:
        return [_f("LEGALDOC-FORMAT-01", NA, "Danh mục không có văn bản quy phạm pháp luật nào — không có gì để kiểm.")]
    bad, unsure = [], 0
    for e in legal:
        is_law = bool(re.match(r"^\s*(?:Luật|Bộ luật)\b", e))
        ok = bool(_LAW.match(e)) if is_law else bool(_SUBLAW.match(e))
        if ok:
            continue
        if e.rstrip().endswith((".", "…")) or re.search(r"\d{4}\s*$", e):
            miss = ("ngày ban hành" if not re.search(r"ngày\s+\d{1,2}/\d{1,2}/\d{4}", e) else "") or \
                   ("cơ quan ban hành ('của …')" if not is_law and " của " not in e else "") or "khuôn dạng chung"
            bad.append(f"{e[:60]}…: thiếu/sai {miss}")
        else:
            unsure += 1
    if bad:
        return [_f("LEGALDOC-FORMAT-01", FAIL, f"{len(bad)}/{len(legal)} văn bản quy phạm pháp luật sai khuôn dạng quy định "
                                                f"(Luật: 'Tên (Luật số …) ngày d/m/yyyy'; dưới luật: 'Loại số … của <cơ quan> ngày d/m/yyyy').", bad[:6])]
    if unsure:
        return [_f("LEGALDOC-FORMAT-01", UNK, f"{unsure}/{len(legal)} mục pháp luật không kết thúc rõ ràng (có thể bị xuống dòng) nên không kiểm được.")]
    return [_f("LEGALDOC-FORMAT-01", PASS, f"Cả {len(legal)} văn bản quy phạm pháp luật đúng khuôn dạng quy định.")]


def _fold(t):
    return re.sub(r"\s+", " ", _strip_accents(t)).upper().strip()


# The default is IDENTICAL to before round 33 (keeps the byte gate) -- overridden by reload_rubric_params() from the rubric (check_cover.cover_lines_en/vi).
COVER_EN = [(r"VIETNAM GENERAL CONFEDERATION OF LABOUR", "dòng 'VIETNAM GENERAL CONFEDERATION OF LABOUR'"),
            (r"TON DUC THANG UNIVERSITY", "dòng 'TON DUC THANG UNIVERSITY'"),
            (r"FACULTY OF", "dòng 'FACULTY OF …'"),
            (r"THESIS|PROJECT", "dòng loại công trình ('UNDERGRADUATE THESIS OF' / đồ án: PROJECT)"),
            (r"HO CHI MINH CITY,? (?:YEAR )?(?:19|20)\d\d", "dòng 'HO CHI MINH CITY, <năm>'")]
COVER_VI = [(r"TONG LIEN DOAN LAO DONG VIET NAM", "dòng 'TỔNG LIÊN ĐOÀN LAO ĐỘNG VIỆT NAM'"),
            (r"TRUONG DAI HOC TON DUC THANG", "dòng 'TRƯỜNG ĐẠI HỌC TÔN ĐỨC THẮNG'"),
            (r"KHOA \w", "dòng 'KHOA …'"),
            (r"KHOA LUAN|DO AN", "dòng 'KHÓA LUẬN/ĐỒ ÁN TỐT NGHIỆP'"),
            (r"THANH PHO HO CHI MINH,? (?:NAM )?(?:19|20)\d\d", "dòng 'THÀNH PHỐ HỒ CHÍ MINH, NĂM <năm>'")]
# A line specific to the SECONDARY cover page (template 2/2E, only check_subcover uses this extra) -- overridden from check_subcover.subcover_extra_en/vi.
SUBCOVER_EXTRA_EN = (r"ADVISED BY", "dòng 'Advised by'")
SUBCOVER_EXTRA_VI = (r"NGUOI HUONG DAN", "dòng 'Người hướng dẫn'")


# A fixed template line where a SPELLING / LANGUAGE-VARIANT difference (LABOR vs LABOUR) is only a minor deviation
# (a recommendation), not a missing line. Overridden from check_cover.cover_lenient.
COVER_LENIENT = {r"VIETNAM GENERAL CONFEDERATION OF LABOUR": r"VIETNAM GENERAL CONFEDERATION OF LABOU?R"}
SEV_HEAVY, SEV_MUST, SEV_SOFT = "nặng", "bắt buộc", "khuyến nghị / lệch nhẹ"


def _cover_finding(cid, what, miss, soft, note):
    """FAIL with a severity: a missing fixed line -> the clause's level (mandatory); only a spelling deviation -> recommended/slight deviation."""
    parts = []
    if miss:
        parts.append(f"thiếu {len(miss)} dòng cố định: {'; '.join(miss)}")
    if soft:
        parts.append(f"lệch chính tả/biến thể ngôn ngữ so với dòng cố định của Mẫu (ví dụ 'LABOR' thay vì 'LABOUR'): {'; '.join(soft)}")
    f = _f(cid, FAIL, f"{what} " + "; ".join(parts) + f". ({note})", miss + soft)
    if not miss:
        f["severity_override"] = SEV_SOFT
    return f


def _cover_check(doc, page_candidates, sub_marker):
    """Checks the FIXED LINES of Template 1/1E (cover) or Template 2/2E (sub-cover). Only checks the fixed lines' content -- font
    size (14/24/22/20pt) and position are NOT checked yet (declared in the registry)."""
    if not page_candidates:
        return None
    best = None
    for pi in page_candidates:
        if pi >= len(doc):
            continue
        txt = doc[pi].get_text("text")
        folded = _fold(txt)
        if len(txt.strip()) < 40:
            best = best or ("image", pi)
            continue
        lang = "en" if "TON DUC THANG" in folded and "UNIVERSITY" in folded else "vi" if "TRUONG DAI HOC" in folded else None
        if lang is None:
            continue
        req = COVER_EN if lang == "en" else COVER_VI
        req = req + ([SUBCOVER_EXTRA_EN] if lang == "en" else [SUBCOVER_EXTRA_VI]) if sub_marker else req
        miss, soft = [], []
        for key, lab in req:
            if re.search(key, folded):
                continue
            if key in COVER_LENIENT and re.search(COVER_LENIENT[key], folded):
                soft.append(lab)   # a spelling/language-variant deviation from the Template's fixed line -> SLIGHT DEVIATION level
            else:
                miss.append(lab)
        return pi, lang, miss, soft
    return best or ("nocover", None)


def check_cover(doc):
    r = _cover_check(doc, [0], False)
    if r is None or r[0] == "image":
        return [_f("STRUCT13-COVER-01", UNK, "Trang 1 gần như không có text (bìa có thể là ảnh) — không đọc được nội dung bìa.")]
    if len(r) == 2:
        return [_f("STRUCT13-COVER-01", FAIL, "Trang 1 có text nhưng không phải bìa theo Mẫu 1/1E (không có 'TON DUC THANG UNIVERSITY' "
                                               "hoặc 'TRƯỜNG ĐẠI HỌC TÔN ĐỨC THẮNG').")]
    pi, lang, miss, soft = r
    if miss or soft:
        return [_cover_finding("STRUCT13-COVER-01", f"Bìa chính (Mẫu {'1E' if lang == 'en' else '1'})", miss, soft,
                               "Chỉ kiểm nội dung dòng cố định, chưa kiểm cỡ chữ/vị trí.")]
    return [_f("STRUCT13-COVER-01", PASS, f"Bìa chính (Mẫu {'1E' if lang == 'en' else '1'}) có đủ các dòng cố định. "
                                           f"(Chỉ kiểm nội dung dòng cố định, chưa kiểm cỡ chữ/vị trí.)")]


def check_subcover(doc):
    r = _cover_check(doc, [1, 2], True)
    if r is None or r[0] == "image":
        return [_f("STRUCT13-SUBCOVER-01", UNK, "Trang 2-3 gần như không có text (bìa phụ có thể là ảnh) — không đọc được.")]
    if len(r) == 2:
        return [_f("STRUCT13-SUBCOVER-01", FAIL, "Trang 2-3 có text nhưng không có trang bìa phụ theo Mẫu 2/2E.")]
    pi, lang, miss, soft = r
    if miss or soft:
        return [_cover_finding("STRUCT13-SUBCOVER-01", f"Bìa phụ (tr.{pi + 1}, Mẫu {'2E' if lang == 'en' else '2'})", miss, soft,
                               "Chỉ kiểm nội dung dòng cố định.")]
    return [_f("STRUCT13-SUBCOVER-01", PASS, f"Bìa phụ (tr.{pi + 1}, Mẫu {'2E' if lang == 'en' else '2'}) có đủ các dòng cố định. "
                                              f"(Chỉ kiểm nội dung dòng cố định.)")]


# =============================================================================
# CAPABILITY findings and the DEPENDENCIES between findings (5th feedback round, task 2)
# =============================================================================
# When a "root cause" can't be determined, every finding that depends on it also can't be determined -- that's ONE
# cause, not N independent findings. A root cause is a CAP-* finding (not counted in the regulation's clause total).
CAPABILITIES = {
    "CAP-CONTENT-START": "xác định trang bắt đầu nội dung (CHƯƠNG 1) để tách bìa/mục lục khỏi thân bài",
    "CAP-BODY-CLASSIFY": "phân loại span thành thân bài/tiêu đề/bảng/hình/code với đủ dữ liệu thân bài",
    "CAP-REFLIST-PARSE": "tách Danh mục tham khảo thành từng mục đáng tin (không phải tách theo dòng)",
    "CAP-REFLIST-TYPE": "nhận dạng loại nguồn (sách/bài báo/chương/hội nghị/luận văn/tổ chức/internet) cho mọi mục",
    "CAP-CAPTION-DETECT": "nhận diện caption Hình/Bảng khi có bảng/hình trong bài",
}
_CONTENT = ["CAP-CONTENT-START"]
_TABFIG = ["CAP-CONTENT-START", "CAP-CAPTION-DETECT"]
DEPENDS_ON = {
    "FMT-FONT-01": _CONTENT + ["CAP-BODY-CLASSIFY"], "FMT-MARGIN-01": _CONTENT + ["CAP-BODY-CLASSIFY"],
    "FMT-LINESPACING-01": _CONTENT + ["CAP-BODY-CLASSIFY"], "FMT-INDENT-01": _CONTENT + ["CAP-BODY-CLASSIFY"],
    "FMT-PAGENUM-01": _CONTENT,
    "SUBSEC-MINCOUNT-01": _CONTENT, "SUBSEC-DEPTH-01": _CONTENT, "STRUCT-01": _CONTENT, "APPENDIX-01": _CONTENT,
    "STRUCT-CONTENT-PAGECOUNT-02": _CONTENT,
    "ABBR-LIST-01": _CONTENT, "ABBR-FIRSTDEF-01": _CONTENT, "ABBR-XREF-01": _CONTENT, "ABBR-SORT-01": _CONTENT, "ABBR-USAGE-01": _CONTENT,
    "TABFIG-NUMBERING-01": _TABFIG, "TABFIG-MENTION-01": _TABFIG, "TABFIG-CITATION-01": _TABFIG, "TABFIG-CAPTION-POS-01": _TABFIG,
    "CITE-DUTY-01/xref": ["CAP-REFLIST-PARSE"], "CITE-AUTHOR-COUNT-01": _CONTENT, "CITE-INTEXT-FORMAT-01": _CONTENT, "CITE-LONGQUOTE-01": _CONTENT,
    "REFLIST-APA-STYLE-01": ["CAP-REFLIST-PARSE"], "REFLIST-LANG-01": ["CAP-REFLIST-PARSE"], "REFLIST-SORT-01": ["CAP-REFLIST-PARSE"],
    "REFLIST-STRUCTURE-01": ["CAP-REFLIST-PARSE"], "LEGALDOC-FORMAT-01": ["CAP-REFLIST-PARSE"],
    "FMT-TABLE-ORIENT-01": _CONTENT, "STRUCT13-ABSTRACT-01/length-vi": _CONTENT, "STRUCT13-ABSTRACT-01/length-en": _CONTENT,
    **{f"REFLIST-FORMAT-{t}-01": ["CAP-REFLIST-PARSE", "CAP-REFLIST-TYPE"]
       for t in ("BOOK", "JOURNAL", "CHAPTER", "CONFERENCE", "THESIS", "ORG", "INTERNET")},
}


def check_capabilities(doc):
    spans, meta = _classified(doc)
    out = []
    ok = meta["content_start"] is not None
    out.append(_f("CAP-CONTENT-START", PASS if ok else UNK,
                  f"Trang bắt đầu nội dung: {meta['content_start'] + 1}." if ok else "Không tìm thấy trang CHƯƠNG 1/CHAPTER 1."))
    n_body = sum(len(x["text"]) for x in spans if x["category"] == "body")
    out.append(_f("CAP-BODY-CLASSIFY", PASS if n_body >= PROJECT_MIN_BODY_CHARS else UNK,
                  f"Phân loại được {n_body} ký tự thân bài (ngưỡng {PROJECT_MIN_BODY_CHARS})."))
    entries, method, has_section = reference_entries(doc)
    if method is None or not entries:
        out.append(_f("CAP-REFLIST-PARSE", NA, "Không có Danh mục tham khảo để tách."))
        out.append(_f("CAP-REFLIST-TYPE", NA, "Không có Danh mục tham khảo để nhận dạng loại."))
    else:
        if method == "line_fallback":
            out.append(_f("CAP-REFLIST-PARSE", UNK, f"Danh mục chỉ tách được theo từng dòng ({len(entries)} dòng), không theo mục — "
                                                     f"ranh giới mục không đáng tin."))
        else:
            merged = [e for e in entries if len(_ENTRY_HEADER.findall(e)) >= 2]
            if merged:
                out.append(_f("CAP-REFLIST-PARSE", UNK, f"{len(merged)}/{len(entries)} mục nghi bị gộp nhiều nguồn."))
            else:
                out.append(_f("CAP-REFLIST-PARSE", PASS, f"Tách được {len(entries)} mục bằng parse_references(), không mục nào nghi bị gộp."))
        ne = [e for e in entries if not LEGAL_DOC_PATTERN.search(e)]
        untyped = sum(1 for e in ne if _ref_type(e) is None)
        out.append(_f("CAP-REFLIST-TYPE", PASS if not untyped else UNK,
                      f"Nhận dạng loại nguồn cho {len(ne) - untyped}/{len(ne)} mục." if ne else "Chỉ có văn bản pháp luật."))
    has_obj = any(x["category"] in ("table", "figure_text") for x in spans)
    n_caps = len({x["line_id"] for x in spans if x["category"] == "caption"})
    out.append(_f("CAP-CAPTION-DETECT", UNK if (has_obj and n_caps == 0) else PASS,
                  f"{n_caps} caption; " + ("có bảng/hình trong bài." if has_obj else "không có bảng/hình.")))
    return out


def apply_dependencies(findings):
    """A finding that's UNK whose root cause is also UNK -> gets 'not yet verifiable because of <root cause>' +
    blocked_by. A root cause that's NA (no reference list) + an UNK finding -> NA. Only changes findings that are
    UNK; a pass/fail result is never touched."""
    caps = {f["clause_id"]: f for f in findings if f["clause_id"].startswith("CAP-")}
    for f in findings:
        if f["clause_id"].startswith("CAP-") or f["status"] != UNK or f.get("blocked_by"):
            continue
        for root in DEPENDS_ON.get(label(f), DEPENDS_ON.get(f["clause_id"], [])):
            r = caps.get(root)
            if r and r["status"] == UNK:
                f["message"] = f"Chưa kiểm được vì {root} ({CAPABILITIES[root]}): {r['message']} [Chi tiết: {f['message']}]"
                f["blocked_by"] = root
                break
            if r and r["status"] == NA:
                f["status"] = NA
                f["message"] = f"Không áp dụng vì {root}: {r['message']}"
                break
    return findings


# =============================================================================
ALL_CHECKS = [check_font, check_margins, check_page_number, check_intext_citation_and_xref,
              check_reflist_style, check_subsection_mincount, check_abbreviations, check_tabfig_mention,
              check_required_sections, check_functional_parts, check_tabfig_numbering, check_caption_position,
              check_content_pages, check_line_spacing, check_first_line_indent, check_subsection_depth,
              check_tabfig_source, check_appendix, check_reference_language_blocks, check_reference_sorted,
              check_reference_formats, check_abstract_length, check_page_size, check_table_orientation, check_author_count,
              check_intext_format, check_long_quote, check_reflist_structure, check_legal_format, check_cover,
              check_subcover, check_capabilities]

ICON = {PASS: "✓", FAIL: "✗", UNK: "?", NA: "–"}


_REGISTRY_PATH = REPO_ROOT / "checker" / "compliance_registry_2026-09-23.json"
_SEVERITY_CACHE = {}


def clause_severity(clause_id):
    """A clause's severity level, from the registry (traceable back to the regulation text in docs/): 'nặng' | 'bắt buộc' | 'khuyến nghị / lệch nhẹ' (heavy | mandatory | recommended / minor deviation)."""
    if not _SEVERITY_CACHE:
        for c in json.load(open(_REGISTRY_PATH, encoding="utf-8"))["clauses"]:
            _SEVERITY_CACHE[c["id"]] = c["severity"]["level"]
    return _SEVERITY_CACHE.get(clause_id)


def attach_severity(findings):
    for f in findings:
        if f["clause_id"].startswith("CAP-"):
            continue
        f["severity"] = f.pop("severity_override", None) or clause_severity(f["clause_id"])
    return findings


PROJECT_TEXT_LAYER_MIN_CHARS_PER_PAGE = 50   # a page with < 50 text characters counts as having no text layer (a scan/image)
PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION = 0.5   # >= 50% of pages need a text layer for the PDF to be checkable


def text_layer_status(pdf_path):
    """Does the PDF have a text layer? A scan/image is NEVER allowed to be reported as a 'violation': every check
    reads text/layout from the text layer, and without one every result would be meaningless. Returns
    dict(ok, pages, pages_with_text, chars, message)."""
    doc = fitz.open(str(pdf_path))
    try:
        n = len(doc)
        chars = [len(page.get_text("text").strip()) for page in doc]
    finally:
        doc.close()
    with_text = sum(1 for c in chars if c >= PROJECT_TEXT_LAYER_MIN_CHARS_PER_PAGE)
    ok = n > 0 and with_text / n >= PROJECT_TEXT_LAYER_MIN_PAGE_FRACTION
    msg = "" if ok else (
        f"Tệp PDF này không có lớp chữ (text layer): chỉ {with_text}/{n} trang có chữ đọc được (có thể là bản quét hoặc xuất dưới dạng ảnh). "
        f"Công cụ đọc phông chữ, lề, dãn dòng, trích dẫn… từ lớp chữ nên KHÔNG kiểm tra được bài này. "
        f"Đây KHÔNG phải kết luận rằng bài vi phạm quy định — hãy nộp bản PDF xuất trực tiếp từ Word.")
    return {"ok": ok, "pages": n, "pages_with_text": with_text, "chars": sum(chars), "message": msg}


def run_all(pdf_path, progress=None, rubric_path=None):
    return run_all_extras(pdf_path, progress, rubric_path=rubric_path)[0]


def run_all_extras(pdf_path, progress=None, extras=None, rubric_path=None):
    with pymupdf_session(False):   # always runs with the default quad-corrections flag (off) — the same conditions under which every published figure was measured; see pymupdf_lock.py
        return _run_all_extras(pdf_path, progress, extras, rubric_path=rubric_path)


def _run_all_extras(pdf_path, progress=None, extras=None, rubric_path=None):
    """Like run_all but also runs extra functions `extras` {name: f(doc)} on the SAME PDF open (reuses the span
    classification, doesn't recompute it). Returns (findings, {name: result}). Findings are UNCHANGED from
    run_all — extras have no effect on them.

    `rubric_path` (round 33b, task 1): None (default) = EXACTLY the OLD behavior — runs ALL of `ALL_CHECKS` in exactly the
    old order, filtering NOTHING (keeping the absolute byte gate for the QĐ 2020 flow, see
    eval/changes/2026-10-03_run-all-rubric.md). Not None: loads that rubric, ONLY runs the functions referenced by the
    rubric's kind='tất định' criteria (in EXACTLY the ALL_CHECKS order, not the rubric's order — for consistency and
    reproducibility), then FILTERS findings by the (clause_id, sub) the rubric declares; criteria of kind='không kiểm được'
    are KEPT by the rubric (not removed from criteria, only their kind changed) and produce an AGGREGATE finding with status
    'không kiểm được' with `note` as the message (not silently skipped). `check_capabilities` ALWAYS runs (CAP-* aren't
    rubric criteria, shared by every flow — apply_dependencies() needs it fully run before filtering). If the rubric has
    `result_disclaimer`, a `disclaimer` field is attached to every non-CAP-* finding."""
    rubric = None
    blocked_functions = {}
    if rubric_path is not None:
        from checker import rubric_loader as rl
        rubric, errors = rl.load_rubric(rubric_path)
        if errors:
            raise ValueError(f"rubric không hợp lệ ({rubric_path}): {errors}")
        # 2026-10-09h: a saved rubric FLAGGED "do not run" in the review log (e.g. missing links/reasons/questions
        # due to a save bug) -> refuses to run. Only the rubric_path != None path; the default path doesn't read the
        # log (keeps the byte gate).
        from checker import rubric_review_log as _rrl
        _flag = _rrl.flagged_rubrics().get(rubric["content_hash"])
        if _flag and _flag.get("do_not_run"):
            raise ValueError(f"rubric {rubric['content_hash']} bị gắn nhãn, KHÔNG dùng để chạy: {_flag.get('label')}")
        reload_rubric_params(rubric_path)
        # round 33 "2A-2b", task 1: a FUNCTION referenced by a deterministic criterion whose RUBRIC DOESN'T GIVE
        # all the registry's required parameters must NEVER be called -- this avoids silently using the current
        # global value (e.g. a value left over in globals from an earlier QĐ 2020 rubric run, since
        # reload_rubric_params() only overrides parameters THAT ARE PRESENT in the rubric). Only affects the
        # rubric_path != None path; the default path (rubric_path=None) is unchanged, keeping the byte gate.
        all_fn_names = {c["check"]["function"] for c in rubric["criteria"] if c["kind"] == "tất định"}
        for fn_name in all_fn_names:
            missing = rl.missing_required_params(rubric, fn_name)
            if missing:
                blocked_functions[fn_name] = missing

    try:
        doc = fitz.open(str(pdf_path))
        findings = []
        try:
            if rubric is None:
                steps = ALL_CHECKS
            else:
                needed_fn_names = {c["check"]["function"] for c in rubric["criteria"] if c["kind"] == "tất định"} - set(blocked_functions)
                steps = [fn for fn in ALL_CHECKS if fn is check_capabilities or fn.__name__ in needed_fn_names]
            for i, fn in enumerate(steps):
                if progress:
                    progress(i, len(steps), fn.__name__)
                findings.extend(fn(doc))
            extra_out = {k: f(doc) for k, f in (extras or {}).items()}
        finally:
            _CLASSIFY_CACHE.pop(id(doc), None)  # id() may be reused after the doc is closed
            from checker.span_classifier import clear_rect_cache
            clear_rect_cache(doc)
            doc.close()
        findings = attach_severity(apply_dependencies(findings))
        if rubric is not None:
            findings = _filter_findings_by_rubric(findings, rubric, blocked_functions)
        return findings, extra_out
    finally:
        if rubric_path is not None:
            reload_rubric_params()   # RESTORES the QĐ 2020 default -- safe because this whole function runs inside
                                      # pymupdf_session() (PYMUPDF_LOCK), so no other run can interleave while the
                                      # rubric is temporarily swapped


def _filter_findings_by_rubric(findings, rubric, blocked_functions=None):
    """Filters findings by 1 rubric's criteria (round 33b, task 1): keeps CAP-*; keeps findings whose (clause_id, sub)
    matches a kind='tất định' criterion (sub=None on the criterion = matches EVERY sub of that clause_id, since one function
    can produce several subs from 1 call that the rubric doesn't split); produces a replacement finding for kind='không kiểm
    được' criteria (not silently skipped); produces a 'không kiểm được' finding for deterministic criteria whose FUNCTION IS
    BLOCKED for missing parameters (round "2A-2b", task 1 -- no real finding is left since the function isn't called, so it
    must be PRODUCED here, not silently vanish); attaches `disclaimer` from rubric['result_disclaimer'] (if any) to every
    non-CAP-* finding."""
    blocked_functions = blocked_functions or {}
    tat_dinh = [c for c in rubric["criteria"] if c["kind"] == "tất định" and c["check"]["function"] not in blocked_functions]
    keep_wildcard_ids = {c["id"] for c in tat_dinh if c["sub"] is None}
    keep_exact = {(c["id"], c["sub"]) for c in tat_dinh if c["sub"] is not None}
    out = []
    for f in findings:
        if f["clause_id"].startswith("CAP-"):
            out.append(f)
            continue
        if f["clause_id"] in keep_wildcard_ids or (f["clause_id"], f.get("sub")) in keep_exact:
            out.append(f)
    for c in rubric["criteria"]:
        if c["kind"] != "không kiểm được":
            continue
        out.append(attach_severity([_f(c["id"], UNK, c.get("note", "Tiêu chí này chưa được hỗ trợ trong luồng hiện tại."),
                                        sub=c["sub"])])[0])
    for c in rubric["criteria"]:
        if c["kind"] != "tất định":
            continue
        missing = blocked_functions.get(c["check"]["function"])
        if missing:
            ten = ", ".join(missing)
            out.append(attach_severity([_f(c["id"], UNK, f"rubric không nêu giá trị {ten}", sub=c["sub"])])[0])
    disclaimer = rubric.get("result_disclaimer")
    if disclaimer:
        for f in out:
            if not f["clause_id"].startswith("CAP-"):
                f["disclaimer"] = disclaimer
    return out


def label(f):
    return f["clause_id"] + (f"/{f['sub']}" if f.get("sub") else "")


# =============================================================================
# RUBRIC (round 32, task 3): loads Group A parameters (11 parameters/9 functions — round 32's scope, see
# eval/rubric_params_registry.json) from a rubric file instead of hard-coding them. OVERRIDES the matching module
# constants AFTER every function is defined (a function reads a global AT CALL TIME, not at definition time, so
# overriding here is safe). The default rubric (QĐ 2020) has values IDENTICAL to the old constants — calling
# reload_rubric_params() AT MODULE IMPORT TIME (the last line of this file) keeps behavior unchanged. Call
# reload_rubric_params(a_different_path) again to use a different rubric (e.g. in tests); reload_rubric_params()
# with no argument restores the default.
# =============================================================================
def reload_rubric_params(rubric_path=None):
    global MARGIN_SPEC, FONT_SPEC_SIZE, FONT_NAME, LINE_SPACING_MULTIPLE, FIRST_LINE_INDENT_PT, ACRONYM_THRESHOLD, PROJECT_MIN_USES, \
        PROJECT_ABSTRACT_MAX_PAGES, PROJECT_MIN_CONTENT_PAGES, PROJECT_LONGQUOTE_WORDS, LONGQUOTE_INDENT_PT, SUBSEC_MAX_DEPTH, \
        A4_PT, PROJECT_PAGENUM_BAND, PROJECT_PAGENUM_MIN_COVERAGE, PROJECT_PAGENUM_CENTER_TOL, PROJECT_PAGENUM_MIN_CENTERED, \
        COVER_EN, COVER_VI, COVER_LENIENT, SUBCOVER_EXTRA_EN, SUBCOVER_EXTRA_VI, FUNCTIONAL_PARTS, PART_EVIDENCE, \
        _SECTION_PATTERNS, _SECTION_RE, REF_FORMAT_REQUIRED_FIELDS, REF_FORMAT_SPECS, \
        LAW_FORMAT_PATTERN, SUBLAW_FORMAT_PATTERN, _LAW, _SUBLAW, LEGAL_SECTION_HEADING, _LEGAL_HEAD
    from checker import rubric_loader as rl
    from checker import span_classifier as sc
    path = rubric_path or rl.DEFAULT_RUBRIC_PATH
    rubric, errors = rl.load_rubric(path)
    if errors:
        raise ValueError(f"rubric không hợp lệ ({path}): {errors}")
    # Round 33b: a CHILD rubric (e.g. course_report/paper_cntt) may NOT reference some function at all (its criterion
    # was removed or changed kind) -- params_for() then returns {}. Using .get(key, current_value) KEEPS the old
    # global unchanged (safe, because that function will NOT be called in this run — see _run_all_extras,
    # needed_fn_names filters by the actual rubric).
    MARGIN_SPEC = rl.params_for(rubric, "check_margins").get("margin_spec_cm", MARGIN_SPEC)
    font_params = rl.params_for(rubric, "check_font")
    FONT_SPEC_SIZE = font_params.get("font_size_pt", FONT_SPEC_SIZE)
    FONT_NAME = font_params.get("font_name", FONT_NAME)
    LINE_SPACING_MULTIPLE = rl.params_for(rubric, "check_line_spacing").get("line_spacing_multiple", LINE_SPACING_MULTIPLE)
    FIRST_LINE_INDENT_PT = rl.params_for(rubric, "check_first_line_indent").get("first_line_indent_pt", FIRST_LINE_INDENT_PT)
    abbr = rl.params_for(rubric, "check_abbreviations")
    ACRONYM_THRESHOLD = abbr.get("acronym_threshold", ACRONYM_THRESHOLD)
    PROJECT_MIN_USES = abbr.get("min_uses", PROJECT_MIN_USES)
    PROJECT_ABSTRACT_MAX_PAGES = rl.params_for(rubric, "check_abstract_length").get("max_pages_per_language", PROJECT_ABSTRACT_MAX_PAGES)
    PROJECT_MIN_CONTENT_PAGES = rl.params_for(rubric, "check_content_pages").get("min_pages", PROJECT_MIN_CONTENT_PAGES)
    lq = rl.params_for(rubric, "check_long_quote")
    PROJECT_LONGQUOTE_WORDS = lq.get("min_words", PROJECT_LONGQUOTE_WORDS)
    LONGQUOTE_INDENT_PT = lq["indent_cm"] * CM if "indent_cm" in lq else LONGQUOTE_INDENT_PT
    SUBSEC_MAX_DEPTH = rl.params_for(rubric, "check_subsection_depth").get("max_depth", SUBSEC_MAX_DEPTH)

    # Group B + the rest of Group A (round 33, task 1) -----------------------------------------------------------
    pgsz = rl.params_for(rubric, "check_page_size").get("page_size_pt")
    A4_PT = (pgsz["width"], pgsz["height"]) if pgsz else A4_PT
    pagenum = rl.params_for(rubric, "check_page_number")
    PROJECT_PAGENUM_BAND = pagenum.get("pagenum_band", PROJECT_PAGENUM_BAND)
    PROJECT_PAGENUM_MIN_COVERAGE = pagenum.get("pagenum_min_coverage", PROJECT_PAGENUM_MIN_COVERAGE)
    PROJECT_PAGENUM_CENTER_TOL = pagenum.get("pagenum_center_tol", PROJECT_PAGENUM_CENTER_TOL)
    PROJECT_PAGENUM_MIN_CENTERED = pagenum.get("pagenum_min_centered", PROJECT_PAGENUM_MIN_CENTERED)

    cover = rl.params_for(rubric, "check_cover")
    if "cover_lines_en" in cover:
        COVER_EN = [(d["pattern"], d["note"]) for d in cover["cover_lines_en"]]
    if "cover_lines_vi" in cover:
        COVER_VI = [(d["pattern"], d["note"]) for d in cover["cover_lines_vi"]]
    if "cover_lenient" in cover:
        COVER_LENIENT = {d["pattern"]: d["lenient_pattern"] for d in cover["cover_lenient"]}
    subcover = rl.params_for(rubric, "check_subcover")
    if "subcover_extra_en" in subcover:
        SUBCOVER_EXTRA_EN = (subcover["subcover_extra_en"]["pattern"], subcover["subcover_extra_en"]["note"])
    if "subcover_extra_vi" in subcover:
        SUBCOVER_EXTRA_VI = (subcover["subcover_extra_vi"]["pattern"], subcover["subcover_extra_vi"]["note"])

    fp = rl.params_for(rubric, "check_functional_parts")
    if "functional_parts" in fp:
        FUNCTIONAL_PARTS = dict(fp["functional_parts"])
    if "part_evidence" in fp:
        PART_EVIDENCE = dict(fp["part_evidence"])

    sp = rl.params_for(rubric, "check_required_sections").get("section_patterns")
    if sp:
        _SECTION_PATTERNS = dict(sp)
        _SECTION_RE = {k: re.compile(r"^\s*(?:" + v + r")\s*$", re.IGNORECASE) for k, v in _SECTION_PATTERNS.items()}

    reff = rl.params_for(rubric, "check_reference_formats").get("ref_format_required_fields")
    if reff:
        REF_FORMAT_REQUIRED_FIELDS = {t: [(d["field"], d["label"]) for d in fields] for t, fields in reff.items()}
        REF_FORMAT_SPECS = _build_ref_format_specs(REF_FORMAT_REQUIRED_FIELDS)

    cap = rl.capability_params(rubric, "CAP-CONTENT-START")
    sc.set_chapter_word_pattern(cap.get("chapter_word_pattern"))

    legal = rl.params_for(rubric, "check_legal_format")
    LAW_FORMAT_PATTERN = legal.get("law_format_pattern", LAW_FORMAT_PATTERN)
    SUBLAW_FORMAT_PATTERN = legal.get("sublaw_format_pattern", SUBLAW_FORMAT_PATTERN)
    _LAW = re.compile(LAW_FORMAT_PATTERN)
    _SUBLAW = re.compile(SUBLAW_FORMAT_PATTERN)
    LEGAL_SECTION_HEADING = rl.params_for(rubric, "check_reflist_structure").get("legal_section_heading", LEGAL_SECTION_HEADING)
    _LEGAL_HEAD = re.compile(r"(?i)^\s*" + LEGAL_SECTION_HEADING + r"\s*$")
    return rubric


ACTIVE_RUBRIC = reload_rubric_params()
