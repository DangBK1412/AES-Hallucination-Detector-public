# -*- coding: utf-8 -*-
"""
[2C-5 — REPLACES the search method and verdict; the 2C-2 description below is kept for history]
- Removed the FALLBACK SEARCH METHOD that split 2-syllable clusters from the question (it would look for Vietnamese
  clusters like "quyet bai" in an English-language report -> a FALSE "not found"). Each question is tagged with >= 1
  CONCEPT from the bilingual dictionary eval/content_concepts.json (chosen by the LLM when building the search spec —
  NOT the verdict; the user can edit it on the results page). If no concept can be tagged -> "cannot be checked — no
  search method for this question yet", NEVER "not found".
- "Has evidence" requires, WITHIN THE SAME PASSAGE: >= 2 DIFFERENT body keywords from the SAME concept, or 1 SPECIFIC
  keyword (+ structural signal if the question requires it). Matching a section heading (excluding GENERIC headings in
  generic_headings) is only used to PRIORITIZE a passage, it's not sufficient alone. The displayed excerpt is THAT
  SAME passage, trimmed to contain the matched keywords.

2C-2 stage — RUNNING CONTENT QUESTIONS: checks the PRESENCE OF EVIDENCE (deterministic, NO LLM/NLI verdict, NO
quality evaluation). All results are displayed in the "unverified" area.

1) SEARCH SPEC (make_search_spec, generated together with the question, editable on the results page) -- rules in
   eval/content_search_rules.json:
     heading_keywords  : section-heading keywords (reuses the keywords from the semantic_headings heading matcher)
     body_keywords     : body-text keywords (explicit list)
     require           : {table, figure, citation} -- the evidence section must contain a table / figure / citation
2) DOCUMENT INDEX (build_doc_index): chapter -> sub-section (title, page, body lines, has table/figure/citation) ->
   ~80-word passage (page), from semantic_checks.chapters_and_roles (the same line classification used by /compliance).
3) VERDICT (evaluate_question) -- EXACTLY 3 values:
   "has evidence"      : (a) there's a sub-section whose title matches heading_keywords, non-empty (>= MIN_SECTION_WORDS
                          words), and if body_keywords exist, >= 1 keyword is present in that section; OR (b) no
                          section matches the heading but 1 passage contains >= min(2, keyword count) DIFFERENT body
                          keywords; and in both cases, the evidence section satisfies the required structural signals.
   "not found"          : searched per the search spec without success (along with what was tried).
   "cannot be checked"  : empty search spec; or the report's content chapters could not be determined.
   BM25 is ONLY used to pick the displayed PASSAGE within the evidence section, NOT used as the verdict score.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = Path(__file__).resolve().parent / "content_search_rules.json"     # 2C-2 (historical, no longer used)
CONCEPTS_PATH = Path(__file__).resolve().parent / "content_concepts.json"       # 2C-5
SEM_KW_PATH = Path(__file__).resolve().parent / "semantic_heading_keywords_2026-09-26.json"

HAS_EVIDENCE, NOT_FOUND, UNCHECKABLE = "có bằng chứng", "không tìm thấy", "không kiểm được"
NO_SEARCH_REASON = "không kiểm được — chưa có cách tìm cho câu hỏi này"
QUALITY_REASON = "không kiểm được — câu hỏi cần người chấm đánh giá"     # 2C-6 task 2
CUSTOM = "tự thêm"            # concept for keywords the user typed in manually on the results page
RESULTS = (HAS_EVIDENCE, NOT_FOUND, UNCHECKABLE)
MIN_SECTION_WORDS = 8          # same threshold as semantic_headings.PROJECT_MIN_WORDS (non-empty section)
PASSAGE_WORDS = 80
EXCERPT_CHARS = 400
UNVERIFIED_NOTE = "chưa kiểm chứng — chỉ kiểm sự có mặt của bằng chứng theo cách tìm, không đánh giá nội dung/chất lượng"

_NUM_ONLY = re.compile(r"^\s*\d+(?:\s*\.\s*\d+)*\.?\s*$")
_TABLE_CAP = re.compile(r"^\s*(bảng|table)\s*\d", re.IGNORECASE)
_FIG_CAP = re.compile(r"^\s*(hình|figure|fig\.?)\s*\d", re.IGNORECASE)

_rules_cache = None


def load_rules():
    global _rules_cache
    if _rules_cache is None:
        r = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        sem = json.loads(SEM_KW_PATH.read_text(encoding="utf-8"))
        for c in r["concepts"]:
            hk = []
            for sid in c.get("heading_from_sem", []):
                if sid not in sem:
                    raise ValueError(f"content_search_rules: {sid} không có trong {SEM_KW_PATH.name}")
                hk += sem[sid]["vi"] + sem[sid]["en"]
            c["_heading_keywords"] = list(dict.fromkeys(hk + c.get("heading_extra", [])))
        _rules_cache = r
    return _rules_cache


def _rx(kw):
    return re.compile(r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)")


def _has(text, kw):
    return bool(_rx(kw).search(text.lower()))


_concepts_cache = None


def load_concepts():
    global _concepts_cache
    if _concepts_cache is None:
        _concepts_cache = json.loads(CONCEPTS_PATH.read_text(encoding="utf-8"))
    return _concepts_cache


def concept_by_id():
    return {c["id"]: c for c in load_concepts()["concepts"]}


def concepts_hash():
    import hashlib
    return hashlib.sha256(CONCEPTS_PATH.read_bytes()).hexdigest()[:16]


CONCEPT_PROMPT = """Bạn gắn NHÃN KHÁI NIỆM cho một câu hỏi kiểm tra báo cáo đồ án/khóa luận (KHÔNG trả lời câu hỏi).

