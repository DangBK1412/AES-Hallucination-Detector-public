# -*- coding: utf-8 -*-
"""
[MEASURED, NOT USABLE YET — 2026-09-27] The SEMANTIC LAYER using NLI (MiniCheck) of the compliance module (TRK-005). NOT put on
/compliance: AUC 0.78 < the base rate 0.80, LOO concluded 17/46 with 15 correct; the main path is now checker/semantic_headings.py
(sub-section headings). Code/figures kept as is. The regulation states clearly what each part must CONTAIN (docs lines 15-19, 183).

UNLIKE the deterministic layer (compliance_checks_v1.py) in the nature of its reliability: results here come from a MODEL
(MiniCheck roberta-large), NOT absolutely deterministic and NOT in ALL_CHECKS/run_all (keeping /compliance and the 69-variant
fixture set independent of the model). Run separately:
    python checker/semantic_checks.py <file.pdf>

The check's shape (as required): the claim is a statement about what IS in the essay ("The text states the purpose…"), the
document is the VERY section assigned to that clause (no evidence retrieval from elsewhere) -> NLI can handle it, avoiding the
D1/D2 paradox.

Three states (as required): p >= SEM_T_HIGH -> pass; p < SEM_T_LOW -> fail; in between -> not checkable. The two thresholds are
CALIBRATED SEPARATELY (eval/semantic_calibration_*.json), NOT reusing the 0.03 of the feedback-claim checking problem.
Language: roberta-large is an ENGLISH model -> Vietnamese sections return "không kiểm được" (no verdict).
"CITE… conclusion has no discussion" (a negation) is NOT checkable: declared fixed, not forced.
"""
import json
import re
import sys
from pathlib import Path

import fitz

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from checker.compliance_checks_v1 import (  # noqa: E402
    PASS, FAIL, UNK, NA, FUNCTIONAL_PARTS, _CHAPTER_HEADING, _classified, _abstract_pages, _f, _VI_CHARS,
)

CAL_PATH = Path(__file__).resolve().parent / "semantic_calibration_2026-09-26.json"
# The default thresholds BEFORE calibration (overridden by the calibration file if present).
SEM_T_HIGH, SEM_T_LOW = 0.5, 0.1

# id -> (the regulation's verbatim quote, docs line, source functional part, English claim)
SEM_CLAUSES = {
    "SEM-INTRO-REASON-01": ("Mở đầu: trình bày lý do chọn đề tài", 15, "intro", "The text explains why the author chose this research topic (the motivation or the problem that led to it)."),
    "SEM-INTRO-PURPOSE-01": ("Mở đầu: trình bày … mục đích", 15, "intro", "The text states the purpose or objectives of the study."),
    "SEM-INTRO-OBJECT-01": ("Mở đầu: trình bày … đối tượng … nghiên cứu", 15, "intro", "The text identifies the object of the study, that is what is being studied or built."),
    "SEM-INTRO-SCOPE-01": ("Mở đầu: trình bày … phạm vi nghiên cứu", 15, "intro", "The text defines the scope of the study, including what is covered or left out."),
    "SEM-INTRO-SIGNIF-SCI-01": ("Mở đầu: trình bày … ý nghĩa khoa học … của đề tài", 15, "intro", "The text states the scientific or technical significance of the work."),
    "SEM-INTRO-SIGNIF-PRAC-01": ("Mở đầu: trình bày … ý nghĩa … thực tiễn của đề tài", 15, "intro", "The text states the practical significance or benefit of the work."),
    "SEM-OVERVIEW-ANALYZE-01": ("Tổng quan: phân tích, đánh giá các công trình nghiên cứu đã có", 16, "overview", "The text reviews and evaluates existing related work by other authors."),
    "SEM-OVERVIEW-GAPS-01": ("Tổng quan: nêu những vấn đề còn tồn tại", 16, "overview", "The text points out limitations or open problems of existing work."),
    "SEM-OVERVIEW-FOCUS-01": ("Tổng quan: chỉ ra những vấn đề mà đề tài cần tập trung nghiên cứu, giải quyết", 16, "overview", "The text states which problem this thesis focuses on solving."),
    "SEM-RESULTS-DESCRIBE-01": ("Trình bày, đánh giá, bàn luận các kết quả: mô tả ngắn gọn công việc nghiên cứu khoa học đã tiến hành", 18, "results", "The text briefly describes the research or development work that was carried out."),
    "SEM-RESULTS-DISCUSS-01": ("Phần bàn luận phải căn cứ vào các dữ liệu khoa học thu được … hoặc đối chiếu với kết quả nghiên cứu", 18, "results", "The discussion is based on data or measurements obtained in this project, or compares the results with results of other authors."),
    "SEM-CONC-RESULTS-01": ("Kết luận: trình bày những kết quả mới của Khóa luận/Đồ án", 19, "conclusion", "The text summarizes the main results or contributions of the thesis."),
    "SEM-ABSTRACT-PROBLEM-01": ("Tóm tắt/Abstract: trình bày tóm tắt vấn đề nghiên cứu", 183, "abstract", "The abstract states the research problem."),
    "SEM-ABSTRACT-APPROACH-01": ("Tóm tắt/Abstract: … các hướng tiếp cận", 183, "abstract", "The abstract states the approach or method that was used."),
    "SEM-ABSTRACT-SOLUTION-01": ("Tóm tắt/Abstract: … cách giải quyết vấn đề", 183, "abstract", "The abstract describes how the problem was solved."),
    "SEM-ABSTRACT-RESULTS-01": ("Tóm tắt/Abstract: … một số kết quả đạt được, những phát hiện cơ bản", 183, "abstract", "The abstract states the results that were achieved."),
}
SEM_FIXED_UNK = {
    "SEM-CONC-NOCOMMENT-01": ("Kết luận: trình bày những kết quả mới … một cách ngắn gọn không có lời bàn và bình luận thêm", 19,
                              "Khẳng định PHỦ ĐỊNH về sự vắng mặt của lời bàn; NLI xử lý kém loại này và không có dấu hiệu bề mặt tất định. "
                              "Khai báo không kiểm được, không ép kết luận.")
}


