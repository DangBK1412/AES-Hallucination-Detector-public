# -*- coding: utf-8 -*-
"""
The LLM writes a short summary + proposes a classification for EACH criterion split out structurally
(checker/rubric_table_parse.py) -- round "2A-3", task 3. Paraphrasing is ALLOWED (quite unlike
checker/rubric_llm_extract.py v2, where the quote MUST be the literal text) -- so the anti-hallucination constraint
here is a NUMBER-GROUNDING constraint (every number in the short sentence must appear in the source cell), not a
"found verbatim" constraint. The short sentence is ALWAYS displayed NEXT TO the verbatim text + the level
descriptions (rubric_review.html) so the reviewer can compare them.

3 proposal types:
  (a) "tat_dinh" (deterministic) -- assigns 1 existing check function (catalogue limited by stream), OR links to 1
                                     criterion of ANOTHER already-approved rubric (e.g. QD 2020) -- `linked_criterion`.
  (b) "noi_dung" (content)       -- 2-5 yes/no evidence questions (ONLY extracted, not run -- for stage 2B).
  (c) "khong_kiem_duoc" (cannot be checked) -- with 1 reason from the fixed list (rubric_web.UNSUPPORTED_REASONS).

Shares the same fixed seed/options + caching mechanism as "2A-2d" (checker/ollama_local.py, UNCHANGED).
"""
import json
import re
from pathlib import Path

from checker import ollama_local as ol
from checker import rubric_llm_extract as rle

RUBRICS_DIR = Path(__file__).resolve().parent / "rubrics" / "uploaded"
FIXED_RUBRICS_DIR = Path(__file__).resolve().parent / "rubrics"   # 2C-8: a FIXED rubric = *.json directly in this directory
QD2020_PATH = Path(__file__).resolve().parent / "rubrics" / "qd2020_khoaluan.json"
QD2020_HASH = "qd2020-system-standard"  # a FAKE hash (doesn't go through content_hash() since it never goes through
                                        # /rubric approval) -- stable, used to identify it in the UI/logs, NOT used
                                        # to verify content integrity.

# Display group for the UI filter (Task 1 "2A-3f") -- derived from the id, does NOT affect grading/checking logic,
# only lets the reviewer filter quickly in a long linked-criteria list. Matched IN ORDER (e.g. "TOC" must be checked
# before "STRUCT" since STRUCT13-TOC-01 contains both words).
_GROUP_RULES = [
    ("TOC", "mục lục"), ("REFLIST", "danh mục tham khảo"), ("CITE", "trích dẫn"), ("TABFIG", "bảng/hình"),
    ("ABBR", "viết tắt"), ("LEGALDOC", "văn bản pháp luật"), ("APPENDIX", "phụ lục"), ("SUBSEC", "cấu trúc"),
    ("STRUCT", "cấu trúc"), ("FMT", "định dạng"), ("SEM", "nội dung/ngữ nghĩa"), ("BINDING", "đóng quyển"),
    ("SUBMISSION", "nộp bài"),
]


def _group_label_for_id(crit_id):
    if not crit_id:
        return "khác"
    for needle, label in _GROUP_RULES:
        if needle in crit_id:
            return label
    return "khác"


def _item(rubric_hash, rubric_name, c):
    return {"rubric_hash": rubric_hash, "rubric_name": rubric_name, "id": c.get("id"), "sub": c.get("sub"),
            "quote": c.get("quote", ""), "group": _group_label_for_id(c.get("id"))}


def _fixed_rubrics():
    """2C-8: the system's FIXED rubrics — QD 2020 first, then other checker/rubrics/*.json files by filename
    (does NOT include the uploaded/ directory). -> [(rubric_hash, rubric_name, criteria)] in a stable order."""
    from checker import rubric_loader as _rl
    out = []
    if QD2020_PATH.is_file():
        try:
            d = json.loads(QD2020_PATH.read_text(encoding="utf-8"))
            out.append((QD2020_HASH, "QĐ 2020 (rubric chuẩn của hệ thống, không qua duyệt)", d.get("criteria", [])))
        except (OSError, json.JSONDecodeError):
            pass
    if FIXED_RUBRICS_DIR.is_dir():
        for path in sorted(FIXED_RUBRICS_DIR.glob("*.json")):
            if path.resolve() == QD2020_PATH.resolve():
                continue
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append((d.get("content_hash") or _rl.content_hash(d), d.get("name", path.name), d.get("criteria", [])))
    return out


