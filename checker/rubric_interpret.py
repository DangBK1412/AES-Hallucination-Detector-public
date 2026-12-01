# -*- coding: utf-8 -*-
"""
Phase 2C-1 — THE MACHINE INTERPRETS THE RUBRIC ITSELF (no mandatory review before running). Logic only, no Flask (web:
check_web.py; run: checker/one_step_check.py).

1 "INTERPRETATION" of 1 rubric file = a sheet choice + a list of rubric ROWS, each row:
  kind  ∈ {KIND_GROUP "kiểm theo nhóm QĐ 2020", KIND_CONTENT "nội dung", KIND_UNSUPPORTED "không kiểm được"}
  groups (group keys in eval/qd2020_groups.json) / reason (+ reason_detail) / questions (+ dropped_questions)
  decisions: {kind|groups|reason|questions: {"label": "chắc"|"chưa chắc", "source": ..., "note": ...}}
Labelling rule (task 2e): "chưa chắc" (uncertain) when a decision comes from the LLM (not from a rule), when the rule and
the LLM differ, or when the LLM answers outside the catalogue. A human decision (a reviewed version, or an edit on the
result page) is "chắc" (certain).

REMEMBERED by the rubric FILE hash (task 2f): each interpretation is saved as 1 NEW VERSION (no overwrite) in
feedback/rubric_interpretations/<hash>/vNNNN.json, logged append-only in feedback/rubric_interpretation_log.jsonl,
and ROUND-TRIP CHECKED (re-reading the file just written, comparing row by row, field by field) before being recorded.
If a version REVIEWED BY A HUMAN via /rubric exists for that exact file (saved, not flagged "không dùng để chạy"), that
version is used, converting each criterion's links into groups.
"""
import copy
import datetime
import glob
import hashlib
import json
import os
import re
import threading
import uuid
from pathlib import Path

from checker import rubric_assemble as ra
from checker import rubric_criterion_rewrite as rcr
from checker import rubric_review_log as rrl

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(__file__).resolve().parent / "qd2020_groups.json"
INTERP_DIR = ROOT / "feedback" / "rubric_interpretations"
INTERP_LOG = ROOT / "feedback" / "rubric_interpretation_log.jsonl"
UPLOADS_DIR = ROOT / "uploads"
QD2020_RUBRIC_PATH = Path(__file__).resolve().parent / "rubrics" / "qd2020_khoaluan.json"

KIND_GROUP = "kiểm theo nhóm QĐ 2020"
KIND_CONTENT = "nội dung"
KIND_UNSUPPORTED = "không kiểm được"
KINDS = (KIND_GROUP, KIND_CONTENT, KIND_UNSUPPORTED)
SURE, UNSURE = "chắc", "chưa chắc"
FORMAT_TABLE, FORMAT_FREE = "bảng", "văn bản tự do"
FREE_TEXT_LABEL = "rubric văn bản tự do — thử nghiệm, nên duyệt trước khi tin kết quả"


def rubric_format(interp):
    """'bảng' (table) | 'văn bản tự do' (free text) (2C-3 task 4). Interpretations saved before 2C-3 lack this field -> inferred from the file extension."""
    if interp.get("rubric_format"):
        return interp["rubric_format"]
    return FORMAT_TABLE if str(interp.get("file_name", "")).lower().endswith(".xlsx") else FORMAT_FREE
DEFAULT_STREAM = "khóa luận/đồ án tốt nghiệp (QĐ 2020)"
ROLE_RUBRIC, ROLE_GUIDANCE, ROLE_SKIP = "rubric chấm", "hướng dẫn/bối cảnh", "bỏ qua"
EDIT_OPS = ("kind", "groups", "reason", "drop_question", "search")
# An OUTPUT token limit for each LLM call in self-interpretation mode: on the first run on file 504091, 1 call generated
# > 2,500 tokens without stopping (an infinite loop, 3.5 tokens/second -> ~30 minutes/row). A valid answer (JSON: rewritten
# sentence, type, function/links, <= 5 questions, reason) is much shorter; truncated -> broken JSON -> an "LLM error" row -> "chưa chắc".
LLM_NUM_PREDICT = 800

_SAVE_LOCK = threading.Lock()


class RoundTripError(Exception):
    """The interpretation read back from the file does NOT match the in-memory version -- not recorded."""


class LLMIncomplete(Exception):
    """2C-4 task 2: an LLM/Ollama error (connection, process crash, timeout, empty reply) on >= 1 unit -- the interpretation
    is NOT finished, must NOT be saved, must NOT be treated as "no criteria". args[0] = {'steps': [...], 'n_unprocessed', 'n_total'}."""


# ---------------------------------------------------------------- group config ----------------------------------------
_config_cache = None


