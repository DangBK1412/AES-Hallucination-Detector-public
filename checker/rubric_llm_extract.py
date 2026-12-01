# -*- coding: utf-8 -*-
"""
A rubric reader using a local LLM (round 33 "2A-2", task 3) — extracts criteria FROM the rubric TEXT already converted to
text (checker/rubric_pdf_reader.py), within the chosen stream profile (checker/stream_profile_loader.py).

ANTI-FABRICATION CONSTRAINTS (mandatory, non-negotiable):
  1. Each criterion's VERBATIM `quote` must be findable in the rubric text (compared AFTER normalizing whitespace,
     using checker.rubric_pdf_reader.locate()) -- if not found it's DROPPED, recorded in the `rejected_not_grounded` list.
  2. Each numeric/string parameter must have a `param_source` (excerpt) CONTAINING EXACTLY that value -- otherwise that
     parameter is dropped (no forcing to the nearest value); if the function needs a parameter and no value could be
     extracted, the criterion is dropped (see `_verify_params`).
  3. `check.function` must be in the CATALOGUE (eval/rubric_params_registry.json, excluding `_capabilities`/`_readme`)
     -- the LLM is given exactly this list in the prompt; a value the LLM returns that ISN'T in the catalogue -> that
     criterion gets `kind="không kiểm được"`, note "hệ thống chưa hỗ trợ giá trị X" (not forced to a similar function).
  4. check_line_spacing/check_first_line_indent when the rubric requires a font/size different from the calibration point:
     ALREADY yields "không kiểm được" on its own in compliance_checks_v1 (2A-1b) -- this reader does NOT handle it again,
     it only extracts parameters like for other functions.
  5. Running twice on the SAME text must give the SAME result (temperature=0, fixed seed — checker.ollama_local).

Content criteria (kind="nội dung"): the LLM proposes 2-5 yes/no questions -- ONLY extracted and displayed, NOT graded (a
fixed status "nội dung — chưa kiểm, chờ giai đoạn sau", no check is called).
"""
import json
import re
from pathlib import Path

from checker import ollama_local as ol
from checker import rubric_pdf_reader as rpr
from checker import rubric_unit_split as rus
from checker import rubric_value_rules as rvr

REGISTRY_PATH = Path(__file__).resolve().parent / "rubric_params_registry.json"
# Word budget per chunk (leaving budget for the catalogue+instructions+output within NUM_CTX=10240 -- see ollama_config.py).
# A parameter, recorded in the changes file.
CHUNK_WORDS = 900
NOT_FOUND_LABEL = "hệ thống chưa hỗ trợ (không khớp danh mục phép kiểm)"
# 2C-4 added this option to the v2 check-assignment prompt; 2C-5 task 0a REVERTED the prompt (it lost 2 type-A criteria on
# QCE) -- the value is still ACCEPTED if the LLM returns it (the schema is kept, harmless).
NO_CHECK = "KHONG_CO_PHEP_KIEM"
UNSUPPORTED_LABEL = "không kiểm được — chưa có phép kiểm phù hợp"


def _failure(failures, step, units, err):
    """2C-4 task 2: records 1 LLM/Ollama error (connection, process crash, timeout, empty reply) -- must NOT be treated as
    "no criteria"/"not found". `units`: the indexes of the units left unprocessed because of this error."""
    if failures is not None:
        failures.append({"step": step, "units": sorted(set(units)), "error": str(err)[:300]})


def catalogue_functions():
    """The names of EVERY check in the catalogue (the parameter registry), excluding _readme/_capabilities."""
    d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return [fn for fn in d if fn not in ("_readme", "_capabilities")]


def _catalogue(allowed_functions=None):
    """-> a string describing the check functions + valid parameters, used in the prompt (exactly the 'only assign checks
    in the catalogue' constraint). _capabilities/_readme aren't included (they aren't criterion-level checks).
    `allowed_functions` (round 33, task 3): limits the catalogue to the chosen stream profile ('within the stream
    profile') — None = everything."""
    d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    lines = []
    for fn, params in d.items():
        if fn in ("_readme", "_capabilities"):
            continue
        if allowed_functions is not None and fn not in allowed_functions:
            continue
        if not params:
            lines.append(f"- {fn}: không có tham số")
        else:
            pnames = ", ".join(f"{p} ({spec.get('type')})" for p, spec in params.items())
            lines.append(f"- {fn}: tham số {pnames}")
    return "\n".join(lines)