def list_llm_linkable_criteria():
    """2C-8 (BUG FIX): the link catalogue given to the LLM — ONLY fixed rubrics (_fixed_rubrics), sorted within each
    rubric by (id, sub). Does NOT include user-uploaded rubrics (checker/rubrics/uploaded/: random, incrementing
    filenames -> the prompt changes every time, the LLM cache never hits, and the same rubric gets classified
    differently depending on what was saved before it)."""
    out = []
    for h, name, crits in _fixed_rubrics():
        for c in sorted(crits, key=lambda c: (str(c.get("id") or ""), str(c.get("sub") or ""))):
            out.append(_item(h, name, c))
    return out


def list_linkable_criteria():
    """-> [{'rubric_hash','rubric_name','id','sub','quote','group'}] for the REVIEWER to pick a link on /rubric and
    to look up a chosen link: fixed rubrics (QD 2020 keeps file order — checker/rubric_interpret filters the QD
    2020 part out of this; other fixed rubrics, 2C-8, so LLM-proposed links to them can be looked up) + every
    APPROVED rubric (checker/rubrics/uploaded/*.json).
    The catalogue given to the LLM is list_llm_linkable_criteria(). Reads directly from disk, not through
    rubric_web.py's _list_saved_rubrics() (avoids a circular module dependency)."""
    out = [_item(h, name, c) for h, name, crits in _fixed_rubrics() for c in crits]
    if RUBRICS_DIR.is_dir():
        import os
        for fn in sorted(os.listdir(RUBRICS_DIR)):
            if not fn.endswith(".json"):
                continue
            try:
                d = json.loads((RUBRICS_DIR / fn).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            # A file saved via /rubric does NOT contain content_hash (rubric_loader computes it at load time) --
            # recompute it with that same function, otherwise every saved rubric would have an EMPTY hash and
            # criteria sharing an id across rubrics would overwrite each other.
            from checker import rubric_loader as _rl
            rubric_hash = d.get("content_hash") or _rl.content_hash(d)
            rubric_name = d.get("name", fn)
            for c in d.get("criteria", []):
                out.append(_item(rubric_hash, rubric_name, c))
    return out

# The ORIGINAL list (round "2A-3", task 3c) + "tham chiếu văn bản khác" (references another document) kept from
# round "2A-2e" (still usable when the reviewer manually assigns the reason on the review screen, even though the
# LLM in this round prefers proposing "linked_criterion" instead of this reason when another rubric is available
# to link to -- see rubric_web.UNSUPPORTED_REASONS = REASONS, the single source of truth).
REASONS = ("ngoài phạm vi file báo cáo", "cần vấn đáp", "cần mã nguồn", "cần đánh giá chất lượng của người chấm",
          "tham chiếu văn bản khác", "cần công cụ đạo văn", "khác")

# Signals that a question still carries a QUALITY JUDGMENT (subjective) rather than objective yes/no evidence
# (round "2A-3f" task 2c, previously defined in rubric_web.py -- moved here so /rubric (which only WARNS) and the
# single-step pipeline 2C-1 (which DROPS flagged questions, logging what was dropped) share ONE list).
QUALITY_LANGUAGE_RE = re.compile(
    r"rõ ràng|tốt (không|chưa)|đầy đủ (không|chưa)|có thuyết phục|thuyết phục (không|chưa)|"
    r"hợp lý (không|chưa)|chất lượng|hiệu quả (không|chưa)|xuất sắc|ấn tượng|sâu sắc", re.IGNORECASE)

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _source_text(criterion):
    """All of the 'source cell' text for 1 criterion (the criterion sentence + the level descriptions) -- used as
    the anti-hallucination grounding for NUMBERS in the short sentence. Does NOT include admin_note (the grader's
    internal note, not a requirement)."""
    parts = [criterion["quote"]]
    for lvl in criterion["levels"].values():
        if lvl.get("desc"):
            parts.append(str(lvl["desc"]))
        if lvl.get("value") is not None:
            parts.append(str(lvl["value"]))
    return " ".join(parts)


def ungrounded_numbers(short_sentence, criterion):
    """-> list of numbers appearing in the short sentence but NOT present in the 'source cell' (empty = fully
    grounded in numbers)."""
    src_numbers = set(_NUM_RE.findall(_source_text(criterion)))
    sent_numbers = _NUM_RE.findall(short_sentence or "")
    return [n for n in sent_numbers if n not in src_numbers]


def _levels_text(criterion):
    lines = []
    for col in sorted(criterion["levels"]):
        lvl = criterion["levels"][col]
        lines.append(f"  [{col}] giá trị={lvl.get('value')!r}, mô tả={lvl.get('desc')!r}")
    return "\n".join(lines) or "  (không có mức)"


def _linkable_catalogue(linkable, limit=120):
    lines = []
    for item in linkable[:limit]:
        lines.append(f"- rubric_hash={item['rubric_hash']}, id={item['id']}, sub={item['sub']!r}: {item['quote'][:100]}")
    return "\n".join(lines) if lines else "(chưa có rubric nào đã duyệt để liên kết)"


def _prompt(criterion, allowed_functions, linkable):
    return f"""Bạn là công cụ hỗ trợ xây rubric đánh giá báo cáo. Đọc 1 TIÊU CHÍ từ phiếu chấm dưới đây (câu tiêu chí
+ các mức điểm kèm mô tả) và:

1. Viết 1 CÂU NGẮN nêu "cần kiểm gì trên file báo cáo" -- CHỈ dùng chữ/số CÓ TRONG tiêu chí + mô tả mức dưới đây,
   KHÔNG thêm yêu cầu nào không có trong đó, KHÔNG suy diễn thêm con số.
2. Đề xuất PHÂN LOẠI, đúng 1 trong 3:
   a) "tat_dinh" -- NẾU khớp 1 hàm trong DANH MỤC PHÉP KIỂM dưới đây -> trả "function": "<tên hàm>"; HOẶC nếu
      tiêu chí này bản chất là tham chiếu tới MỘT HAY NHIỀU tiêu chí ĐÃ CÓ của rubric khác (xem DANH MỤC LIÊN KẾT)
      -> trả "linked_criteria": [{{"rubric_hash":"...", "id":"...", "sub":...}}, ...] (copy CHÍNH XÁC từ danh mục,
      liệt kê ĐỦ mọi tiêu chí liên quan, không chỉ 1).
   b) "noi_dung" -- nếu cần đọc hiểu/đánh giá nội dung báo cáo (không đo được bằng quy tắc cố định) -> trả
      "questions": [2 đến 5 câu hỏi CÓ/KHÔNG dùng để tìm bằng chứng trong báo cáo].
   c) "khong_kiem_duoc" -- nếu ngoài khả năng của hệ thống (vấn đáp, mã nguồn, đạo văn, đánh giá của người chấm...)
      -> trả "reason": đúng 1 trong {list(REASONS)}.

DANH MỤC PHÉP KIỂM (chỉ dùng tên trong danh sách này cho "function"):
{rle._catalogue(allowed_functions)}

DANH MỤC LIÊN KẾT (tiêu chí của các rubric ĐÃ DUYỆT, dùng cho "linked_criterion"):
{_linkable_catalogue(linkable)}

TIÊU CHÍ cần xử lý:
Câu tiêu chí: {criterion['quote']!r}
Các mức điểm kèm mô tả:
{_levels_text(criterion)}

Trả CHÍNH XÁC 1 JSON object: {{"short_sentence": "...", "classification": "tat_dinh"|"noi_dung"|"khong_kiem_duoc",
"function": "<tên hàm>"|null, "linked_criteria": [{{...}}, ...]|null, "questions": [...]|null, "reason": "..."|null}}"""


def _guidance_link_prompt(criteria, guidance_units):
    crit_list = "\n".join(f"- source={c['source']!r}: {c['quote'][:100]!r}" for c in criteria)
    unit_list = "\n".join(f"[{u['n']}] {u['text']}" for u in guidance_units)
    return f"""Dưới đây là danh sách TIÊU CHÍ chấm điểm (mỗi dòng có 'source' định danh) và danh sách ĐƠN VỊ hướng
dẫn/bối cảnh (đánh số [n], trích từ phần giải thích chung của phiếu chấm).

Với MỖI đơn vị hướng dẫn THẬT SỰ làm rõ thêm cho 1 tiêu chí cụ thể (ví dụ đơn vị nói về cách đánh giá kết quả thì
gắn vào tiêu chí về kết quả), trả về {{"unit": <n>, "criterion_source": "<source của tiêu chí đó, COPY CHÍNH XÁC>"}}.
Đơn vị không liên quan tiêu chí nào thì BỎ QUA (không trả gì cho đơn vị đó).

Tiêu chí:
{crit_list}

Đơn vị hướng dẫn:
{unit_list}

Trả CHÍNH XÁC 1 JSON array, rỗng [] nếu không có liên kết nào."""


def propose_guidance_links(criteria, guidance_units, use_cache=True, failures=None):
    """-> {source: [unit_n, ...]} -- proposes attaching INSTRUCTION units to the related criteria as context (round "2A-3"
    task 3, the instructions part). ONLY a proposal -- the reviewer can remove it on the review screen (rubric_review.html)."""
    out = {c["source"]: [] for c in criteria}
    if not guidance_units or not criteria:
        return out
    # 2C-4: an Ollama error (unreachable, crash, timeout, empty reply) -> recorded in `failures`, NOT silently treated as "no
    # links"
    if not ol.is_server_reachable():
        if failures is not None:
            failures.append({"step": "đề xuất liên kết hướng dẫn", "units": [u["n"] for u in guidance_units],
                             "error": "Ollama không chạy/không tới được"})
        return out
    valid_sources = set(out.keys())
    try:
        raw = ol.call(_guidance_link_prompt(criteria, guidance_units), use_cache=use_cache)
        items = ol.extract_json(raw)
    except ol.OllamaUnavailable as e:
        if failures is not None:
            failures.append({"step": "đề xuất liên kết hướng dẫn", "units": [u["n"] for u in guidance_units],
                             "error": str(e)[:300]})
        return out
    except ValueError:
        return out
    if not isinstance(items, list):
        return out
    units_by_n = {u["n"]: u for u in guidance_units}
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            n = int(it.get("unit"))
        except (TypeError, ValueError):
            continue
        src = it.get("criterion_source")
        if n in units_by_n and src in valid_sources and n not in out[src]:
            out[src].append(n)
    return out


def rewrite_and_classify(criterion, allowed_functions, linkable, use_cache=True, num_predict=None, cache_salt=None):
    """-> a dict to add to `criterion`: short_sentence, ungrounded_numbers, classification, function,
    linked_criteria (a list, round "2A-3f" task 1b -- SEVERAL criteria, not just 1), questions, reason, llm_error
    (str|None). Does NOT edit `criterion` in place -- returns a copy."""
    out = dict(criterion, short_sentence=None, classification=None, function=None, linked_criteria=[],
              questions=None, reason=None, ungrounded_numbers_list=[], llm_error=None, out_of_catalog=False,
              llm_failed=False)
    # llm_failed (2C-4): True on an INFRASTRUCTURE ERROR (Ollama unreachable / process crash / timeout / empty reply) -- the
    # criterion is NOT PROCESSED, the caller must report the error + not store the result (unlike broken JSON = the model's real output)
    # out_of_catalog (2C-1): True when the LLM returns a type/function/link/reason OUTSIDE the allowed catalogue (the result has been
    # forced to "khac"/dropped) -- the one-step flow labels these decisions "chưa chắc" (uncertain).
    if not ol.is_server_reachable():
        out["llm_error"] = "Ollama không chạy/không tới được."
        out["llm_failed"] = True
        return out
    try:
        extra = {} if num_predict is None else {"num_predict": num_predict}   # the old call is unchanged (2A-3, /rubric)
        if cache_salt is not None:
            extra["cache_salt"] = cache_salt
        raw = ol.call(_prompt(criterion, allowed_functions, linkable), use_cache=use_cache, **extra)
        obj = ol.extract_json(raw)
    except ol.OllamaUnavailable as e:
        out["llm_error"] = f"Ollama lỗi (chưa xử lý): {e}"
        out["llm_failed"] = True
        return out
    except ValueError as e:
        out["llm_error"] = f"LLM lỗi/không parse được JSON: {e}"
        return out
    if not isinstance(obj, dict):
        out["llm_error"] = "LLM không trả về object JSON."
        return out

    short_sentence = (obj.get("short_sentence") or "").strip()
    out["short_sentence"] = short_sentence
    out["ungrounded_numbers_list"] = ungrounded_numbers(short_sentence, criterion)

    cls = obj.get("classification")
    # 2C-5 task 0c (BUG FIX): allowed_functions=None (stream unclear) used to mean "accept ANY name" -> an LLM-returned name
    # that doesn't exist (code_quality, 'SRC-GradingSheet!A4:E6') still became "tất định — đủ tham số — sẽ kiểm". Now checked
    # against the WHOLE check catalogue.
    valid_functions = set(allowed_functions) if allowed_functions is not None else set(rle.catalogue_functions())
    linkable_keys = {(it["rubric_hash"], it["id"], it["sub"]) for it in linkable}

    if cls == "tat_dinh":
        fn = obj.get("function")
        lcs = obj.get("linked_criteria")
        valid_links = [lc for lc in lcs if isinstance(lc, dict)
                      and (lc.get("rubric_hash"), lc.get("id"), lc.get("sub")) in linkable_keys] if isinstance(lcs, list) else []
        if isinstance(fn, str) and (valid_functions is None or fn in valid_functions):
            out["classification"], out["function"] = "tat_dinh", fn
        elif valid_links:
            out["classification"], out["linked_criteria"] = "tat_dinh", valid_links
            if isinstance(lcs, list) and len(valid_links) < len(lcs):
                out["llm_error"] = f"{len(lcs) - len(valid_links)} liên kết LLM đề xuất không khớp danh mục, đã loại"
                out["out_of_catalog"] = True
        elif isinstance(fn, str) and fn.strip() and not lcs:
            # 2C-5 task 0c: a check name OUTSIDE the catalogue -> treated as "no suitable check", NO exception; the
            # LLM-proposed name is kept for the reviewer to see
            out["classification"], out["reason"] = "khong_kiem_duoc", "khác"
            out["out_of_catalog"] = True
            out["llm_proposed_function"] = fn
            out["reason_detail"] = f"chưa có phép kiểm phù hợp — LLM đề xuất {fn!r} (không có trong danh mục, không chạy)"
        else:
            out["classification"], out["reason"] = "khong_kiem_duoc", "khác"
            out["out_of_catalog"] = True
            out["llm_error"] = f"LLM đề xuất 'tat_dinh' nhưng function/linked_criteria không hợp lệ: {fn!r}/{lcs!r}"
    elif cls == "noi_dung":
        qs = obj.get("questions")
        if isinstance(qs, list) and 2 <= len([q for q in qs if isinstance(q, str) and q.strip()]) <= 5:
            out["classification"], out["questions"] = "noi_dung", [q.strip() for q in qs if isinstance(q, str) and q.strip()]
        else:
            out["classification"], out["reason"] = "khong_kiem_duoc", "khác"
            out["llm_error"] = f"LLM đề xuất 'noi_dung' nhưng questions không hợp lệ (cần 2-5 câu): {qs!r}"
    elif cls == "khong_kiem_duoc":
        reason = obj.get("reason")
        out["classification"] = "khong_kiem_duoc"
        out["reason"] = reason if reason in REASONS else "khác"
        if reason not in REASONS:
            out["out_of_catalog"] = True
    else:
        out["classification"], out["reason"] = "khong_kiem_duoc", "khác"
        out["out_of_catalog"] = True
        out["llm_error"] = f"LLM trả classification không hợp lệ: {cls!r}"
    return out