def load_config():
    """-> {'groups': [...], 'group_names': {key: name}, 'id_to_group': {id: key}, 'rules': [(regex, keyword, groups)],
    'sheet_roles': {...}, 'excluded_prefixes': [...]}"""
    global _config_cache
    if _config_cache is None:
        d = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        id_to_group = {}
        for g in d["groups"]:
            for i in g["ids"]:
                if i in id_to_group:
                    raise ValueError(f"cấu hình nhóm: id {i} thuộc 2 nhóm ({id_to_group[i]}, {g['key']})")
                id_to_group[i] = g["key"]
        keys = [g["key"] for g in d["groups"]]
        rules = []
        for r in d["keyword_rules"]:
            for gk in r["groups"]:
                if gk not in keys:
                    raise ValueError(f"cấu hình nhóm: quy tắc trỏ tới nhóm không có: {gk}")
            for kw in r["keywords"]:
                rules.append((re.compile(r"(?<!\w)" + re.escape(kw.lower()) + r"(?!\w)"), kw, list(r["groups"])))
        _config_cache = {"groups": d["groups"], "group_keys": keys, "group_names": {g["key"]: g["name"] for g in d["groups"]},
                         "group_ids": {g["key"]: list(g["ids"]) for g in d["groups"]}, "id_to_group": id_to_group,
                         "rules": rules, "sheet_roles": d["sheet_roles"], "excluded_prefixes": d["excluded_prefixes"]}
    return _config_cache


def _order_groups(keys):
    order = load_config()["group_keys"]
    return [k for k in order if k in set(keys)]


def groups_for_ids(ids):
    m = load_config()["id_to_group"]
    return _order_groups({m[i] for i in ids if i in m})


def function_groups(function_name):
    """The group of 1 QĐ 2020 check = the group of the clauses that function emits (checker/rubric_assemble.py)."""
    ids = [i for i, _sub in ra._function_to_ids().get(function_name, [])]
    return groups_for_ids(ids)


def rule_groups(text):
    """The DETERMINISTIC rule: keywords (whole words, case-insensitive) in the verbatim text -> (group, matched keyword)."""
    t = re.sub(r"\s+", " ", (text or "").lower())
    groups, kws = set(), []
    for rx, kw, gs in load_config()["rules"]:
        if rx.search(t):
            groups.update(gs)
            kws.append(kw)
    return _order_groups(groups), kws


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()[:16]


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- 2a: choosing the rubric part ----------------------------
def select_parts(path):
    """-> [{'sheet', 'role', 'reason'}]. xlsx: a sheet with a criterion × level table structure (>= 2 criteria, measured by
    checker/rubric_table_parse.py) or a name containing a rubric keyword -> grading rubric; an outline sheet (name/content) ->
    instructions; the rest skipped. docx/PDF: take everything."""
    ext = os.path.splitext(str(path))[1].lower()
    if ext != ".xlsx":
        return [{"sheet": None, "role": ROLE_RUBRIC, "reason": f"{ext[1:].upper()}: lấy toàn bộ tài liệu làm rubric"}]
    import openpyxl
    from checker import rubric_table_parse as rtp
    cfg = load_config()["sheet_roles"]
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    names = list(wb.sheetnames)
    texts = {}
    for name in names:
        vals = []
        for row in wb[name].iter_rows(min_row=1, max_row=40):
            vals += [str(c.value) for c in row if c.value is not None and str(c.value).strip()]
        texts[name] = " ".join(vals).lower()
    wb.close()
    out = []
    for name in names:
        lname = name.lower()
        n_table = len(rtp.parse_xlsx_rubric_any(path, name))
        name_kw = next((k for k in cfg["rubric_name_keywords"] if k in lname), None)
        g_name = next((k for k in cfg["guidance_name_keywords"] if k in lname), None)
        g_text = next((k for k in cfg["guidance_content_keywords"] if k in texts[name]), None)
        if n_table >= 2:
            out.append({"sheet": name, "role": ROLE_RUBRIC, "reason": f"có cấu trúc bảng tiêu chí × mức ({n_table} tiêu chí)"})
        elif name_kw:
            out.append({"sheet": name, "role": ROLE_RUBRIC, "reason": f"tên sheet chứa {name_kw!r}"})
        elif g_name or g_text:
            why = f"tên sheet chứa {g_name!r}" if g_name else f"nội dung có {g_text!r}"
            out.append({"sheet": name, "role": ROLE_GUIDANCE, "reason": f"giống đề cương ({why}), không có bảng tiêu chí × mức"})
        else:
            out.append({"sheet": name, "role": ROLE_SKIP, "reason": "không có bảng tiêu chí × mức, không giống đề cương"})
    return out


# ---------------------------------------------------------------- 2b-2e: machine self-interpretation ---------------------------------
def _drop_quality_questions(questions):
    kept, dropped = [], []
    for q in questions or []:
        m = rcr.QUALITY_LANGUAGE_RE.search(q)
        if m:
            dropped.append({"text": q, "marker": m.group(0), "by": "máy (dấu hiệu đánh giá chất lượng)"})
        else:
            kept.append(q)
    return kept, dropped