def _fold(t):
    return re.sub(r"\s+", " ", t).strip()


def _chunks(extracted):
    """Splits the rubric text into blocks of ~CHUNK_WORDS words, KEEPING each block's page number (the page of the block's
    first sentence) so rpr.locate() still finds the right page when verifying."""
    words_with_page = []
    for p in extracted["pages"]:
        for w in p["text"].split():
            words_with_page.append((w, p["page"]))
    for i in range(0, len(words_with_page), CHUNK_WORDS):
        chunk = words_with_page[i:i + CHUNK_WORDS]
        if chunk:
            yield " ".join(w for w, _ in chunk)


def _criteria_prompt(chunk_text, allowed_functions=None):
    return f"""Bạn là công cụ trích tiêu chí quy định trình bày từ văn bản rubric. Dưới đây là MỘT ĐOẠN của rubric.

DANH MỤC PHÉP KIỂM hợp lệ (CHỈ được gán function nằm trong danh mục này, không tự đặt tên khác):
{_catalogue(allowed_functions)}

Với MỖI yêu cầu/tiêu chí trình bày cụ thể bạn thấy trong đoạn văn bản (bỏ qua câu không phải yêu cầu trình bày), trả về
một phần tử JSON với các trường:
  "quote": câu NGUYÊN VĂN (copy chính xác từ đoạn văn bản, không diễn giải, không rút gọn) chứa yêu cầu đó.
  "function": MỘT tên trong danh mục trên khớp với yêu cầu, hoặc "KHONG_RO" nếu không có hàm nào trong danh mục phù hợp.
  "params": object các tham số (CHỈ những tham số hàm đó có khai trong danh mục) VÀ "param_source" cho mỗi tham số là
            đoạn trích NGUYÊN VĂN (từ quote hoặc gần đó) chứa đúng giá trị số/chuỗi đó. Nếu không chắc giá trị, BỎ
            tham số đó (đừng đoán số gần giống).

Trả CHÍNH XÁC một JSON array (có thể rỗng [] nếu đoạn này không có yêu cầu trình bày nào), KHÔNG thêm giải thích.

Đoạn văn bản:
\"\"\"
{chunk_text}
\"\"\""""


def _content_questions_prompt(full_text_excerpt):
    return f"""Đọc đoạn rubric dưới đây. Nếu nó có yêu cầu về NỘI DUNG học thuật (không phải trình bày/hình thức), đề
xuất 2 đến 5 câu hỏi CÓ/KHÔNG mà một người đọc bài nộp có thể trả lời được bằng cách tìm MỘT đoạn trong bài (ví dụ "có
mục thực nghiệm không", "có bảng số liệu kết quả không", "có so sánh với phương pháp khác không", "có nêu hạn chế không").
Câu hỏi phải hỏi về BÀI NỘP được kiểm (báo cáo/khóa luận/bài báo của người nộp), KHÔNG hỏi về chính tài liệu rubric,
quy trình chấm, lịch, người chấm hay số liệu thống kê của nơi chấm.
Mỗi câu hỏi phải có "quote" là câu NGUYÊN VĂN trong đoạn rubric dưới đây làm căn cứ.

Trả CHÍNH XÁC JSON array các object {{"question": "...", "quote": "..."}}, rỗng [] nếu không có yêu cầu nội dung nào.

Đoạn văn bản:
\"\"\"
{full_text_excerpt[:3000]}
\"\"\""""


def _load_param_specs():
    d = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    d.pop("_readme", None)
    d.pop("_capabilities", None)
    return d