def _lang(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "?"
    vi = len(_VI_CHARS.findall(text))
    return "vi" if vi / len(letters) > 0.04 else "en"


def chapters_and_roles(doc):
    """(chapters, roles): chapters = [dict(title, lines, items, text)], items = [(category, line, page)] in reading order;
    roles = {intro|overview|results|conclusion: [chapters]} (the assigned parts). Shared by the NLI layer (semantic_checks) and the
    heading layer (semantic_headings) so both layers assign the SAME passage.
      intro      = the FIRST CHAPTER if its title matches an introduction/overview keyword (Introduction/Overview/Mở đầu)
      overview   = chapters matching 'tổng quan' + 'cơ sở lý thuyết' (+ the first chapter if it's the intro)
      results    = chapters matching 'kết quả & bàn luận'
      conclusion = chapters matching 'kết luận'
      A part with no corresponding chapter: no key -> the clause returns "không kiểm được"."""
    spans, meta = _classified(doc)
    if meta["content_start"] is None:
        return [], {}
    chapters, cur, seen = [], None, set()
    for s in spans:
        if s["category"] not in ("body", "heading", "caption", "table") or s["line_id"] in seen:
            continue
        seen.add(s["line_id"])
        line = s["line_text"].strip()
        if s["category"] == "heading" and _CHAPTER_HEADING.match(line):
            cur = {"title": line, "lines": [], "items": []}
            chapters.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
            cur["items"].append((s["category"], line, s["page"]))
    for c in chapters:
        c["text"] = re.sub(r"\s+", " ", " ".join(c["lines"]))
    roles = {}
    if not chapters:
        return chapters, roles

    def match(part):
        return [c for c in chapters if any(k in c["title"].lower() for k in FUNCTIONAL_PARTS[part])]

    first = chapters[0]
    # An assigned part ONLY exists when there's a chapter with the corresponding name (no near-matching chapters: the P2P lesson —
    # chapter 1 "Business Analysis" and the last chapter "User Interface" are NOT the intro/conclusion). No part -> no passage to check -> "không kiểm được".
    intro_like = [c for c in chapters[:1] if any(k in c["title"].lower() for k in FUNCTIONAL_PARTS["mở đầu"] + FUNCTIONAL_PARTS["tổng quan"])]
    if intro_like:
        roles["intro"] = [first]
    ov = []
    for c in intro_like + match("tổng quan") + match("cơ sở lý thuyết"):
        if c not in ov:
            ov.append(c)
    if ov:
        roles["overview"] = ov
    if match("kết quả & bàn luận"):
        roles["results"] = match("kết quả & bàn luận")
    if match("kết luận"):
        roles["conclusion"] = [match("kết luận")[-1]]
    return chapters, roles


def extract_sections(doc):
    """role -> dict(text, title). See chapters_and_roles. abstract_vi / abstract_en = the consecutive pages of the Tóm tắt / Abstract section."""
    spans, meta = _classified(doc)
    out = {}
    if meta["content_start"] is None:
        return out
    chapters, roles = chapters_and_roles(doc)
    for role, cs in roles.items():
        out[role] = {"title": " + ".join(c["title"][:30] for c in cs) if len(cs) > 1 else cs[0]["title"], "text": " ".join(c["text"] for c in cs)}
    for key, sub in (("ABSTRACT_VI", "abstract_vi"), ("ABSTRACT_EN", "abstract_en")):
        r = _abstract_pages(doc, key, meta["content_start"])
        if r:
            n, p0 = r
            txt = " ".join(doc[i].get_text("text") for i in range(p0 - 1, p0 - 1 + n))
            out[sub] = {"title": f"tr.{p0}-{p0 + n - 1}", "text": re.sub(r"\s+", " ", txt)}
    return out


_SCORER = {}


def get_scorer():
    """MiniCheck roberta-large, loaded once, forced onto the CPU (exactly as hallucination_checker.check_minicheck)."""
    if "s" not in _SCORER:
        sys.path.insert(0, str(REPO / "hallucination_checker"))
        from hallucination_checker.check_minicheck import MiniCheck, _CKPTS_DIR, _force_cpu_device_map
        with _force_cpu_device_map():
            _SCORER["s"] = MiniCheck(model_name="roberta-large", cache_dir=_CKPTS_DIR)
    return _SCORER["s"]


def score_pairs(pairs):
    """pairs: [(document, claim)] -> [p] raw MiniCheck probabilities."""
    if not pairs:
        return []
    _, probs, _, _ = get_scorer().score(docs=[d for d, _ in pairs], claims=[c for _, c in pairs])
    return [float(p) for p in probs]


def load_thresholds():
    if CAL_PATH.exists():
        c = json.load(open(CAL_PATH, encoding="utf-8"))
        return c["chosen"]["t_low"], c["chosen"]["t_high"]
    return SEM_T_LOW, SEM_T_HIGH


def decide(p, t_low, t_high):
    return PASS if p >= t_high else (FAIL if p < t_low else UNK)


def section_for(role, secs):
    if role == "abstract":
        return {"vi": secs.get("abstract_vi"), "en": secs.get("abstract_en")}
    return secs.get(role)


def check_semantic(doc, probs_fn=score_pairs, thresholds=None):
    """Runs the semantic clauses. probs_fn allows replacing the scorer (tests/calibration)."""
    t_low, t_high = thresholds or load_thresholds()
    secs = extract_sections(doc)
    jobs = []   # (clause_id, sub, section_title, text, claim)
    out = []
    for cid, (quote, line, role, claim) in SEM_CLAUSES.items():
        targets = [(None, secs.get(role))] if role != "abstract" else [("vi", secs.get("abstract_vi")), ("en", secs.get("abstract_en"))]
        for sub, sec in targets:
            if sec is None or not sec["text"].strip():
                out.append(_f(cid, NA if role == "abstract" else UNK,
                              f"Không xác định được phần được chỉ định ({role}{'/' + sub if sub else ''}) nên không có đoạn để kiểm "
                              f"(việc vắng phần đã tính ở STRUCT-01/STRUCT13-ABSTRACT-01).", sub=sub))
                continue
            lang = _lang(sec["text"])
            if lang != "en":
                out.append(_f(cid, UNK, f"Phần {sec['title']} là tiếng Việt; MiniCheck roberta-large là mô hình tiếng Anh, chưa hiệu chỉnh cho tiếng Việt — "
                                        f"không kết luận.", sub=sub))
                continue
            jobs.append((cid, sub, sec["title"], sec["text"], claim))
    probs = probs_fn([(t, c) for _, _, _, t, c in jobs])
    for (cid, sub, title, text, claim), p in zip(jobs, probs):
        st = decide(p, t_low, t_high)
        why = {PASS: "có dấu hiệu nêu", FAIL: "không thấy dấu hiệu nêu", UNK: "vùng không chắc (không kết luận)"}[st]
        out.append(_f(cid, st, f"Phần {title}: {why} — MiniCheck p={p:.3f} (đạt ≥{t_high}, không đạt <{t_low}); claim: “{claim}”", sub=sub))
    for cid, (quote, line, why) in SEM_FIXED_UNK.items():
        out.append(_f(cid, UNK, why))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    doc = fitz.open(sys.argv[1])
    for f in check_semantic(doc):
        print(f"[{f['status']:16s}] {f['clause_id']}{'/' + f['sub'] if f.get('sub') else '':6s} {f['message'][:200]}")