def _llm_view(e):
    """-> (the LLM's kind | None if the LLM didn't answer, the LLM's groups, trace)."""
    qd_links = [lc.get("id") for lc in (e.get("linked_criteria") or []) if lc.get("rubric_hash") == rcr.QD2020_HASH]
    trace = {"classification": e.get("classification"), "function": e.get("function"), "linked_ids": qd_links,
             "reason": e.get("reason"), "error": e.get("llm_error"), "out_of_catalog": bool(e.get("out_of_catalog"))}
    cls = e.get("classification")
    if cls is None:
        return None, [], trace
    if cls == "tat_dinh":
        groups = _order_groups(set(function_groups(e["function"]) if e.get("function") else []) | set(groups_for_ids(qd_links)))
        if groups:
            return KIND_GROUP, groups, trace
        trace["out_of_catalog"] = True   # deterministic, but the function/link belongs to no QĐ 2020 group
        return KIND_UNSUPPORTED, [], trace
    if cls == "noi_dung":
        return KIND_CONTENT, [], trace
    return KIND_UNSUPPORTED, [], trace


def _finish_row(row):
    row["unsure"] = any(d["label"] == UNSURE for d in row["decisions"].values())
    return row


def _with_search(row):
    """The search spec (2C-2) is generated AT THE SAME TIME as the question, 1 search spec per question (content_evidence.make_search_spec)."""
    from checker import content_evidence as ce
    row["question_search"] = [ce.make_search_spec(q) for q in row.get("questions") or []]
    return row


def _label(signals):
    return UNSURE if signals else SURE


def _same_llm(v1, v2):
    """Do the 2 calls give the SAME verdict? (type, groups, reason, questions -- the rewritten sentence isn't compared)."""
    return (v1["kind"], v1["groups"], v1["reason"], v1["questions"]) == (v2["kind"], v2["groups"], v2["reason"], v2["questions"])


def row_from_llm(source, quote, e, row_id=None, e2=None):
    """1 rubric row + the 2A-3 LLM result (rcr.rewrite_and_classify; `e2` = an independent SECOND CALL, None if absent)
    -> an interpretation row. The "chưa chắc" label (2C-2) ONLY when there's a SPECIFIC SIGNAL, stated in the decision note:
      - "LLM lỗi/bị cắt"            : no answer / broken JSON (usually from hitting the token limit);
      - "ngoài danh mục"            : the LLM returned a type/function/link/reason outside the catalogue;
      - "quy tắc và LLM bất đồng"   : a rule-decided row where the LLM (call 1 or 2) gave a different type/group set;
      - "2 lần gọi khác nhau"       : an LLM-sourced decision where the second call gave a different verdict.
    An LLM-sourced decision with NO signal is "chắc" (unlike 2C-1: previously every LLM decision was "chưa chắc")."""
    rg, kws = rule_groups(quote)
    llm_kind, llm_groups, trace = _llm_view(e)
    v1 = {"kind": llm_kind, "groups": llm_groups, "reason": e.get("reason") if llm_kind == KIND_UNSUPPORTED else None,
          "questions": list(e.get("questions") or []) if llm_kind == KIND_CONTENT else []}
    v2 = None
    if e2 is not None:
        k2, g2, t2 = _llm_view(e2)
        v2 = {"kind": k2, "groups": g2, "reason": e2.get("reason") if k2 == KIND_UNSUPPORTED else None,
              "questions": list(e2.get("questions") or []) if k2 == KIND_CONTENT else []}
        trace["second_call"] = {"kind": k2, "groups": g2, "reason": v2["reason"], "n_questions": len(v2["questions"]),
                                "error": t2["error"], "out_of_catalog": t2["out_of_catalog"]}
    ooc = trace["out_of_catalog"] or bool(v2 is not None and trace["second_call"]["out_of_catalog"])
    err = llm_kind is None or bool(trace["error"] and "JSON" in str(trace["error"])) or \
        bool(v2 is not None and (v2["kind"] is None or "JSON" in str(trace["second_call"]["error"] or "")))
    repeat_diff = v2 is not None and v2["kind"] is not None and llm_kind is not None and not _same_llm(v1, v2)
    llm_desc = (f"LLM: {llm_kind or 'không trả lời'}" + (f" {llm_groups}" if llm_groups else "")
                + (f"; lần 2: {v2['kind']} {v2['groups'] or ''}" if v2 is not None else "; không có lần gọi thứ hai")
                + (f"; lỗi: {trace['error']}" if trace["error"] else ""))
    sig_common = (["LLM lỗi/bị cắt"] if err else []) + (["ngoài danh mục"] if ooc else []) + \
        (["phép kiểm nghi gán sai: " + "; ".join(e["assignment_flags"])] if e.get("assignment_flags") else [])
    row = {"row_id": row_id or ("SRC-" + str(source).replace("|", "/")), "source": source, "quote": quote,
           "short_sentence": e.get("short_sentence"), "kind": None, "groups": [], "reason": None, "reason_detail": None,
           "questions": [], "dropped_questions": [], "question_search": [], "decisions": {}, "rule_keywords": kws,
           "llm": trace}
    if rg:
        row["kind"], row["groups"] = KIND_GROUP, rg
        views = [v for v in (v1, v2) if v is not None and v["kind"] is not None]
        kind_dis = any(v["kind"] != KIND_GROUP for v in views)
        grp_dis = any(set(v["groups"]) != set(rg) for v in views)
        sk = sig_common + (["quy tắc và LLM bất đồng (loại)"] if kind_dis else [])
        sg = sig_common + (["quy tắc và LLM bất đồng (nhóm)"] if grp_dis else [])
        row["decisions"]["kind"] = {"label": _label(sk), "source": "quy tắc", "signals": sk,
                                    "note": f"từ khóa {kws}; {llm_desc}"}
        row["decisions"]["groups"] = {"label": _label(sg), "source": "quy tắc", "signals": sg,
                                      "note": f"từ khóa {kws}; {llm_desc}"}
        return _finish_row(row)
    if llm_kind is None:
        row["kind"], row["reason"] = KIND_UNSUPPORTED, "khác"
        row["reason_detail"] = f"LLM không trả lời được: {trace['error']}"
        sig = ["LLM lỗi/bị cắt"] + (["ngoài danh mục"] if ooc else [])
        row["decisions"]["kind"] = {"label": UNSURE, "source": "mặc định khi LLM lỗi", "signals": sig, "note": llm_desc}
        row["decisions"]["reason"] = {"label": UNSURE, "source": "mặc định khi LLM lỗi", "signals": sig, "note": llm_desc}
        return _finish_row(row)
    sig = sig_common + (["2 lần gọi khác nhau"] if repeat_diff else [])
    row["kind"] = llm_kind
    row["decisions"]["kind"] = {"label": _label(sig), "source": "LLM", "signals": sig,
                                "note": f"không quy tắc nào khớp; {llm_desc}"}
    if llm_kind == KIND_GROUP:
        row["groups"] = llm_groups
        row["decisions"]["groups"] = {"label": _label(sig), "source": "LLM", "signals": sig, "note": llm_desc}
    elif llm_kind == KIND_UNSUPPORTED:
        row["reason"] = e.get("reason") or "khác"
        if e.get("unsupported_need"):   # 2C-4: the LLM chose "no suitable check"
            row["reason_detail"] = f"chưa có phép kiểm phù hợp — cần kiểm: {e['unsupported_need']}"
        row["decisions"]["reason"] = {"label": _label(sig), "source": "LLM", "signals": sig, "note": llm_desc}
    else:
        kept, dropped = _drop_quality_questions(e.get("questions"))
        row["questions"], row["dropped_questions"] = kept, dropped
        row["decisions"]["questions"] = {"label": _label(sig), "source": "LLM", "signals": sig,
                                         "note": f"{len(kept)} câu giữ, {len(dropped)} câu bỏ vì dấu hiệu đánh giá chất lượng"}
        _with_search(row)
    return _finish_row(row)