def _verify_params(function, raw_params, chunk_text):
    """Checks each parameter: it must have a 'param_source' CONTAINING EXACTLY the value (comparing the stringified value),
    and that param_source must REALLY exist in chunk_text (after whitespace normalization). Returns (clean_params,
    dropped: [(name, reason, raw_pval)]) -- `raw_pval` (round "2A-2b", task 2) KEEPS the value the LLM returned for this
    parameter as is, used to CLASSIFY the drop reason (measurable: a different number style such as Vietnamese/unit/
    words-for-numbers, or the LLM not following the {value,param_source} shape that was asked for)."""
    specs = _load_param_specs().get(function, {})
    clean, rejected = {}, []
    for pname, pval in (raw_params or {}).items():
        if pname not in specs:
            rejected.append((pname, "tham số không có trong danh mục của hàm này", pval))
            continue
        src = pval.get("param_source") if isinstance(pval, dict) else None
        value = pval.get("value") if isinstance(pval, dict) else pval
        if src is None or _fold(src) not in _fold(chunk_text):
            rejected.append((pname, "không có đoạn nguồn thật trong văn bản chứa giá trị này", pval))
            continue
        if value is None or (isinstance(value, str) and str(value) not in src):
            rejected.append((pname, "đoạn nguồn không chứa đúng giá trị", pval))
            continue
        # round "2A-2c": rubric_loader.py's _check_type() (shared with loading rubrics from disk) -- caught here that
        # the LLM once returned "3.5" (a string) for margin_spec_cm (a dict type) and it PASSED the earlier check (the string
        # "3.5" is in src) -- the missing check of the DATA TYPE per the registry was the reason. Not reloaded from the dict; the function is imported directly.
        from checker.rubric_loader import _check_type
        type_errs = _check_type(value, specs[pname], pname)
        if type_errs:
            rejected.append((pname, f"sai kiểu dữ liệu theo registry ({'; '.join(type_errs)})", pval))
            continue
        clean[pname] = value
    return clean, rejected


def extract_criteria(extracted, allowed_functions=None):
    """-> {'criteria': [...], 'rejected_not_grounded': [...], 'rejected_bad_params': [...], 'content_questions': [...],
    'ollama_available': bool}. criteria[i]: {'quote','page','function'|None,'kind','params','note'}.
    `allowed_functions` (round 33, task 3): limited to the chosen stream profile (a set of function names, None = everything)."""
    if not ol.is_server_reachable():
        return {"criteria": [], "rejected_not_grounded": [], "rejected_bad_params": [], "content_questions": [],
                "ollama_available": False, "error": "Ollama không chạy/không tới được — không trích được tiêu chí."}

    criteria, rejected_not_grounded, rejected_bad_params = [], [], []
    seen_quotes = set()
    valid_functions = set(_load_param_specs().keys()) if allowed_functions is None else set(allowed_functions)
    for chunk in _chunks(extracted):
        try:
            raw = ol.call(_criteria_prompt(chunk, allowed_functions))
            items = ol.extract_json(raw)
        except (ol.OllamaUnavailable, ValueError) as e:
            rejected_not_grounded.append({"quote": None, "reason": f"LLM lỗi/không parse được JSON: {e}"})
            continue
        if not isinstance(items, list):
            continue
        for it in items:
            quote = (it.get("quote") or "").strip()
            if not quote:
                continue
            fold_key = _fold(quote)
            if fold_key in seen_quotes:
                continue  # duplicate of the previous chunk (chunk boundaries overlap by words) -- not added twice
            page = rpr.locate(extracted, quote)
            if page is None:
                rejected_not_grounded.append({"quote": quote, "reason": "câu không tìm thấy trong văn bản rubric (sau chuẩn hóa khoảng trắng)"})
                continue
            seen_quotes.add(fold_key)
            fn = it.get("function")
            if fn == "KHONG_RO" or fn not in valid_functions:
                criteria.append({"quote": quote, "page": page, "function": None, "kind": "không kiểm được",
                                 "params": {}, "note": f"{NOT_FOUND_LABEL}: {fn!r}"})
                continue
            clean_params, bad = _verify_params(fn, it.get("params"), chunk)
            for pname, reason, raw_pval in bad:
                rejected_bad_params.append({"quote": quote, "function": fn, "param": pname, "reason": reason,
                                            "raw_value": raw_pval})
            criteria.append({"quote": quote, "page": page, "function": fn, "kind": "tất định", "params": clean_params,
                             "note": None})

    content_questions, cq_rejected = _extract_content_questions(extracted)
    rejected_not_grounded.extend(cq_rejected)

    return {"criteria": criteria, "rejected_not_grounded": rejected_not_grounded, "rejected_bad_params": rejected_bad_params,
            "content_questions": content_questions, "ollama_available": True}