DANH SÁCH KHÁI NIỆM (chỉ được chọn id trong danh sách này):
{listing}

Câu hỏi: "{question}"

Chọn 1 đến 3 khái niệm mà câu hỏi HỎI VỀ (thứ người chấm sẽ tìm trong bài). Nếu không khái niệm nào phù hợp, trả rỗng.
Trả CHÍNH XÁC một JSON object, không giải thích: {{"concepts": ["<id>", ...]}}"""


def _concept_listing():
    return "\n".join(f"- {c['id']}: {c['name']} ({c['name_en']})" for c in load_concepts()["concepts"])


def tag_concepts(question, use_llm=True, use_cache=True):
    """-> (list of concept ids, source). LLM chooses (cached, temperature 0); if the LLM is unavailable/errors -> falls
    back to the dictionary's 'triggers' (words in the question), with the source noted. NO MORE text-splitting
    fallback."""
    ids = concept_by_id()
    if use_llm:
        from checker import ollama_local as ol
        try:
            raw = ol.call(CONCEPT_PROMPT.format(listing=_concept_listing(), question=question), use_cache=use_cache,
                          num_predict=120)
            obj = ol.extract_json(raw)
            got = [x for x in (obj.get("concepts") if isinstance(obj, dict) else []) or [] if isinstance(x, str) and x in ids]
            return list(dict.fromkeys(got))[:3], f"LLM chọn khái niệm (từ điển {concepts_hash()})"
        except (ol.OllamaUnavailable, ValueError, AttributeError):
            pass
    q = re.sub(r"\s+", " ", (question or "").lower())
    got = [c["id"] for c in load_concepts()["concepts"] if any(_has(q, t) for t in c.get("triggers", []))]
    return got[:3], "LLM không khả dụng — chọn khái niệm theo từ trong câu hỏi"


def _concept_keywords(cid, custom=None):
    if cid == CUSTOM:
        return {"heading": list((custom or {}).get("heading") or []), "body": list((custom or {}).get("body") or []),
                "specific": []}
    c = concept_by_id()[cid]
    return {"heading": c["heading"]["vi"] + c["heading"]["en"], "body": c["body"]["vi"] + c["body"]["en"],
            "specific": list(c.get("specific") or [])}


def build_spec(concepts, question="", source="", custom=None, require=None):
    """Search spec built from the concept list (+ any user-added concept). Keeps a flat heading/body/specific list for display."""
    ids = [c for c in dict.fromkeys(concepts or []) if c in concept_by_id()]
    if custom and (custom.get("heading") or custom.get("body")):
        ids.append(CUSTOM)
    heads, body, spec_kw = [], [], []
    for cid in ids:
        kw = _concept_keywords(cid, custom)
        heads += kw["heading"]
        body += kw["body"]
        spec_kw += kw["specific"]
    q = re.sub(r"\s+", " ", (question or "").lower())
    if require is None:
        require = {k: any(_has(q, t) for t in ts) for k, ts in load_concepts()["structure_triggers"].items()}
    return {"concepts": ids, "custom": custom if CUSTOM in ids else None,
            "heading_keywords": list(dict.fromkeys(heads)), "body_keywords": list(dict.fromkeys(body)),
            "specific_keywords": list(dict.fromkeys(spec_kw)), "require": require, "source": source}


def make_search_spec(question, use_llm=True, use_cache=True):
    """Question -> search spec: concepts chosen by the LLM (or by words in the question when the LLM is unavailable).
    No concepts found -> an EMPTY search spec (evaluates to 'không kiểm được — chưa có cách tìm cho câu hỏi này')."""
    ids, source = tag_concepts(question, use_llm=use_llm, use_cache=use_cache)
    return build_spec(ids, question, source if ids else source + " — không khái niệm nào phù hợp")


def normalize_spec(spec, question=""):
    """Search spec as edited by the user: {'concepts': [id...], 'extra_heading'/'extra_body' (user-added concept), 'require'}.
    The old 2C-2 shape ({'heading_keywords','body_keywords'} without 'concepts') -> becomes a user-added concept using
    exactly those keywords."""
    spec = dict(spec or {})
    req = {k: bool((spec.get("require") or {}).get(k)) for k in ("table", "figure", "citation")}
    if "concepts" in spec:
        concepts = [c for c in spec.get("concepts") or [] if c != CUSTOM]
        custom = {"heading": [x.strip() for x in spec.get("extra_heading") or (spec.get("custom") or {}).get("heading") or [] if str(x).strip()],
                  "body": [x.strip() for x in spec.get("extra_body") or (spec.get("custom") or {}).get("body") or [] if str(x).strip()]}
    else:
        concepts = []
        custom = {"heading": [x.strip() for x in spec.get("heading_keywords", []) if str(x).strip()],
                  "body": [x.strip() for x in spec.get("body_keywords", []) if str(x).strip()]}
    bad = [c for c in concepts if c not in concept_by_id()]
    if bad:
        raise ValueError(f"khái niệm không có trong từ điển: {bad}")
    return build_spec(concepts, question, spec.get("source") or "người sửa trên trang kết quả", custom=custom, require=req)


def upgrade_spec(question, spec, use_llm=True, use_cache=True):
    """A search spec saved from 2C-2 (no 'concepts'): if user-edited -> keeps the user's exact keywords (as a
    user-added concept); if machine-generated (rules or the old text-splitting fallback) -> REBUILT from the concept
    dictionary. A 2C-5 search spec -> left unchanged."""
    if spec and "concepts" in spec:
        return spec
    if spec and str(spec.get("source", "")).startswith("người sửa"):
        return normalize_spec(spec, question)
    return make_search_spec(question, use_llm=use_llm, use_cache=use_cache)


# ---------------------------------------------------------------- document index --------------------------------
def _citation_in(text):
    from checker.citation_presence_check import APA_CITATION_PATTERN
    from checker.compliance_checks_v1 import _IEEE_MARK
    return bool(APA_CITATION_PATTERN.search(text) or _IEEE_MARK.search(text))


def build_doc_index(pdf_path):
    """-> {'ok', 'reason', 'sections': [...], 'passages': [...]} -- uses semantic_checks.chapters_and_roles (the same
    line classification as /compliance). Each entry: chapter, title, page, body word count, has table/figure/citation."""
    import fitz
    from checker import semantic_checks as sc
    from pymupdf_lock import PYMUPDF_LOCK
    with PYMUPDF_LOCK:
        doc = fitz.open(str(pdf_path))
        try:
            chapters, _roles = sc.chapters_and_roles(doc)
        finally:
            doc.close()
    if not chapters:
        return {"ok": False, "reason": "không xác định được chương nội dung của báo cáo (không thấy tiêu đề chương)",
                "sections": [], "passages": []}
    sections = []
    for ch in chapters:
        first_page = next((p for _c, _l, p in ch["items"]), None)
        cur = {"chapter": ch["title"], "title": ch["title"], "page": first_page, "is_chapter": True, "body": [], "cats": []}
        sections.append(cur)
        prev_head = False
        for cat, line, page in ch["items"]:
            if cat == "heading":
                if (prev_head and not cur["is_chapter"] and not cur["body"]
                        and (_NUM_ONLY.match(cur["title"]) or _NUM_ONLY.match(line))):
                    cur["title"] = (cur["title"] + " " + line).strip()     # "1.1" + "Background"
                else:
                    cur = {"chapter": ch["title"], "title": line, "page": page, "is_chapter": False, "body": [], "cats": []}
                    sections.append(cur)
                prev_head = True
                continue
            prev_head = False
            cur["cats"].append((cat, line))
            if cat == "body":
                cur["body"].append((line, page))
    passages = []
    for si, s in enumerate(sections):
        text = " ".join(l for l, _p in s["body"])
        s["words"] = len(text.split())
        s["has_table"] = any(c == "table" or (c == "caption" and _TABLE_CAP.match(l)) for c, l in s["cats"])
        s["has_figure"] = any(c == "caption" and _FIG_CAP.match(l) for c, l in s["cats"])
        s["has_citation"] = _citation_in(text)
        s["text"] = text
        buf, page0 = [], None
        for line, page in s["body"]:
            if page0 is None:
                page0 = page
            buf.append(line)
            if sum(len(x.split()) for x in buf) >= PASSAGE_WORDS:
                passages.append({"section": si, "page": page0, "text": re.sub(r"\s+", " ", " ".join(buf))})
                buf, page0 = [], None
        if buf:
            passages.append({"section": si, "page": page0, "text": re.sub(r"\s+", " ", " ".join(buf))})
        del s["cats"]
        del s["body"]
    return {"ok": True, "reason": None, "sections": sections, "passages": passages}


# ---------------------------------------------------------------- verdict -------------------------------------------
def _struct_ok(sec, require):
    missing = [k for k, need in require.items() if need and not sec.get(f"has_{k}")]
    return not missing, missing


def _pick_passage(question, spec, passages):
    """BM25 is ONLY used to pick the displayed passage (not the verdict)."""
    if not passages:
        return None
    if len(passages) == 1:
        return passages[0]
    from step04_evidence_retrieval import BM25Retriever
    query = " ".join([question] + spec["body_keywords"] + spec["heading_keywords"][:5])
    return BM25Retriever([dict(p) for p in passages]).retrieve(query, top_k=1)[0]


def _excerpt(text):
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= EXCERPT_CHARS else t[:EXCERPT_CHARS - 1] + "…"


def excerpt_with(text, kws):
    """Excerpt (<= EXCERPT_CHARS if possible) CONTAINING the matched keywords. If it doesn't fit -> returns the WHOLE
    passage (the ~80-word passage)."""
    t = re.sub(r"\s+", " ", text).strip()
    if len(t) <= EXCERPT_CHARS:
        return t
    pos = sorted(m.start() for k in kws for m in [_rx(k).search(t.lower())] if m)
    if not pos:
        return _excerpt(t)
    for start in sorted({max(0, p - 60) for p in pos}):
        w = t[start:start + EXCERPT_CHARS]
        if all(_has(w, k) for k in kws):
            return ("…" if start else "") + w + ("…" if start + EXCERPT_CHARS < len(t) else "")
    return t


def _scope(secs, si):
    """Scope of 1 matched heading: sub-section -> just that section; CHAPTER TITLE -> THE WHOLE CHAPTER."""
    s = secs[si]
    if not s.get("is_chapter"):
        return [si]
    return [i for i in range(si, len(secs)) if secs[i]["chapter"] == s["chapter"]]


def _heading_hits(secs, heads, generic):
    """Sections whose title matches a heading keyword that is NOT generic -> {section index within scope: (title, keyword)}."""
    hits = {}
    for si, s in enumerate(secs):
        k = next((h for h in heads if h.lower() not in generic and _has(s["title"], h)), None)
        if k:
            for i in _scope(secs, si):
                hits.setdefault(i, (s["title"], k))
    return hits


def is_quality_judgment(question):
    """2C-6 task 2: a question that judges quality / degree (quality_judgment_patterns in content_concepts.json)."""
    pat = load_concepts().get("quality_judgment_patterns") or {}
    q = re.sub(r"\s+", " ", (question or "").lower())
    return any(_has(q, t) for t in (pat.get("vi") or []) + (pat.get("en") or []))


def evaluate_question(question, spec, index):
    """2C-5: -> dict with 'result' ∈ RESULTS, 'page', 'excerpt' (the SAME evidence passage, containing the matched
    keywords), 'matched_keywords', 'concept', 'signals', 'reason'. Does not use an LLM."""
    req_names = [k for k, v in (spec.get("require") or {}).items() if v]
    searched = {"concepts": spec.get("concepts") or [], "heading_keywords": spec.get("heading_keywords") or [],
                "body_keywords": spec.get("body_keywords") or [], "specific_keywords": spec.get("specific_keywords") or [],
                "require": req_names}
    base = {"question": question, "spec": spec, "searched": searched, "note": UNVERIFIED_NOTE,
            "page": None, "excerpt": None, "signals": [], "matched_keywords": [], "concept": None, "reason": None}
    if is_quality_judgment(question):
        return dict(base, result=UNCHECKABLE, reason=QUALITY_REASON)
    if not spec.get("concepts"):
        return dict(base, result=UNCHECKABLE, reason=NO_SEARCH_REASON)
    if not index.get("ok"):
        return dict(base, result=UNCHECKABLE, reason=index.get("reason"))
    secs, passages = index["sections"], index["passages"]
    generic = {g.lower() for g in load_concepts()["generic_headings"]}
    tried = []
    for cid in spec["concepts"]:
        kw = _concept_keywords(cid, spec.get("custom"))
        hits = _heading_hits(secs, kw["heading"], generic)
        cands = []
        for p in passages:
            sec = secs[p["section"]]
            ok, _missing = _struct_ok(sec, spec.get("require") or {})
            if not ok:
                continue
            body = list({k.lower(): k for k in kw["body"] if _has(p["text"], k)}.values())    # DIFFERENT keywords
            special = [k for k in kw["specific"] if _has(p["text"], k)]
            if len(body) >= 2:
                cands.append((p, body))
            elif special:
                cands.append((p, special[:1]))
        if cands:
            pref = [c for c in cands if c[0]["section"] in hits] or cands
            best = _pick_passage(question, spec, [p for p, _k in pref])
            p, kws = next((p, k) for p, k in pref if p is best or (p["text"] == best["text"] and p["page"] == best["page"]))
            s = secs[p["section"]]
            signals = [f"khái niệm '{cid}'", f"đoạn chứa từ khóa: {kws}"]
            if p["section"] in hits:
                signals.append(f"tiêu đề '{hits[p['section']][0]}' khớp '{hits[p['section']][1]}'")
            signals += [f"mục có {k}" for k in req_names]
            return dict(base, result=HAS_EVIDENCE, page=p["page"], excerpt=excerpt_with(p["text"], kws), signals=signals,
                        matched_keywords=kws, concept=cid, section=s["title"])
        best_n = max((len({k.lower() for k in kw["body"] if _has(p["text"], k)}) for p in passages), default=0)
        tried.append(f"khái niệm '{cid}': không đoạn nào có ≥ 2 từ khóa thân bài khác nhau hoặc 1 từ khóa đặc hiệu "
                     f"(nhiều nhất {best_n} từ khóa/đoạn)" + (f"; tiêu đề khớp: {len(set(t for t, _ in hits.values()))} mục" if hits else "")
                     + (f"; kèm mục có {req_names}" if req_names else ""))
    return dict(base, result=NOT_FOUND, reason="; ".join(tried))


def evaluate_questions(questions, specs, index):
    return [evaluate_question(q, sp, index) for q, sp in zip(questions, specs)]