SECOND_CALL_SALT = "lan-goi-thu-2"


def machine_interpretation(path, file_hash=None, stream=DEFAULT_STREAM, use_cache=True, second_call=True):
    """SELF-INTERPRETATION mode: choose the sheet -> split the criteria (2A-3: xlsx table / the old pipeline for docx-pdf) ->
    the 2A-3 LLM (fixed seed, cached) -> the group rules -> certain/uncertain labels. The link catalogue for the LLM ONLY
    includes QĐ 2020 (user rubrics/saved test rubrics aren't put in the prompt). `second_call` (2C-2): calls the LLM A
    SECOND TIME for each row (a separate cache slot via cache_salt, the same model parameters) -- 2 calls with different
    verdicts are an "uncertain" signal."""
    from checker import stream_profile_loader as spl
    parts = select_parts(path)
    allowed = spl.allowed_functions_for_stream(stream)
    linkable = [it for it in rcr.list_linkable_criteria() if it["rubric_hash"] == rcr.QD2020_HASH]
    rows, failed = [], []
    if str(path).lower().endswith(".xlsx"):
        from checker import rubric_table_parse as rtp
        for p in parts:
            if p["role"] != ROLE_RUBRIC:
                continue
            for c in rtp.parse_xlsx_rubric_any(path, p["sheet"]):
                e = rcr.rewrite_and_classify(c, allowed, linkable, use_cache=use_cache, num_predict=LLM_NUM_PREDICT)
                e2 = rcr.rewrite_and_classify(c, allowed, linkable, use_cache=use_cache, num_predict=LLM_NUM_PREDICT,
                                              cache_salt=SECOND_CALL_SALT) if second_call else None
                for k, ee in (("lần gọi 1", e), ("lần gọi 2", e2)):
                    if ee is not None and ee.get("llm_failed"):
                        failed.append({"source": c["source"], "call": k, "error": ee.get("llm_error")})
                rows.append(row_from_llm(c["source"], c["quote"], e, e2=e2))
        if failed:
            raise LLMIncomplete({"steps": [{"step": "viết gọn + phân loại tiêu chí (LLM)",
                                            "n_units": len({f["source"] for f in failed}), "error": failed[0]["error"]}],
                                 "n_unprocessed": len({f["source"] for f in failed}), "n_total": len(rows)})
    else:
        rows = _legacy_rows(path, allowed, use_cache)
    is_table = str(path).lower().endswith(".xlsx") and bool(rows)
    return {"rubric_file_hash": file_hash or file_sha256(path), "file_name": os.path.basename(str(path)),
            "origin": "máy tự hiểu", "based_on_review": None, "derived_from_version": None, "stream": stream,
            "sheet_selection": parts, "rows": rows, "edits": [],
            "rubric_format": FORMAT_TABLE if is_table else FORMAT_FREE}