def _extract_content_questions(extracted, source_text=None, failures=None):
    """-> (content_questions, rejected_not_grounded) -- split out of extract_criteria() (round "2A-2b", task 4) so
    v2 can reuse it WITHOUT rerunning the whole v1 criterion extraction (which is expensive, running the LLM many times).
    2C-3: `source_text` (v2 passes the text of the TARGET A/B units -- requirements for the submission / grading criteria)
    instead of the full text, so questions aren't generated from grader instructions / the procedure; questions mentioning
    the rubric document itself / the grading procedure (rubric_object_config.json: rubric_self_terms) are BLOCKED, recorded
    in rejected."""
    content_questions, rejected = [], []
    full = source_text if source_text is not None else rpr.full_text(extracted)
    self_terms = _object_config()["rubric_self_terms"]
    try:
        raw = ol.call(_content_questions_prompt(full))
        for q in ol.extract_json(raw):
            quote = (q.get("quote") or "").strip()
            page = rpr.locate(extracted, quote)
            if page is None:
                rejected.append({"quote": quote, "reason": "câu hỏi nội dung: quote không tìm thấy trong rubric"})
                continue
            hit = next((t for t in self_terms if _kw_hit(q.get("question", ""), t)), None)
            if hit:
                rejected.append({"quote": quote, "question": q.get("question", ""),
                                 "reason": f"câu hỏi nội dung hỏi về chính tài liệu rubric/quy trình chấm (nhắc '{hit}')"})
                continue
            content_questions.append({"question": q.get("question", ""), "quote": quote, "page": page,
                                      "kind": "nội dung", "status": "nội dung — chưa kiểm, chờ giai đoạn sau"})
    except ol.OllamaUnavailable as e:
        _failure(failures, "sinh câu hỏi nội dung", [], e)   # 2C-4: NOT silently treated as "no questions"
    except ValueError:
        pass
    return content_questions, rejected


# =============================================================================
# V2 (round "2A-2b", task 4) -- "EXTRACT BY CHOOSING A NUMBER, NOT RE-COPYING THE SENTENCE". Type: REFINEMENT (a design chosen
# AFTER seeing the measured errors on QĐ 2020 in the previous round -- v2's measurements on QĐ 2020 are NO LONGER
# independent, only "in-sample").
#
# Differences from v1:
#   - The LLM ONLY returns {unit, function} (NO quote) -- quote = the VERBATIM numbered unit (rubric_unit_split.py),
#     so "không khớp verbatim" (no verbatim match) can no longer happen since there's no LLM rephrasing.
#   - Numeric values are preferably extracted DETERMINISTICALLY (rubric_value_rules.py) from that very unit -- the LLM is
#     only asked when the rules extract nothing, and a value the LLM proposes STILL goes through _verify_params() exactly
#     as in v1 (the checks aren't loosened).
# =============================================================================
UNITS_PER_CHUNK = 60


def _unit_chunks(units):
    for i in range(0, len(units), UNITS_PER_CHUNK):
        yield units[i:i + UNITS_PER_CHUNK]


def _criteria_prompt_v2(unit_chunk, allowed_functions=None):
    listing = "\n".join(f"[{u['n']}] {u['text']}" for u in unit_chunk)
    return f"""Bạn là công cụ phân loại ĐƠN VỊ văn bản rubric quy định trình bày. Mỗi đơn vị đã được đánh số [n].

DANH MỤC PHÉP KIỂM hợp lệ (CHỈ được gán function nằm trong danh mục này):
{_catalogue(allowed_functions)}

Với MỖI đơn vị dưới đây THẬT SỰ là một yêu cầu trình bày cụ thể (bỏ qua đơn vị không phải yêu cầu, như mục lục,
ví dụ minh họa, tiêu đề mục), trả về một phần tử {{"unit": <số n>, "function": "<tên hàm trong danh mục, hoặc KHONG_RO>"}}.
KHÔNG chép lại chữ của đơn vị, CHỈ trả số và tên hàm.

Trả CHÍNH XÁC một JSON array, rỗng [] nếu không có đơn vị nào phù hợp.

Các đơn vị:
{listing}"""