def _legacy_rows(path, allowed, use_cache):
    """docx/PDF: the old 2A-3 pipeline (checker/rubric_llm_extract.extract_criteria_v2) on the WHOLE document."""
    from checker import rubric_llm_extract as rle
    from checker import rubric_office_reader as ror
    from pymupdf_lock import PYMUPDF_LOCK
    with PYMUPDF_LOCK:
        _classify, extracted = ror.classify_and_extract(str(path))
        if extracted.get("error"):
            raise ValueError(f"không đọc được rubric: {extracted['error']}")
        result = rle.extract_criteria_v2(extracted, allowed_functions=allowed, use_cache=use_cache)
    if result.get("llm_failures"):
        fails = result["llm_failures"]
        raise LLMIncomplete({"steps": [{"step": f["step"], "n_units": len(f["units"]), "error": f["error"]} for f in fails],
                             "n_unprocessed": result.get("n_unprocessed_units"),
                             "n_total": len(result.get("units", [])) + len(result.get("filtered_out_units", []))})
    rows, seen = [], set()
    for c in result.get("criteria", []):
        if c.get("kind") == "tất định" and c.get("function"):
            e = {"classification": "tat_dinh", "function": c["function"], "short_sentence": None,
                 "assignment_flags": c.get("assignment_flags") or []}
        else:
            e = {"classification": "khong_kiem_duoc", "reason": "khác", "short_sentence": None,
                 "llm_error": c.get("note")}
            if c.get("unsupported_need"):
                e["unsupported_need"] = c["unsupported_need"]
        key = "KEY-" + hashlib.sha256(c["quote"].encode("utf-8")).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        rows.append(row_from_llm(f"trang {c.get('page')}", c["quote"], e, row_id=key))
    by_quote = {}
    for q in result.get("content_questions", []):
        by_quote.setdefault((q.get("quote"), q.get("page")), []).append(q.get("question", ""))
    for (quote, page), qs in by_quote.items():
        key = "KEY-" + hashlib.sha256(quote.encode("utf-8")).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        rows.append(row_from_llm(f"trang {page}", quote, {"classification": "noi_dung", "questions": qs,
                                                          "short_sentence": None}, row_id=key))
    return rows


# ---------------------------------------------------------------- 2f: the human-reviewed version -------------------------------
def _version_number(state, states_by_job, depth=0):
    parent = state.get("reopened_from_job_id")
    if not parent or parent not in states_by_job or depth > 50:
        return 1
    return 1 + _version_number(states_by_job[parent], states_by_job, depth + 1)


def find_reviewed_for_file(file_hash):
    """-> {'job_id','rubric_hash','rubric_path','version','state'} of the latest HUMAN-REVIEWED version for the exact rubric file
    (comparing the hash of the original file the user uploaded to /rubric) -- saved, NOT flagged "không dùng để chạy"; None if none."""
    flags = rrl.flagged_rubrics()
    states, file_hash_cache = {}, {}
    for p in glob.glob(str(UPLOADS_DIR / "*_rubric.json")):
        try:
            s = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        states[os.path.basename(p)[:-len("_rubric.json")]] = s
    cands = []
    for job_id, s in states.items():
        if s.get("status") != "saved" or not s.get("rubric_path") or not s.get("pdf_path"):
            continue
        src = s["pdf_path"]
        if not os.path.isfile(src) or not os.path.isfile(s["rubric_path"]):
            continue
        if src not in file_hash_cache:
            file_hash_cache[src] = file_sha256(src)
        if file_hash_cache[src] != file_hash:
            continue
        if (flags.get(s.get("rubric_hash")) or {}).get("do_not_run"):
            continue
        cands.append((s.get("finished") or "", job_id, s))
    if not cands:
        return None
    _fin, job_id, s = max(cands)
    return {"job_id": job_id, "rubric_hash": s["rubric_hash"], "rubric_path": s["rubric_path"],
            "version": _version_number(s, states), "state": s}


def interpretation_from_reviewed(rev, file_hash, file_name):
    """The human-reviewed version (/rubric) -> an interpretation: each criterion's QĐ 2020 links -> GROUPS; links to other
    rubrics (not QĐ 2020) are dropped and recorded; deterministic checks -> the function's group. Questions are kept as the reviewer left them."""
    raw = json.loads(Path(rev["rubric_path"]).read_text(encoding="utf-8"))
    state = rev["state"]
    shorts = {c.get("source"): c.get("short_sentence") for c in state.get("extract_result", {}).get("criteria", [])}
    by_cid, order = {}, []
    for e in raw.get("criteria", []):
        cid = e.get("criterion_id")
        if not cid:
            raise ValueError("bản người duyệt thiếu criterion_id (định dạng trước 2026-10-09h) -- không chuyển được")
        if cid not in by_cid:
            order.append(cid)
        by_cid.setdefault(cid, []).append(e)
    label = f"người duyệt (phiên bản {rev['version']}, phiên {rev['job_id'][:8]}, mã băm {rev['rubric_hash']})"
    rows = []
    for cid in order:
        entries = by_cid[cid]
        e0 = entries[0]
        links = e0.get("linked_criteria") or []
        qd_ids = [lc["id"] for lc in links if lc.get("rubric_hash") == rcr.QD2020_HASH]
        other = [f"{lc.get('rubric_name') or lc.get('rubric_hash')}: {lc.get('id')}" for lc in links
                 if lc.get("rubric_hash") != rcr.QD2020_HASH]
        fn_groups = set()
        for e in entries:
            if e.get("kind") == "tất định" and (e.get("check") or {}).get("function"):
                fn_groups.update(function_groups(e["check"]["function"]))
        groups = _order_groups(set(groups_for_ids(qd_ids)) | fn_groups)
        source = cid[4:] if cid.startswith("SRC-") else (e0.get("location") or cid)
        row = {"row_id": cid, "source": source, "quote": e0.get("quote"), "short_sentence": shorts.get(source),
               "kind": None, "groups": [], "reason": None, "reason_detail": None, "questions": [],
               "dropped_questions": [], "question_search": [], "decisions": {}, "rule_keywords": [], "llm": None,
               "review_trace": {"kind": e0.get("kind"), "n_links": len(links), "qd2020_link_ids": qd_ids,
                                "ignored_links": other}}
        if groups:
            row["kind"], row["groups"] = KIND_GROUP, groups
            note = f"chuyển {len(qd_ids)} liên kết từng tiêu chí QĐ 2020 thành nhóm"
            if fn_groups:
                note += f"; phép kiểm tất định -> nhóm {sorted(fn_groups)}"
            if other:
                note += f"; BỎ QUA {len(other)} liên kết không phải QĐ 2020: {other}"
            row["decisions"]["kind"] = {"label": SURE, "source": label, "note": note}
            row["decisions"]["groups"] = {"label": SURE, "source": label, "note": note}
        elif e0.get("kind") == "nội dung":
            row["kind"], row["questions"] = KIND_CONTENT, list(e0.get("questions") or [])
            row["decisions"]["kind"] = {"label": SURE, "source": label, "note": ""}
            row["decisions"]["questions"] = {"label": SURE, "source": label, "note": "giữ nguyên câu hỏi người duyệt để lại"}
            _with_search(row)
        else:
            row["kind"] = KIND_UNSUPPORTED
            row["reason"] = e0.get("unsupported_reason") or "khác"
            row["reason_detail"] = e0.get("unsupported_reason_detail") or None
            note = "" if not other else f"BỎ QUA {len(other)} liên kết không phải QĐ 2020: {other}"
            row["decisions"]["kind"] = {"label": SURE, "source": label, "note": note}
            row["decisions"]["reason"] = {"label": SURE, "source": label, "note": note}
        rows.append(_finish_row(row))
    roles = state.get("role_detail") or {}
    parts = [{"sheet": k, "role": v, "reason": "người duyệt gán vai trò ở /rubric"} for k, v in roles.items()]
    return {"rubric_file_hash": file_hash, "file_name": file_name,
            "rubric_format": FORMAT_TABLE if str(file_name).lower().endswith(".xlsx") else FORMAT_FREE,
            "origin": f"bản người duyệt — phiên bản {rev['version']}",
            "based_on_review": {"job_id": rev["job_id"], "rubric_hash": rev["rubric_hash"], "version": rev["version"]},
            "derived_from_version": None, "stream": state.get("confirmed_stream"), "sheet_selection": parts,
            "rows": rows, "edits": []}


# ---------------------------------------------------------------- saving versions + round-trip check -----------------------
def _dir(file_hash):
    return INTERP_DIR / file_hash.split(":")[-1]


def list_versions(file_hash):
    d = _dir(file_hash)
    if not d.is_dir():
        return []
    return sorted(int(m.group(1)) for m in (re.match(r"^v(\d{4})\.json$", n) for n in os.listdir(d)) if m)


def load_version(file_hash, version):
    return json.loads((_dir(file_hash) / f"v{version:04d}.json").read_text(encoding="utf-8"))


def latest(file_hash):
    vs = list_versions(file_hash)
    return load_version(file_hash, vs[-1]) if vs else None


ROW_FIELDS = ("row_id", "source", "quote", "short_sentence", "kind", "groups", "reason", "reason_detail", "questions",
              "dropped_questions", "question_search", "decisions", "unsure")