CONTEXT_WINDOW = 4  # the number of neighboring units (both directions) ALSO read when 1 unit lacks enough parameters -- Task 3a "2A-2c":
                    # the sentence "le tren...; le duoi...; ..." is split at ';' into 4 consecutive units, all 4 must be read.


def _context_window_text(units_list, idx, window=CONTEXT_WINDOW):
    """-> the joined text of the unit at `idx` + at most `window` ADJACENT units on each side (in the SAME order of
    appearance) -- used when the deterministic rules can't extract enough parameters from 1 unit (a sentence split at ';'
    into several consecutive clauses)."""
    lo, hi = max(0, idx - window // 2), min(len(units_list), idx + window // 2 + 1)
    return " ".join(u["text"] for u in units_list[lo:hi])


def _llm_propose_param_prompt(function, context_text, missing_params):
    pnames = ", ".join(missing_params)
    return f"""Đọc đoạn văn bản rubric dưới đây. Hàm kiểm "{function}" cần tham số: {pnames}. Nếu đoạn văn bản CÓ chứa
giá trị cho tham số đó, trả JSON object {{"<tên tham số>": {{"value": <giá trị>, "param_source": "<đoạn trích NGUYÊN
VĂN trong văn bản dưới đây chứa đúng giá trị đó>"}}, ...}}. Chỉ gồm tham số TÌM THẤY được, bỏ qua tham số không thấy.
Nếu không tìm thấy tham số nào, trả {{}}.

Văn bản:
\"\"\"
{context_text}
\"\"\""""


def _llm_propose_params(function, context_text, missing_params, use_cache=True, failures=None, unit_n=None):
    """-> a dict of LLM-proposed parameters (NOT yet source-checked — call _verify_params() afterwards) -- Task 3c "2A-2c":
    only called when the deterministic rules (rubric_value_rules.py) can't extract enough, and the proposed values STILL
    have to pass exactly the old source check. 2C-4: an Ollama error -> recorded in `failures` (not silently treated as
    "no parameters")."""
    try:
        raw = ol.call(_llm_propose_param_prompt(function, context_text, missing_params), use_cache=use_cache)
        obj = ol.extract_json(raw)
        return obj if isinstance(obj, dict) else {}
    except ol.OllamaUnavailable as e:
        _failure(failures, "đề xuất tham số", [unit_n] if unit_n is not None else [], e)
        return {}
    except ValueError:
        return {}


# =============================================================================
# 2C-3 (after the out-of-sample QCE trial): CLASSIFYING the units' TARGET + BLOCKING SILENT MISASSIGNMENT. General config:
# eval/rubric_object_config.json.
# =============================================================================
OBJECT_CONFIG_PATH = Path(__file__).resolve().parent / "rubric_object_config.json"
_object_config_cache = None


def _object_config():
    global _object_config_cache
    if _object_config_cache is None:
        _object_config_cache = json.loads(OBJECT_CONFIG_PATH.read_text(encoding="utf-8"))
    return _object_config_cache


def _kw_hit(text, kw):
    """Matches at the START OF A WORD, case-insensitive ('cite' matches 'cited', 'citation')."""
    return bool(re.search(r"(?<!\w)" + re.escape(kw.lower()), (text or "").lower()))


def _objects_prompt(unit_chunk):
    objs = _object_config()["objects"]
    defs = "\n".join(f"  {k} = {v['name']}: {v['desc']}" for k, v in objs.items())
    listing = "\n".join(f"[{u['n']}] {u['text']}" for u in unit_chunk)
    return f"""Bạn phân loại ĐỐI TƯỢNG của từng đơn vị văn bản trong một tài liệu rubric / quy định chấm bài. Mỗi đơn
vị đã được đánh số [n]. Các loại:
{defs}

Trả CHÍNH XÁC một JSON array, MỖI đơn vị một phần tử {{"unit": <số n>, "object": "A"|"B"|"C"|"D"}}. KHÔNG giải thích.

Các đơn vị:
{listing}"""


def classify_unit_objects(units, use_cache=True, failures=None):
    """-> {n: {'object': 'A'|'B'|'C'|'D'|None, 'source': ...}} for EVERY unit. The LLM returning broken JSON / missing 1
    unit / returning an unknown type -> that unit is treated as 'A' (KEPT, not wrongly dropped), source 'mặc định'. 2C-4:
    an OLLAMA ERROR (connection, crash, timeout, empty reply) -> object None ("not processed"), recorded in `failures` --
    NOT defaulted to A."""
    out = {}
    for chunk in _unit_chunks(units):
        try:
            items = ol.extract_json(ol.call(_objects_prompt(chunk), use_cache=use_cache))
        except ol.OllamaUnavailable as e:
            _failure(failures, "phân loại đối tượng", [u["n"] for u in chunk], e)
            for u in chunk:
                out[u["n"]] = {"object": None, "source": f"LLM/Ollama lỗi: {str(e)[:120]}"}
            continue
        except ValueError:
            items = []
        got = {}
        for it in items if isinstance(items, list) else []:
            try:
                n = int(it.get("unit"))
            except (TypeError, ValueError, AttributeError):
                continue
            if it.get("object") in _object_config()["objects"]:
                got[n] = it["object"]
        for u in chunk:
            if u["n"] in got:
                out[u["n"]] = {"object": got[u["n"]], "source": "LLM"}
            else:
                out[u["n"]] = {"object": "A", "source": "mặc định (LLM không phân loại được đơn vị này)"}
    return out


def assignment_flags(criteria):
    """Attaches `assignment_flags` (a list of reasons) to criteria with a check suspected of SILENT MISASSIGNMENT:
      (a) the unit mentions NONE of the check's targets (function_object_keywords);
      (b) the same check is assigned to >= same_function_min_units units, of which fewer than half mention the check's target.
    Flagged criteria must NOT show 'đủ tham số — sẽ kiểm' (rubric_web._criterion_status) and are 'chưa chắc' (uncertain) in the
    one-step flow. Edits in place, returns `criteria`."""
    cfg = _object_config()
    kws = cfg["function_object_keywords"]
    by_fn = {}
    for c in criteria:
        if c.get("function"):
            by_fn.setdefault(c["function"], []).append(c)
    for fn, cs in by_fn.items():
        words = kws.get(fn, [])
        mention = [any(_kw_hit(c["quote"], w) for w in words) for c in cs]
        many = len(cs) >= cfg["same_function_min_units"] and sum(mention) * 2 < len(cs)
        for c, m in zip(cs, mention):
            flags = []
            if not m:
                flags.append(f"đơn vị không nhắc đối tượng của phép kiểm {fn} ({', '.join(words[:5])}…)")
            if many:
                flags.append(f"cùng phép kiểm {fn} gán cho {len(cs)} đơn vị, chỉ {sum(mention)} nhắc đối tượng của phép kiểm")
            c["assignment_flags"] = flags
    return criteria


def extract_criteria_v2(extracted, allowed_functions=None, pre_filter=True, use_cache=True, object_filter=True):
    """-> the same shape as extract_criteria() + each criterion also has 'unit_number'; adds 'filtered_out_units' (round
    "2A-2c", task 2: filtered-out units are NOT sent to the LLM — NOT lost, returned separately so the review screen shows
    them + they can be added back).
    Content questions are NOT extracted in v2 (content questions reuse v1's extract_criteria() unchanged, see
    _extract_content_questions()).

    `pre_filter=True` (default, round "2A-2c", task 2): FILTERS units before sending them to the LLM using normative/value
    language (checker/rubric_unit_filter.py) — reducing the number of units the reviewer has to read. `pre_filter=False`
    keeps the original v2 behavior (round "2A-2b") — sending ALL units, used to measure the "before" in the comparison table.

    Task 3a (a value inside a multi-clause sentence): when the deterministic rules can't extract enough parameters from 1
    unit, it RETRIES with the joined text of the NEIGHBORING units (`_context_window_text()`, CONTEXT_WINDOW=4) — handling
    a margin sentence split at ';'.
    Task 3c (LLM proposals when the deterministic rules still extract nothing): calls `_llm_propose_params()`, and the
    proposed values STILL go through `_verify_params()` (the checks aren't loosened); criteria with parameters from this
    branch are marked `params_llm_proposed=True` (shown as "giá trị do LLM đề xuất" on the review screen — see
    rubric_review.html)."""
    if not ol.is_server_reachable():
        n_units = len(rus.split_units(extracted))
        return {"criteria": [], "rejected_not_grounded": [], "rejected_bad_params": [], "content_questions": [],
                "ollama_available": False, "error": "Ollama không chạy/không tới được — không trích được tiêu chí.",
                "units": [], "filtered_out_units": [], "incomplete": True, "n_unprocessed_units": n_units,
                "llm_failures": [{"step": "kết nối Ollama", "units": list(range(1, n_units + 1)),
                                  "error": "Ollama không chạy/không tới được"}]}

    failures = []
    all_units = rus.split_units(extracted)
    by_n = rus.units_by_number(all_units)
    if pre_filter:
        from checker import rubric_unit_filter as ruf
        units, filtered_out_units = ruf.filter_units(all_units)
    else:
        units, filtered_out_units = all_units, []
    unit_objects = {}
    if object_filter:
        # 2C-3: CLASSIFIES THE TARGET before assigning checks -- only A (requirements for the submission) / B (grading
        # criteria) become criteria; C (grader instructions) / D (procedure, schedule, statistics) move to the filtered list (NOT lost)
        unit_objects = classify_unit_objects(units, use_cache=use_cache, failures=failures)
        objs = _object_config()["objects"]
        keep, moved = [], []
        for u in units:
            o = unit_objects[u["n"]]
            if o["object"] is None:
                continue   # LLM/Ollama error -> NOT PROCESSED (recorded in failures), no check assigned, not counted as filtered
            u = dict(u, object=o["object"], object_name=objs[o["object"]]["name"], object_source=o["source"])
            if objs[o["object"]]["criterion"]:
                keep.append(u)
            else:
                moved.append(dict(u, filter_reason=f"đối tượng: {objs[o['object']]['name']} (không phải tiêu chí)"))
        units, filtered_out_units = keep, filtered_out_units + moved
    unit_obj = {u["n"]: u for u in units}
    valid_functions = set(_load_param_specs().keys()) if allowed_functions is None else set(allowed_functions)
    criteria, rejected_not_grounded, rejected_bad_params = [], [], []
    seen_units = set()
    for chunk in _unit_chunks(units):
        try:
            raw = ol.call(_criteria_prompt_v2(chunk, allowed_functions), use_cache=use_cache)
            items = ol.extract_json(raw)
        except ol.OllamaUnavailable as e:
            _failure(failures, "gán phép kiểm", [u["n"] for u in chunk], e)   # 2C-4: not processed, NOT "0 criteria"
            continue
        except ValueError as e:
            rejected_not_grounded.append({"quote": None, "reason": f"LLM lỗi/không parse được JSON: {e}"})
            continue
        if not isinstance(items, list):
            continue
        for it in items:
            try:
                n = int(it.get("unit"))
            except (TypeError, ValueError):
                continue  # the LLM returned a non-numeric unit number -- skip, no guessing
            unit = by_n.get(n)
            if unit is None or n in seen_units:
                continue  # the unit number the LLM returned doesn't exist (or is a duplicate) -- NO guessing, skip (unlike a fabricated sentence:
                          # there's no "sentence" to fabricate, only a wrong number -- dropped silently, no need to record it as rejected)
            seen_units.add(n)
            quote, page = unit["text"], unit["page"]  # quote = the unit's OWN TEXT -- always "found" since it is itself
            fn = it.get("function")
            if fn == NO_CHECK:
                # 2C-4 task 1: the LLM itself says "no suitable check" -> not supported yet, with a description of what needs checking
                need = str(it.get("can_kiem") or "").strip()[:120] or None
                criteria.append({"quote": quote, "page": page, "function": None, "kind": "không kiểm được",
                                 "params": {}, "note": UNSUPPORTED_LABEL + (f" — cần kiểm: {need}" if need else ""),
                                 "unsupported_need": need or "không nêu", "unit_number": n,
                                 "object": unit_obj.get(n, {}).get("object")})
                continue
            if fn == "KHONG_RO" or fn not in valid_functions:
                criteria.append({"quote": quote, "page": page, "function": None, "kind": "không kiểm được",
                                 "params": {}, "note": f"{NOT_FOUND_LABEL}: {fn!r}", "unit_number": n,
                                 "object": unit_obj.get(n, {}).get("object")})
                continue
            det_params = rvr.extract_deterministic(fn, quote)
            specs = _load_param_specs().get(fn, {})
            missing_after_unit = [p for p in specs if p not in det_params]
            llm_proposed = False
            if missing_after_unit:
                # Task 3a: retry with the joined text of the NEIGHBORING units (handling a sentence split at ';')
                idx = all_units.index(unit)  # the position in the ORIGINAL LIST (including filtered units) to get the right neighbors
                ctx = _context_window_text(all_units, idx)
                det_params_ctx = rvr.extract_deterministic(fn, ctx)
                for p in missing_after_unit:
                    if p in det_params_ctx:
                        det_params[p] = det_params_ctx[p]
                missing_after_unit = [p for p in specs if p not in det_params]
            if missing_after_unit:
                # Task 3c: the deterministic rules (including neighboring units) still aren't enough -- ask the LLM to propose, STILL through _verify_params()
                idx = all_units.index(unit)
                ctx = _context_window_text(all_units, idx)
                llm_raw = _llm_propose_params(fn, ctx, missing_after_unit, use_cache=use_cache, failures=failures,
                                              unit_n=n)
                if llm_raw:
                    llm_clean, bad = _verify_params(fn, llm_raw, ctx)
                    for pname, reason, raw_pval in bad:
                        rejected_bad_params.append({"quote": quote, "function": fn, "param": pname, "reason": reason,
                                                    "raw_value": raw_pval})
                    if llm_clean:
                        det_params.update(llm_clean)
                        llm_proposed = True
            llm_params_raw = it.get("params") or {}
            # DETERMINISTIC parameters (from rubric_value_rules, including neighbors) take priority -- param_source = the text
            # ITSELF, so they ALWAYS pass the source check; LLM-proposed parameters (the Task 3c branch, or "llm_only" if the
            # main prompt is later extended to ask for "params" in the same call) STILL go through _verify_params() exactly as in v1.
            clean_params = {}
            for pname in specs:
                if pname in det_params:
                    clean_params[pname] = det_params[pname]
            llm_only = {k: v for k, v in llm_params_raw.items() if k not in clean_params}
            if llm_only:
                llm_clean, bad = _verify_params(fn, llm_only, quote)
                clean_params.update(llm_clean)
                for pname, reason, raw_pval in bad:
                    rejected_bad_params.append({"quote": quote, "function": fn, "param": pname, "reason": reason,
                                                "raw_value": raw_pval})
            criteria.append({"quote": quote, "page": page, "function": fn, "kind": "tất định", "params": clean_params,
                             "note": None, "unit_number": n, "params_llm_proposed": llm_proposed,
                             "object": unit_obj.get(n, {}).get("object")})

    if object_filter:
        # 2C-3: GRADING-CRITERION (B) units that the check-assignment step skipped (usually noun phrases, not a "formatting
        # requirement") ARE STILL criteria -- added as "không kiểm được" so they aren't silently lost
        for u in units:
            if u.get("object") == "B" and u["n"] not in seen_units:
                seen_units.add(u["n"])
                criteria.append({"quote": u["text"], "page": u["page"], "function": None, "kind": "không kiểm được",
                                 "params": {}, "note": "tiêu chí chấm (đối tượng B) — chưa có phép kiểm tương ứng",
                                 "unit_number": u["n"], "object": "B"})
        assignment_flags(criteria)      # 2C-7: only flags «chưa chắc» (uncertain), keeping the check (dropped the 2C-5 task 0b conversion rule)
        cq_text = " ".join(u["text"] for u in units)
        content_questions, cq_rejected = _extract_content_questions(extracted, source_text=cq_text, failures=failures)
    else:
        content_questions, cq_rejected = _extract_content_questions(extracted, failures=failures)
    rejected_not_grounded.extend(cq_rejected)

    return {"criteria": criteria, "rejected_not_grounded": rejected_not_grounded, "rejected_bad_params": rejected_bad_params,
            "content_questions": content_questions, "ollama_available": True, "units": units,
            "filtered_out_units": filtered_out_units, "unit_objects": {str(k): v for k, v in unit_objects.items()},
            "llm_failures": failures, "incomplete": bool(failures),
            "n_unprocessed_units": len({n for f in failures for n in f["units"]})}