def roundtrip_diffs(expected, actual):
    """Compares the interpretation read back from the file with the in-memory version: row by row, field by field in ROW_FIELDS + the header fields."""
    exp = json.loads(json.dumps(expected, ensure_ascii=False))
    diffs = []
    for k in ("rubric_file_hash", "version", "origin", "based_on_review", "derived_from_version", "sheet_selection"):
        if exp.get(k) != actual.get(k):
            diffs.append(f"{k}: bộ nhớ = {exp.get(k)!r}; file = {actual.get(k)!r}")
    er = {r["row_id"]: r for r in exp.get("rows", [])}
    ar = {r.get("row_id"): r for r in actual.get("rows", [])}
    for rid in er.keys() - ar.keys():
        diffs.append(f"{rid}: có trong bộ nhớ, KHÔNG có trong file")
    for rid in ar.keys() - er.keys():
        diffs.append(f"{rid}: có trong file, KHÔNG có trong bộ nhớ")
    for rid in [r["row_id"] for r in exp.get("rows", []) if r["row_id"] in ar]:
        for f in ROW_FIELDS:
            if er[rid].get(f) != ar[rid].get(f, "<thiếu trường>"):
                diffs.append(f"{rid} — {f}: bộ nhớ = {er[rid].get(f)!r}; file = {ar[rid].get(f, '<thiếu trường>')!r}")
    if [r["row_id"] for r in exp.get("rows", [])] != [r.get("row_id") for r in actual.get("rows", [])] and not diffs:
        diffs.append("thứ tự dòng khác nhau")
    return diffs


def save_new_version(interp, job_id, reviewer, action="interp_save", detail=None, _corrupt=None):
    """Writes 1 NEW VERSION (no overwrite): temp file -> read back + round-trip check -> log -> atomic rename.
    A mismatch -> RoundTripError, not recorded. `_corrupt`: ONLY used in tests (a function editing the dict before it's written to disk)."""
    fh = interp["rubric_file_hash"]
    with _SAVE_LOCK:
        d = _dir(fh)
        d.mkdir(parents=True, exist_ok=True)
        version = (list_versions(fh) or [0])[-1] + 1
        interp = dict(copy.deepcopy(interp), version=version, created_at=_now())
        path = d / f"v{version:04d}.json"
        if path.exists():
            raise RuntimeError(f"phiên bản {path} đã tồn tại -- không ghi đè")
        tmp = Path(f"{path}.tmp-{uuid.uuid4().hex[:8]}")
        try:
            on_disk = copy.deepcopy(interp)
            if _corrupt:
                _corrupt(on_disk)
            tmp.write_text(json.dumps(on_disk, ensure_ascii=False, indent=1), encoding="utf-8")
            back = json.loads(tmp.read_text(encoding="utf-8"))
            diffs = roundtrip_diffs(interp, back)
            if diffs:
                raise RoundTripError(diffs)
            rrl.append(action, job_id, reviewer, path=INTERP_LOG,
                       detail=dict(detail or {}, rubric_file_hash=fh, version=version, origin=interp["origin"],
                                   derived_from_version=interp.get("derived_from_version")))
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()
    return interp


def ensure_search_specs(interp):
    """Interpretations saved BEFORE 2C-2 have no search spec -> added for content rows that lack one. 2C-5: an old-style search
    spec (no 'concepts') -> upgraded via the concept dictionary (a human-edited search spec keeps the human's keywords). -> (interpretation, changed?)"""
    from checker import content_evidence as ce
    new = copy.deepcopy(interp)
    changed = upgraded = False
    for row in new["rows"]:
        qs = row.get("questions") or []
        if row.get("kind") == KIND_CONTENT and len(row.get("question_search") or []) != len(qs):
            _with_search(row)
            changed = True
        elif row.get("kind") == KIND_CONTENT and any("concepts" not in (sp or {}) for sp in row.get("question_search") or []):
            row["question_search"] = [ce.upgrade_spec(q, sp) for q, sp in zip(qs, row["question_search"])]
            changed = upgraded = True
        row.setdefault("question_search", [])
    if changed:
        new["derived_from_version"] = interp.get("version")
        new["origin"] = interp["origin"] + (" + cách tìm theo khái niệm (2C-5)" if upgraded else " + thêm cách tìm (2C-2)")
    return (new if changed else interp), changed


def get_or_build(path, job_id="", reviewer="", ignore_reviewed=False, persist=True, use_cache=True):
    """-> (interpretation, source explanation). Order: (1) a HUMAN-REVIEWED version exists for the exact file -> use it (a saved
    interpretation based on exactly that version is reused, including later edits); (2) a saved interpretation exists for the
    file -> reuse the latest; (3) the machine interprets it itself, then saves. `ignore_reviewed=True` (ONLY for MEASURING,
    task 5): ignores both the reviewed version and saved interpretations, the machine re-interprets from scratch, NOT saved."""
    fh = file_sha256(path)
    name = os.path.basename(str(path))
    if ignore_reviewed:
        interp = machine_interpretation(path, fh, use_cache=use_cache)
        interp["origin"] = "máy tự hiểu (bỏ qua bản người duyệt — chỉ dùng để đo)"
        return interp, "đo: bỏ qua bản người duyệt và cách hiểu đã lưu, KHÔNG lưu"
    rev = find_reviewed_for_file(fh)
    cur = latest(fh)
    if rev:
        if cur and (cur.get("based_on_review") or {}).get("rubric_hash") == rev["rubric_hash"]:
            cur, changed = ensure_search_specs(cur)
            if changed and persist:
                cur = save_new_version(cur, job_id, reviewer, detail={"add_search_specs": True})
            return cur, f"dùng lại cách hiểu đã lưu (phiên bản cách hiểu {cur['version']}, dựa trên bản người duyệt {rev['rubric_hash']})"
        interp = interpretation_from_reviewed(rev, fh, name)
        if persist:
            interp = save_new_version(interp, job_id, reviewer, detail={"from_review": interp["based_on_review"]})
        return interp, f"dùng bản người duyệt phiên bản {rev['version']} (phiên {rev['job_id']}, mã băm {rev['rubric_hash']})"
    if cur:
        cur, changed = ensure_search_specs(cur)
        if changed and persist:
            cur = save_new_version(cur, job_id, reviewer, detail={"add_search_specs": True})
        return cur, f"dùng lại cách hiểu đã lưu cho file này (phiên bản cách hiểu {cur['version']})"
    interp = machine_interpretation(path, fh, use_cache=use_cache)
    if persist:
        interp = save_new_version(interp, job_id, reviewer)
    return interp, "máy tự hiểu (chưa có cách hiểu nào cho file này)"


# ---------------------------------------------------------------- task 4: editing an interpretation ------------------------------
def apply_edit(interp, row_id, op, value=None, detail=None, index=None):
    """-> a NEW interpretation (a copy) after 1 edit on the result page. op: 'kind' (value ∈ KINDS) | 'groups' (value = a list
    of group keys) | 'reason' (value ∈ rcr.REASONS, detail = document name/note) | 'drop_question' (index) | 'search'
    (index, value = a search spec {heading_keywords, body_keywords, require}, 2C-2). The decision just edited is labelled
    "chắc", source "người sửa trên trang kết quả"."""
    if op not in EDIT_OPS:
        raise ValueError(f"thao tác sửa không hợp lệ: {op!r}")
    new = copy.deepcopy(interp)
    row = next((r for r in new["rows"] if r["row_id"] == row_id), None)
    if row is None:
        raise ValueError(f"không có dòng {row_id!r}")
    who = {"label": SURE, "source": "người sửa trên trang kết quả"}
    if op == "kind":
        if value not in KINDS:
            raise ValueError(f"loại không hợp lệ: {value!r}")
        row["kind"] = value
        row["decisions"]["kind"] = dict(who, note=f"đổi loại thành {value}")
        if value == KIND_UNSUPPORTED and not row.get("reason"):
            row["reason"] = "khác"
            row["decisions"]["reason"] = dict(who, note="đổi loại -> lý do mặc định 'khác'")
        if value == KIND_CONTENT and len(row.get("question_search") or []) != len(row.get("questions") or []):
            _with_search(row)
    elif op == "groups":
        keys = load_config()["group_keys"]
        bad = [g for g in (value or []) if g not in keys]
        if bad or not value:
            raise ValueError(f"nhóm không hợp lệ/rỗng: {bad or value!r}")
        row["kind"], row["groups"] = KIND_GROUP, _order_groups(value)
        row["decisions"]["kind"] = dict(who, note="đổi nhóm -> loại 'kiểm theo nhóm QĐ 2020'")
        row["decisions"]["groups"] = dict(who, note=f"đổi nhóm thành {row['groups']}")
    elif op == "reason":
        if value not in rcr.REASONS:
            raise ValueError(f"lý do không hợp lệ: {value!r}")
        row["kind"], row["reason"] = KIND_UNSUPPORTED, value
        row["reason_detail"] = (detail or "").strip() or None
        row["decisions"]["kind"] = dict(who, note="đổi lý do -> loại 'không kiểm được'")
        row["decisions"]["reason"] = dict(who, note=f"đổi lý do thành {value}")
    else:   # drop_question | search
        qs = row.get("questions") or []
        if index is None or not (0 <= index < len(qs)):
            raise ValueError(f"không có câu hỏi số {index}")
        if op == "search":
            from checker import content_evidence as ce
            spec = ce.normalize_spec(dict(value or {}, source="người sửa trên trang kết quả"), qs[index])
            searches = row.setdefault("question_search", [])
            while len(searches) < len(qs):
                searches.append(ce.make_search_spec(qs[len(searches)]))
            searches[index] = spec
            row["decisions"]["search"] = dict(who, note=f"sửa cách tìm câu {index + 1}: {spec}")
        else:
            removed = qs.pop(index)
            if index < len(row.get("question_search") or []):
                row["question_search"].pop(index)
            row["dropped_questions"].append({"text": removed, "marker": None, "by": "người sửa trên trang kết quả"})
            row["decisions"]["questions"] = dict(who, note=f"bỏ câu: {removed}")
    _finish_row(row)
    new["derived_from_version"] = interp.get("version")
    if "sửa trên trang kết quả" not in new["origin"]:
        new["origin"] = new["origin"] + " + sửa trên trang kết quả"
    new["edits"] = list(new.get("edits") or []) + [{"row_id": row_id, "op": op, "value": value, "detail": detail,
                                                    "index": index, "ts": _now()}]
    return new
