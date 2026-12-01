# -*- coding: utf-8 -*-
"""
The /rubric page (round 33 "2A-2", task 4): the user uploads a rubric PDF, the system reads it (text/table — scans are
NOT supported, see round "2A-2d" task 5), detects the stream, extracts criteria with a local LLM, and the user REVIEWS
them (accept/edit/delete/add) — everything must be reviewed before saving, and only a saved rubric can be used for
run_all(rubric_path=...). Every action is logged append-only (checker/rubric_review_log.py).

RUNS IN THE BACKGROUND because reading the rubric + the LLM (Ollama) can be slow — following exactly the compliance_web.py
pattern (JOBS + thread + poll). Does NOT use compliance_web's _RUN_LOCK (this doesn't touch PyMuPDF concurrently with
/compliance in a way needing its own lock -- rubric_pdf_reader still uses fitz but does NOT read at the same time as the
compliance checker in the current design; the shared PYMUPDF_LOCK is still held to be absolutely safe).
"""
import datetime
import hashlib
import json
import os
import re
import threading
import traceback
import uuid

from flask import flash, jsonify, redirect, render_template, request, url_for

from checker import rubric_assemble as ra
from checker import rubric_criterion_rewrite as rcr
from checker import rubric_llm_extract as rle
from checker import rubric_loader as rl
from checker import rubric_office_reader as ror
from checker import rubric_pdf_reader as rpr
from checker import rubric_review_log as rrl
from checker import rubric_stream_detect as rsd
from checker import rubric_table_parse as rtp
from checker import rubric_unit_split as rus
from checker import stream_profile_loader as spl
from pymupdf_lock import PYMUPDF_LOCK

SUPPORTED_EXTENSIONS = (".pdf", ".xlsx", ".docx")

FUNCTION_HELP_PATH = os.path.join(os.path.dirname(__file__), "checker", "rubric_function_help_2026-10-04.json")


def _function_help():
    """A plain-language description of each check function (round '2A-2b', task 5) -- helps the reviewer catch the LLM assigning the wrong function."""
    with open(FUNCTION_HELP_PATH, encoding="utf-8") as f:
        d = json.load(f)
    d.pop("_readme", None)
    return d


def _criterion_status(c):
    """-> (status, display_text, missing_params_list) -- round "2A-2c", task 4: an HONEST STATUS, computed
    directly from the registry (no guessing). Extended in round "2A-3f": a criterion with LINKS (Task 1c) shows "tham chiếu —
    kiểm qua ..." instead of "không kiểm được"; a "nội dung" criterion (Task 2b) shows "chờ chạy ở giai đoạn 2B" instead
    of "không có phép kiểm tương ứng" (the wrong meaning — content HAS questions, it just hasn't run yet, it isn't
    uncheckable)."""
    if c.get("linked_criteria"):
        names = ", ".join(f"{lc.get('id')}{'/' + str(lc['sub']) if lc.get('sub') else ''}" for lc in c["linked_criteria"])
        rubric_names = {lc.get("rubric_name", lc.get("rubric_hash", "")) for lc in c["linked_criteria"]}
        return ("linked", f"tham chiếu — kiểm qua {', '.join(rubric_names)}: {names}", [])
    if c.get("kind") == "nội dung":
        return ("content_pending", "nội dung — chờ chạy ở giai đoạn 2B", [])
    if c.get("function") and c.get("assignment_flags"):
        # 2C-3: a suspected WRONG check assignment (the unit doesn't mention the check's target / the same check for several
        # units with different content) -- must NOT show "đủ tham số — sẽ kiểm"; the reviewer changes/confirms the check first
        return ("assign_unsure", "chưa chắc phép kiểm — " + "; ".join(c["assignment_flags"])
                + " — hãy chọn lại/xác nhận phép kiểm trước khi kiểm", [])
    if not c.get("function") and c.get("unsupported_need"):
        # 2C-4 task 1 / 2C-5 task 0b: no suitable check yet -- states what needs checking; a check the LLM proposed (if any)
        # is only for the REVIEWER TO SEE, NOT run
        prop = f"; LLM đề xuất {c['llm_proposed_function']} — không chạy" if c.get("llm_proposed_function") else ""
        return ("no_check", f"không kiểm được — chưa có phép kiểm phù hợp (cần kiểm: {c['unsupported_need']}{prop})", [])
    if not c.get("function") and c.get("llm_proposed_function"):
        # 2C-5 task 0c: the LLM returned a check name OUTSIDE the catalogue
        return ("no_check", f"không kiểm được — chưa có phép kiểm phù hợp (LLM đề xuất {c['llm_proposed_function']!r}, "
                            "không có trong danh mục — không chạy)", [])
    if not c.get("function"):
        return ("no_check", "không có phép kiểm tương ứng — sẽ ra \"không kiểm được\"", [])
    specs = rle._load_param_specs().get(c["function"], {})
    missing = [p for p in specs if p not in (c.get("params") or {})]
    if not missing:
        return ("ok", "đủ tham số — sẽ kiểm", [])
    return ("missing_params", f"thiếu tham số {', '.join(missing)} — sẽ ra \"không kiểm được\" nếu bạn không điền", missing)


# The single source of truth for the list of "không kiểm được" reasons -- defined in checker/rubric_criterion_rewrite.py
# (round "2A-3", task 3c, which also merged "cần công cụ đạo văn" + kept round "2A-2e"'s "tham chiếu văn bản khác").
UNSUPPORTED_REASONS = rcr.REASONS

_NO_REAL_LINK_WARNING = "chưa có liên kết thật, tiêu chí này sẽ không được kiểm"
# A small guard on the multi-criterion link picker (after incident A36 wrongly linked ALL 76 QĐ 2020 criteria): choosing more
# than this threshold, OR a content criterion (SEM-*), requires confirmation (a browser dialog sets
# confirm_links=yes); without confirmation -> the server refuses, writing NOTHING.
LINK_CONFIRM_THRESHOLD = 20
CONTENT_LINK_GROUP = "nội dung/ngữ nghĩa"  # the group of SEM-* criteria per rcr._GROUP_RULES

# Task 2c "2A-3f": signs that a sub-question still CARRIES A QUALITY JUDGMENT (subjective) instead of objective yes/no evidence
# -- ONLY a warning on the review screen, the reviewer decides, nothing is fixed/deleted automatically.
_QUALITY_LANGUAGE_RE = rcr.QUALITY_LANGUAGE_RE  # the list of signs shared with the 2C-1 one-step flow


def _question_quality_warning(text):
    return bool(_QUALITY_LANGUAGE_RE.search(text or ""))


# ---- Saving a rubric: take the LATEST VERSION + a ROUND-TRIP CHECK (the 2026-10-09h save fix) ----------------------------------------
# The old bug: rubric_save() built the rubric from `approved` = a COPY of the criterion snapshotted when "accept" was clicked;
# every edit AFTER that (assigning a reason, links, deleting/editing questions, changing the check, filling params) only lived in
# extract_result -> lost on save. Also the rubric file had no room for links/reasons/questions. 3 real saved versions
# (0eb81ac1, 8a804b59, 3f4c10cf) were affected.
ROUNDTRIP_FIELDS = ("quote", "kind", "function", "params", "linked_criteria", "unsupported_reason",
                    "unsupported_reason_detail", "questions", "severity")
_MISSING = "<thiếu trường trong file>"


def _final_criteria(s):
    """-> the list of criteria TO SAVE: each accepted/edited criterion takes the LATEST VERSION in the review-page state
    (extract_result), NOT the copy snapshotted when "accept" was clicked. Only the severity (`severity`) is an attribute of the
    accept/edit DECISION (only the decide/batch_accept_reason routes set it, written to the copy in `approved`), so it's taken
    from there. Ordered as on the review page; hand-added criteria (`added`) are appended after, unchanged (no route edits
    them after they're added)."""
    current = s["extract_result"]["criteria"]
    approved = {c.get("criterion_key"): c for c in s.get("approved", [])}
    out = []
    for c in current:
        key = c.get("criterion_key")
        if key in approved:
            latest = json.loads(json.dumps(c))
            if approved[key].get("severity"):
                latest["severity"] = approved[key]["severity"]
            out.append(latest)
    current_keys = {c.get("criterion_key") for c in current}
    out += [json.loads(json.dumps(a)) for k, a in approved.items() if k not in current_keys]  # khong nen xay ra
    out += json.loads(json.dumps(s.get("added", [])))
    return out


def _norm_links(links):
    return [{"rubric_hash": lc.get("rubric_hash"), "rubric_name": lc.get("rubric_name"), "id": lc.get("id"),
             "sub": lc.get("sub")} for lc in (links or [])]


def _expected_view(c):
    """The EXPECTED content of 1 criterion, built DIRECTLY from the review-page state (independent of rubric_assemble)."""
    tat_dinh = c.get("kind") == "tất định"
    return {"quote": c.get("quote"), "kind": c.get("kind"),
            "function": c.get("function") if tat_dinh else None,
            "params": dict(c.get("params") or {}) if tat_dinh else {},
            "linked_criteria": _norm_links(c.get("linked_criteria")),
            "unsupported_reason": c.get("unsupported_reason"),
            "unsupported_reason_detail": c.get("unsupported_reason_detail"),
            "questions": list(c.get("questions") or []),
            "severity": c.get("severity") or ra.DEFAULT_SEVERITY}


def _view_from_rubric(rubric):
    """-> ({criterion_id: content rebuilt from the FILE}, [problems]) -- a field missing from the file is recorded as _MISSING
    (missing isn't treated as empty, so it's caught even when the assembler drops a field that happens to be empty). The
    fan-out entries of the same criterion must be identical."""
    groups, problems = {}, []
    for i, e in enumerate(rubric.get("criteria", [])):
        cid = e.get("criterion_id")
        if not cid:
            problems.append(f"mục criteria[{i}] (id={e.get('id')!r}) trong file không có criterion_id")
            continue
        groups.setdefault(cid, []).append(e)
    views = {}
    for cid, entries in groups.items():
        vs = []
        for e in entries:
            chk = e.get("check") or {}
            vs.append({"quote": e.get("quote", _MISSING), "kind": e.get("kind", _MISSING),
                       "function": chk.get("function"), "params": dict(chk.get("params") or {}),
                       "linked_criteria": _norm_links(e["linked_criteria"]) if "linked_criteria" in e else _MISSING,
                       "unsupported_reason": e.get("unsupported_reason", _MISSING),
                       "unsupported_reason_detail": e.get("unsupported_reason_detail", _MISSING),
                       "questions": list(e["questions"]) if "questions" in e else _MISSING,
                       "severity": e.get("severity", _MISSING)})
        if any(v != vs[0] for v in vs[1:]):
            problems.append(f"{cid}: {len(vs)} mục fan-out trong file KHÔNG giống nhau")
        views[cid] = vs[0]
    return views, problems


def _roundtrip_diffs(final_criteria, rubric):
    """ROUND-TRIP CHECK: compares the content rebuilt from the rubric file with the review-page state, criterion by criterion,
    field by field in ROUNDTRIP_FIELDS (type, check, params, links, reason + document name, questions, severity, verbatim
    text). -> the list of mismatches (empty = a full match)."""
    diffs, expected = [], {}
    for c in final_criteria:
        try:
            cid = ra.stable_criterion_id(c)
        except ValueError as e:
            diffs.append(str(e))
            continue
        if cid in expected:
            diffs.append(f"{cid}: 2 tiêu chí trên trang duyệt có cùng id ổn định")
        expected[cid] = _expected_view(c)
    actual, problems = _view_from_rubric(rubric)
    diffs += problems
    for cid in sorted(expected.keys() - actual.keys()):
        diffs.append(f"{cid}: có trên trang duyệt nhưng KHÔNG có trong file")
    for cid in sorted(actual.keys() - expected.keys()):
        diffs.append(f"{cid}: có trong file nhưng KHÔNG có trên trang duyệt")
    for cid in sorted(expected.keys() & actual.keys()):
        for f in ROUNDTRIP_FIELDS:
            if expected[cid][f] != actual[cid][f]:
                diffs.append(f"{cid} — {f}: trang duyệt = {expected[cid][f]!r}; file = {actual[cid][f]!r}")
    return diffs


def _saved_rubric_rows():
    """-> every SAVED rubric (checker/rubrics/uploaded/*.json) for the /rubric page, newest first, with FLAGS from the log
    (flag_rubric) and marking versions that already have a newer one (another rubric whose derived_from_hash points to it)."""
    flags = rrl.flagged_rubrics()
    rows = []
    if os.path.isdir(RUBRICS_DIR):
        for fn in os.listdir(RUBRICS_DIR):
            if not fn.endswith(".json"):
                continue
            path = os.path.join(RUBRICS_DIR, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            h = d.get("content_hash") or rl.content_hash(d)
            rows.append({"job_id": fn[:-5], "name": d.get("name", fn), "hash": h, "n_criteria": len(d.get("criteria", [])),
                         "derived_from_hash": d.get("derived_from_hash"), "flag": flags.get(h),
                         "saved_at": datetime.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")})
    parents = {r["derived_from_hash"] for r in rows if r["derived_from_hash"]}
    for r in rows:
        r["superseded"] = r["hash"] in parents
    return sorted(rows, key=lambda r: r["saved_at"], reverse=True)


def _list_saved_rubrics():
    """-> [{'hash','name','file'}] -- QĐ 2020 (the system's standard rubric, NOT reviewed via /rubric) COMES FIRST, then
    the REVIEWED rubrics (checker/rubrics/uploaded/*.json). Used for the "linked reviewed rubric" box next to the "Gán lý
    do" button. ONLY stores the link, does NOT run the rubrics stacked (left for phase 2B).
    BUG FIX: a rubric file saved via /rubric does NOT contain `content_hash` (rubric_loader computes it on load, it isn't
    written back to the file) -- previously `d.get("content_hash", "")` was read, so EVERY saved rubric had an EMPTY value
    in the picker (choosing = not choosing). Now computed with exactly rl.content_hash() as when saving."""
    out = [{"hash": rcr.QD2020_HASH, "name": "QĐ 2020 (rubric chuẩn của hệ thống, không qua duyệt)",
            "file": "qd2020_khoaluan.json"}]
    if not os.path.isdir(RUBRICS_DIR):
        return out
    for fn in sorted(os.listdir(RUBRICS_DIR)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(RUBRICS_DIR, fn), encoding="utf-8") as f:
                d = json.load(f)
            out.append({"hash": d.get("content_hash") or rl.content_hash(d), "name": d.get("name", fn), "file": fn})
        except (OSError, json.JSONDecodeError):
            continue
    return out


JOBS = {}
_LOCK = threading.Lock()
RUBRICS_DIR = os.path.join(os.path.dirname(__file__), "checker", "rubrics", "uploaded")


def _state_path(upload_folder, job_id):
    return os.path.join(upload_folder, f"{job_id}_rubric.json")


def _save(upload_folder, job_id):
    with _LOCK:
        data = dict(JOBS[job_id])
    with open(_state_path(upload_folder, job_id), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _load(upload_folder, job_id):
    with _LOCK:
        if job_id in JOBS:
            return dict(JOBS[job_id])
    p = _state_path(upload_folder, job_id)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return None


def _update(upload_folder, job_id, **kw):
    """BUG FIX (found when the user reviewed a real rubric): `JOBS` is in memory only -- the Flask dev server
    (`debug=True`) restarts the process whenever a .py file changes, WIPING `JOBS` in the middle of a review session
    open in the browser; the old `_update()` assumed `JOBS[job_id]` was ALWAYS present -> KeyError as soon as the user
    clicked the next button after a process restart. Recovers by itself from the on-disk state file (the 2nd source of
    truth, which `_save()` writes every time) if missing from memory, exactly as `_load()` already did."""
    with _LOCK:
        if job_id not in JOBS:
            p = _state_path(upload_folder, job_id)
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    JOBS[job_id] = json.load(f)
            else:
                JOBS[job_id] = {}
        JOBS[job_id].update(kw)
    _save(upload_folder, job_id)


ROLES = ("rubric chấm", "hướng dẫn/bối cảnh", "bỏ qua")


def _suggest_sheet_role(sheet_name, preview_rows):
    """-> a role suggestion for 1 xlsx sheet (round "2A-3", task 1) -- ONLY A SUGGESTION, the user chooses (nothing runs automatically)."""
    name_fold = sheet_name.strip().lower()
    if "rubric" in name_fold or "phiếu chấm" in name_fold or "chấm điểm" in name_fold:
        return "rubric chấm"
    # A criterion×score-level table structure (>=2 consecutive rows: numbers then text, the same column set) is a strong
    # sign -- reuses checker/rubric_table_parse.py to detect it, NO separate logic.
    try:
        from checker import rubric_table_parse as rtp
        if len(rtp.parse_xlsx_rubric_any(_CURRENT_XLSX_PATH[0], sheet_name)) >= 2:
            return "rubric chấm"
    except Exception:
        pass
    return "hướng dẫn/bối cảnh"


_CURRENT_XLSX_PATH = [None]  # a temp variable used within 1 _build_role_preview call -- see that function


def _build_role_preview(source_path, classify):
    """-> {'unit': 'sheet'|'range', 'items':[{'key','label','preview','suggested'}], ...}. xlsx: 1 item/sheet.
    docx/pdf: 1 overall "range" (the user types the page/paragraph range that is the grading rubric)."""
    ext = os.path.splitext(source_path)[1].lower()
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(source_path, data_only=True, read_only=True)
        items = []
        _CURRENT_XLSX_PATH[0] = source_path
        for name in wb.sheetnames:
            ws = wb[name]
            preview_lines = []
            for row in ws.iter_rows(min_row=1, max_row=8):
                vals = [str(c.value).strip() for c in row if c.value is not None and str(c.value).strip()]
                if vals:
                    preview_lines.append(" | ".join(vals)[:120])
                if len(preview_lines) >= 5:
                    break
            items.append({"key": name, "label": name, "preview": preview_lines,
                         "suggested": _suggest_sheet_role(name, preview_lines)})
        wb.close()
        # do NOT name the key "items"/"keys"/"values" -- Jinja2 reading a dict attribute with dot-notation
        # (role_preview.sheets) prefers the dict's BUILT-IN METHOD (dict.items is a bound method) before trying
        # a key of the same name, causing TypeError "not iterable" when the template loops over it (a real bug hit in trial use).
        return {"unit": "sheet", "sheets": items}
    # docx/pdf: tong so "trang"/"doan" (dung chung extracted["pages"] da doc o buoc classify)
    return {"unit": "range", "sheets": [], "n_locations": classify.get("n_pages") or classify.get("n_paragraphs")}


def _split_pages_by_role_xlsx(extracted, roles):
    """-> {role: extracted_subset} -- filters extracted["pages"] (already tagged 'SheetName!cell' in 'page') by the role
    the user assigned to each SHEET (round "2A-3", task 1). "bỏ qua" (skipped) sheets are excluded completely."""
    out = {role: {"pages": []} for role in ROLES}
    for p in extracted["pages"]:
        sheet = str(p["page"]).split("!")[0]
        role = roles.get(sheet, "bỏ qua")
        out.setdefault(role, {"pages": []})["pages"].append(p)
    return out


_DOAN_RE = re.compile(r"^đoạn\s+(\d+)$")


def _split_pages_by_role_range(extracted, range_start, range_end):
    """-> {'rubric chấm': ..., 'rest': ...} -- filters by page range (PDF, integers) or paragraph range (docx, "đoạn
    N") (round "2A-3", task 1). docx table cells (with no paragraph number) ALWAYS fall into 'rest' -- a known limitation,
    see the report."""
    rubric_cham, rest = [], []
    for p in extracted["pages"]:
        loc = p["page"]
        n = loc if isinstance(loc, int) else None
        if n is None and isinstance(loc, str):
            m = _DOAN_RE.match(loc)
            if m:
                n = int(m.group(1))
        if n is not None and range_start <= n <= range_end:
            rubric_cham.append(p)
        else:
            rest.append(p)
    return {"rubric chấm": {"pages": rubric_cham}, "rest": {"pages": rest}}


def _run_classify(upload_folder, job_id, source_path):
    try:
        _update(upload_folder, job_id, status="classifying")
        with PYMUPDF_LOCK:
            classify, extracted = ror.classify_and_extract(source_path)
        if extracted.get("error"):
            _update(upload_folder, job_id, status="error", message=extracted["error"])
            return
        # Task 5c "2A-2d": a PDF with text but some pages without a text layer -- must warn + make the reviewer
        # confirm they know before continuing (criteria on those pages won't be extracted).
        pages_without_text = classify.get("pages_without_text") or []
        if pages_without_text:
            _update(upload_folder, job_id, status="partial_scan_confirm", classify=classify, extracted=extracted)
            return
        role_preview = _build_role_preview(source_path, classify)
        _update(upload_folder, job_id, status="role_assignment", classify=classify, extracted=extracted,
               role_preview=role_preview)
    except Exception:
        _update(upload_folder, job_id, status="error", message="Lỗi khi đọc rubric.", detail=traceback.format_exc())


def _criterion_key(source_or_quote):
    return hashlib.sha256(str(source_or_quote).encode("utf-8")).hexdigest()[:12]


def _finalize_table_criterion(enriched):
    """-> attaches kind/params/status (compatible with checker/rubric_assemble.py + _criterion_status) to 1 table criterion
    that has gone through rcr.rewrite_and_classify() (round "2A-3", task 3/4)."""
    c = dict(enriched)
    c["criterion_key"] = _criterion_key(c["source"])
    c["decision"] = None
    c["page"] = c["source"]  # tuong thich hien thi/rubric_assemble (doc "page")
    c["params"] = {}
    c["guidance_links"] = []
    c["unsupported_reason"] = c.get("reason")
    c["unsupported_reason_detail"] = c.get("reason_detail")   # 2C-5 task 0c: a check name outside the catalogue
    c["linked_criteria"] = c.get("linked_criteria") or []
    if c["classification"] == "tat_dinh" and c.get("function"):
        c["kind"], c["function_display"] = "tất định", c["function"]
    elif c["classification"] == "tat_dinh" and c["linked_criteria"]:
        # Task 1 "2A-3f": links (possibly to SEVERAL criteria) are ONLY STORED, NOT stacked onto the rubric when running (left
        # for 2B) -- internally kind is still "không kiểm được" (the rubric_loader schema needs no "check" for this kind), but
        # the review screen shows it differently ("tham chiếu..." instead of "không kiểm được") via _criterion_status() reading c["linked_criteria"].
        c["kind"], c["function"] = "không kiểm được", None
        names = ", ".join(f"{lc.get('id')}/{lc.get('sub')}" for lc in c["linked_criteria"])
        c["note"] = f"Liên kết tới: {names} -- chỉ lưu liên kết, chưa chạy chồng (giai đoạn 2B)."
    elif c["classification"] == "noi_dung":
        c["kind"], c["function"] = "nội dung", None
    else:
        c["kind"], c["function"] = "không kiểm được", None
        if not c.get("note"):
            c["note"] = f"Lý do: {c.get('reason') or 'khác'}"
    status, label, missing = _criterion_status(c)
    c["status"], c["status_label"], c["missing_params"] = status, label, missing
    return c


def _run_extract_v3(upload_folder, job_id, confirmed_stream):
    """Tasks 2+3 "2A-3": xlsx -- splits out the grading rubric by STRUCTURE (checker/rubric_table_parse.py, NO LLM), then the
    LLM rewrites + proposes a classification/links for EACH criterion (checker/rubric_criterion_rewrite.py); docx/pdf -- there's
    NO structure-based table splitter of their own yet, so the old pipeline (checker/rubric_llm_extract.py v2) is reused on
    exactly the page/paragraph range assigned the "rubric chấm" role (see the REMARKS in the changes file about this scope
    limit)."""
    try:
        _update(upload_folder, job_id, status="extracting")
        s = _load(upload_folder, job_id)
        allowed = spl.allowed_functions_for_stream(confirmed_stream)
        source_path = s["pdf_path"]
        is_xlsx = source_path.lower().endswith(".xlsx")
        linkable = rcr.list_llm_linkable_criteria()   # 2C-8: fixed rubrics only, in a stable order (excluding uploaded/)
        guidance_pages = s.get("guidance_pages") or {"pages": []}
        with PYMUPDF_LOCK:
            guidance_units = rus.split_units(guidance_pages) if guidance_pages["pages"] else []

        if is_xlsx:
            roles = s["role_detail"]
            table_criteria = []
            for sheet, role in roles.items():
                if role != "rubric chấm":
                    continue
                with PYMUPDF_LOCK:
                    # 2C-4 task 3: the (old) 3-row scoring sheet FIRST; if it yields no criteria, read by the TEMPLATE
                    # static/rubric_template.xlsx (one criterion per row) -- split by column, NO LLM used to find criteria
                    table_criteria.extend(rtp.parse_xlsx_rubric_any(source_path, sheet))
            enriched = [rcr.rewrite_and_classify(c, allowed, linkable) for c in table_criteria]
            failures = []
            failed = [e["source"] for e in enriched if e.get("llm_failed")]
            if failed:
                failures.append({"step": "viết gọn + phân loại tiêu chí (LLM)", "units": failed,
                                 "error": next(e["llm_error"] for e in enriched if e.get("llm_failed"))})
            criteria = [_finalize_table_criterion(e) for e in enriched]
            links = rcr.propose_guidance_links(criteria, guidance_units, failures=failures) if guidance_units else {}
            for c in criteria:
                c["guidance_links"] = links.get(c["source"], [])
            result = {"criteria": criteria, "rejected_not_grounded": [], "rejected_bad_params": [],
                      "content_questions": [], "ollama_available": ol_reachable(), "guidance_units": guidance_units,
                      "filtered_out_units": [], "design": "2a3_table", "llm_failures": failures,
                      "n_total_units": len(table_criteria)}
        else:
            rubric_cham_pages = s.get("rubric_cham_pages") or {"pages": []}
            with PYMUPDF_LOCK:
                result = rle.extract_criteria_v2(rubric_cham_pages, allowed_functions=allowed)
            for c in result["criteria"]:
                c["criterion_key"] = _criterion_key(c["quote"])
                c["decision"] = None
                c["guidance_links"] = []
                c["levels"], c["group"], c["weight"], c["grader"], c["admin_note"] = None, None, None, None, None
                c["short_sentence"], c["ungrounded_numbers_list"], c["linked_criteria"] = None, [], []
                status, label, missing = _criterion_status(c)
                c["status"], c["status_label"], c["missing_params"] = status, label, missing
            result.setdefault("llm_failures", [])
            if guidance_units:
                links = rcr.propose_guidance_links(
                    [{"source": c["criterion_key"], "quote": c["quote"]} for c in result["criteria"]],
                    guidance_units, failures=result["llm_failures"])
                for c in result["criteria"]:
                    c["guidance_links"] = links.get(c["criterion_key"], [])
            result["guidance_units"] = guidance_units
            result["design"] = "2a3_legacy"
            result["n_total_units"] = len(result.get("units", [])) + len(result.get("filtered_out_units", [])) + \
                len({n for f in result["llm_failures"] for n in f["units"] if isinstance(n, int)})
        if result.get("llm_failures"):
            # 2C-4 task 2: an LLM/Ollama ERROR -> does NOT move on to review (an incomplete result looks just like "no criteria");
            # reports which step failed + how many units are unprocessed; the user clicks "Chạy lại phần lỗi" (the finished part
            # is taken back from the cache, errors are NOT cached so they're really called again)
            fails = result["llm_failures"]
            _update(upload_folder, job_id, status="llm_error", llm_error={
                "steps": [{"step": f["step"], "n_units": len(f["units"]), "error": f["error"]} for f in fails],
                "n_unprocessed": len({str(u) for f in fails for u in f["units"]}),
                "n_total": result.get("n_total_units")})
            return
        _update(upload_folder, job_id, status="review_pending", extract_result=result, approved=[], added=[],
               llm_error=None, review_started_at=datetime.datetime.now().isoformat(timespec="seconds"))
    except Exception:
        _update(upload_folder, job_id, status="error", message="Lỗi khi trích tiêu chí.", detail=traceback.format_exc())


def ol_reachable():
    from checker import ollama_local as ol
    return ol.is_server_reachable()


def register(app, upload_folder):
    os.makedirs(RUBRICS_DIR, exist_ok=True)

    @app.route("/rubric", methods=["GET"])
    def rubric_index():
        return render_template("rubric_index.html", saved_rows=_saved_rubric_rows())

    @app.route("/rubric/scan", methods=["POST"])
    def rubric_scan():
        f = request.files.get("file")
        ext = os.path.splitext(f.filename or "")[1].lower() if f else ""
        if f is None or f.filename == "" or ext not in SUPPORTED_EXTENSIONS:
            flash("Hãy chọn một tệp rubric PDF, XLSX hoặc DOCX.")
            return redirect(url_for("rubric_index"))
        job_id = uuid.uuid4().hex
        source_path = os.path.join(upload_folder, f"{job_id}_rubric{ext}")
        os.makedirs(upload_folder, exist_ok=True)
        f.save(source_path)
        with _LOCK:
            JOBS[job_id] = {"status": "queued", "filename": f.filename, "pdf_path": source_path}
        threading.Thread(target=_run_classify, args=(upload_folder, job_id, source_path), daemon=True).start()
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/status.json", methods=["GET"])
    def rubric_status(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            return jsonify({"status": "unknown"}), 404
        return jsonify({"status": s.get("status"), "message": s.get("message")})

    @app.route("/rubric/<job_id>", methods=["GET"])
    def rubric_view(job_id):
        s = _load(upload_folder, job_id)
        if s is None:
            flash("Không tìm thấy phiên duyệt rubric này.")
            return redirect(url_for("rubric_index"))
        status = s.get("status")
        if status in ("queued", "classifying", "extracting"):
            return render_template("rubric_progress.html", job_id=job_id, filename=s.get("filename"), status=status)
        if status == "error":
            return render_template("rubric_progress.html", job_id=job_id, filename=s.get("filename"), status=status,
                                   message=s.get("message"))
        if status == "llm_error":
            return render_template("rubric_llm_error.html", job_id=job_id, filename=s.get("filename"),
                                   llm_error=s.get("llm_error") or {})
        if status == "partial_scan_confirm":
            return render_template("rubric_partial_scan_confirm.html", job_id=job_id, filename=s.get("filename"),
                                   classify=s["classify"])
        if status == "role_assignment":
            return render_template("rubric_role_assign.html", job_id=job_id, filename=s.get("filename"),
                                   classify=s["classify"], role_preview=s["role_preview"], roles=ROLES)
        if status == "stream_pending":
            return render_template("rubric_stream_confirm.html", job_id=job_id, filename=s.get("filename"),
                                   classify=s["classify"], stream_result=s["stream_result"],
                                   all_streams=spl.NAME_TO_FILE.keys())
        if status in ("review_pending", "saved"):
            fhelp = _function_help()
            linkable = rcr.list_linkable_criteria()
            linkable_by_group = {}
            for it in linkable:
                linkable_by_group.setdefault(it["group"], []).append(it)
            return render_template("rubric_review.html", job_id=job_id, filename=s.get("filename"),
                                   classify=s["classify"], confirmed_stream=s.get("confirmed_stream"),
                                   extract_result=s["extract_result"],
                                   approved=s.get("approved", []), added=s.get("added", []),
                                   saved=status == "saved", rubric_hash=s.get("rubric_hash"),
                                   function_help=fhelp, all_functions=sorted(fhelp.keys()),
                                   filtered_out_units=s["extract_result"].get("filtered_out_units", []),
                                   unsupported_reasons=UNSUPPORTED_REASONS, saved_rubrics=_list_saved_rubrics(),
                                   guidance_units=s["extract_result"].get("guidance_units", []),
                                   review_started_at=s.get("review_started_at"), review_finished_at=s.get("finished"),
                                   design=s["extract_result"].get("design", "2a3_table"),
                                   linkable_by_group=linkable_by_group, question_quality_warning=_question_quality_warning,
                                   link_confirm_threshold=LINK_CONFIRM_THRESHOLD, content_link_group=CONTENT_LINK_GROUP,
                                   reopened_into_job_id=s.get("reopened_into_job_id"),
                                   reopened_from_job_id=s.get("reopened_from_job_id"),
                                   reopened_from_hash=s.get("reopened_from_hash"),
                                   rubric_flag=rrl.flagged_rubrics().get(s.get("rubric_hash")) if s.get("rubric_hash") else None)
        return render_template("rubric_progress.html", job_id=job_id, filename=s.get("filename"), status=status)

    @app.route("/rubric/<job_id>/confirm_partial_scan", methods=["POST"])
    def rubric_confirm_partial_scan(job_id):
        """Task 5c "2A-2d": the reviewer confirms they KNOW some pages have no text layer (criteria on those pages
        won't be extracted) before continuing to the stream-detection step."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "partial_scan_confirm":
            flash("Phiên duyệt không ở trạng thái chờ xác nhận trang thiếu chữ.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", "")
        rrl.append("confirm_kind", job_id, reviewer,
                  detail={"pages_without_text": s["classify"].get("pages_without_text", [])})
        role_preview = _build_role_preview(s["pdf_path"], s["classify"])
        _update(upload_folder, job_id, status="role_assignment", role_preview=role_preview, reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/confirm_roles", methods=["POST"])
    def rubric_confirm_roles(job_id):
        """Task 1 "2A-3": the user assigns a role ("rubric chấm"/"hướng dẫn/bối cảnh"/"bỏ qua") to each sheet
        (xlsx) or page/paragraph range (docx/pdf). "bỏ qua" sheets/parts are dropped IMMEDIATELY, not sent to the LLM, not shown
        on the review screen. Not fully assigned -> can't proceed (a choice is forced, there's no hidden default)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "role_assignment":
            flash("Phiên duyệt không ở trạng thái chờ gán vai trò.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", "")
        preview = s["role_preview"]
        extracted = s["extracted"]
        if preview["unit"] == "sheet":
            roles = {}
            for item in preview["sheets"]:
                role = request.form.get(f"role__{item['key']}")
                if role not in ROLES:
                    flash(f"Hãy chọn vai trò cho mọi sheet (thiếu: {item['key']}).")
                    return redirect(url_for("rubric_view", job_id=job_id))
                roles[item["key"]] = role
            by_role = _split_pages_by_role_xlsx(extracted, roles)
            rubric_cham_pages = by_role.get("rubric chấm", {"pages": []})
            guidance_pages = by_role.get("hướng dẫn/bối cảnh", {"pages": []})
            role_detail = roles
        else:
            try:
                range_start = int(request.form.get("range_start"))
                range_end = int(request.form.get("range_end"))
            except (TypeError, ValueError):
                flash("Hãy nhập đúng khoảng trang/đoạn là rubric chấm.")
                return redirect(url_for("rubric_view", job_id=job_id))
            rest_role = request.form.get("rest_role")
            if rest_role not in ("hướng dẫn/bối cảnh", "bỏ qua"):
                flash("Hãy chọn vai trò cho phần còn lại.")
                return redirect(url_for("rubric_view", job_id=job_id))
            split = _split_pages_by_role_range(extracted, range_start, range_end)
            rubric_cham_pages = split["rubric chấm"]
            guidance_pages = split["rest"] if rest_role == "hướng dẫn/bối cảnh" else {"pages": []}
            role_detail = {"range_start": range_start, "range_end": range_end, "rest_role": rest_role}
        if not rubric_cham_pages["pages"]:
            flash('Chưa có phần nào gán vai trò "rubric chấm" -- không có gì để trích.')
            return redirect(url_for("rubric_view", job_id=job_id))
        rrl.append("assign_roles", job_id, reviewer, detail={"roles": role_detail})
        with PYMUPDF_LOCK:
            stream_result = rsd.detect_stream({"pages": rubric_cham_pages["pages"] + guidance_pages["pages"]})
        _update(upload_folder, job_id, status="stream_pending", stream_result=stream_result, reviewer=reviewer,
               rubric_cham_pages=rubric_cham_pages, guidance_pages=guidance_pages, role_detail=role_detail)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/confirm_stream", methods=["POST"])
    def rubric_confirm_stream(job_id):
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "stream_pending":
            flash("Phiên duyệt không ở trạng thái chờ xác nhận luồng.")
            return redirect(url_for("rubric_index"))
        chosen = request.form.get("stream")
        reviewer = request.form.get("reviewer", "")
        detected = s["stream_result"]["stream"]
        action = "confirm_stream" if chosen == detected else "override_stream"
        rrl.append(action, job_id, reviewer, detail={"detected": detected, "chosen": chosen})
        _update(upload_folder, job_id, confirmed_stream=chosen, reviewer=reviewer, status="extracting")
        threading.Thread(target=_run_extract_v3, args=(upload_folder, job_id, chosen), daemon=True).start()
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/retry_extract", methods=["POST"])
    def rubric_retry_extract(job_id):
        """2C-4 task 2: reruns the criterion-extraction step after an LLM/Ollama error -- finished parts come back from the cache, failed parts are called again."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "llm_error":
            flash("Phiên này không ở trạng thái lỗi LLM — không cần chạy lại.")
            return redirect(url_for("rubric_view", job_id=job_id))
        _update(upload_folder, job_id, status="extracting")   # before running in the background -> the page doesn't show the old error again
        threading.Thread(target=_run_extract_v3, args=(upload_folder, job_id, s["confirmed_stream"]), daemon=True).start()
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/decide", methods=["POST"])
    def rubric_decide(job_id):
        """One action/submit: accept/edit/delete for 1 machine-extracted criterion (by criterion_key), or add 1
        new hand-added criterion. Logged append-only IMMEDIATELY (not waiting for the rubric to be saved)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        act = request.form.get("do")
        approved, added = list(s.get("approved", [])), list(s.get("added", []))
        if act in ("accept", "edit", "delete"):
            key = request.form.get("criterion_key")
            crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
            if crit is None:
                flash("Không tìm thấy tiêu chí này.")
                return redirect(url_for("rubric_view", job_id=job_id))
            rrl.append(act, job_id, reviewer, detail={"criterion_key": key, "quote": crit["quote"][:200]})
            if act == "accept":
                approved = [c for c in approved if c.get("criterion_key") != key] + [dict(crit)]
            elif act == "edit":
                edited = dict(crit)
                if request.form.get("severity"):
                    edited["severity"] = request.form["severity"]
                if request.form.get("edited_function"):
                    # ALSO written to the review-page state: on save the latest version is taken from extract_result (_final_criteria)
                    edited["function"] = crit["function"] = request.form["edited_function"]
                approved = [c for c in approved if c.get("criterion_key") != key] + [edited]
            elif act == "delete":
                approved = [c for c in approved if c.get("criterion_key") != key]
        elif act == "add":
            new_c = {"quote": request.form.get("quote", "").strip(), "page": None, "function": None,
                     "kind": "không kiểm được", "params": {}, "note": "thêm tay bởi người duyệt (máy bỏ sót)",
                     "manual_id": request.form.get("manual_id", "CUSTOM-ADDED").strip() or "CUSTOM-ADDED",
                     "severity": request.form.get("severity", "bắt buộc"), "criterion_key": f"manual-{uuid.uuid4().hex[:8]}"}
            added.append(new_c)
            rrl.append("add", job_id, reviewer, detail={"criterion_key": new_c["criterion_key"], "quote": new_c["quote"][:200]})
        _update(upload_folder, job_id, approved=approved, added=added, extract_result=s["extract_result"],
                reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/change_check", methods=["POST"])
    def rubric_change_check(job_id):
        """Task 4 "2A-3": changes the check of 1 criterion (chosen from the catalogue, with a plain-language description) -- previously
        the "Sửa" (edit) button could only change the severity. Changing the check resets params (the old function's params don't
        apply to the new one)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        new_function = request.form.get("new_function", "").strip()
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is None or new_function not in rle._load_param_specs():
            flash("Không tìm thấy tiêu chí hoặc phép kiểm không hợp lệ.")
            return redirect(url_for("rubric_view", job_id=job_id))
        old_function = crit.get("function")
        crit["function"], crit["kind"], crit["params"] = new_function, "tất định", {}
        crit["assignment_flags"] = []   # nguoi duyet tu chon phep kiem -> het nghi gan sai (2C-3)
        status, label, missing = _criterion_status(crit)
        crit["status"], crit["status_label"], crit["missing_params"] = status, label, missing
        rrl.append("change_check", job_id, reviewer, detail={"criterion_key": key, "old_function": old_function,
                                                              "new_function": new_function})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/remove_guidance_link", methods=["POST"])
    def rubric_remove_guidance_link(job_id):
        """Task 3 "2A-3": removes 1 LLM-proposed instruction-unit->criterion link (the reviewer finds it wrong)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        try:
            unit_n = int(request.form.get("unit_n"))
        except (TypeError, ValueError):
            return redirect(url_for("rubric_view", job_id=job_id))
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is not None and unit_n in (crit.get("guidance_links") or []):
            crit["guidance_links"].remove(unit_n)
            rrl.append("remove_guidance_link", job_id, reviewer, detail={"criterion_key": key, "unit_n": unit_n})
            _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/batch_accept_reason", methods=["POST"])
    def rubric_batch_accept_reason(job_id):
        """Task 4 "2A-3": reviews in ONE GO every "không kiểm được" criterion with the SAME reason -- still logging EACH
        criterion (not 1 combined line, so rubric_review_stats.py counts exactly as with hand review)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        reason = request.form.get("reason")
        severity = request.form.get("severity", "bắt buộc")
        approved = list(s.get("approved", []))
        matched = [c for c in s["extract_result"]["criteria"] if c.get("kind") == "không kiểm được"
                  and c.get("unsupported_reason") == reason]
        if not matched:
            flash("Không có tiêu chí 'không kiểm được' nào khớp lý do này.")
            return redirect(url_for("rubric_view", job_id=job_id))
        for crit in matched:
            edited = dict(crit, severity=severity)
            approved = [c for c in approved if c.get("criterion_key") != crit["criterion_key"]] + [edited]
            rrl.append("batch_accept_reason", job_id, reviewer, detail={"criterion_key": crit["criterion_key"],
                                                                        "reason": reason})
        _update(upload_folder, job_id, approved=approved, reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/fill_param", methods=["POST"])
    def rubric_fill_param(job_id):
        """The reviewer fills in a parameter the machine missed, right on the review screen (round '2A-2c', task 4). Logged as
        action=fill_param (eval/rubric_review_stats.py counts it in the figures as a MACHINE PARAMETER-OMISSION ERROR, not
        an ordinary edit)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        pname = request.form.get("param_name", "").strip()
        praw = request.form.get("param_value", "").strip()
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is None or not pname:
            flash("Không tìm thấy tiêu chí hoặc tên tham số này.")
            return redirect(url_for("rubric_view", job_id=job_id))
        specs = rle._load_param_specs().get(crit.get("function") or "", {})
        if pname not in specs:
            flash(f"Tham số '{pname}' không nằm trong registry của hàm này.")
            return redirect(url_for("rubric_view", job_id=job_id))
        try:
            pval = json.loads(praw)
        except (json.JSONDecodeError, ValueError):
            pval = praw
        type_errs = rl._check_type(pval, specs[pname], pname)
        if type_errs:
            flash(f"Giá trị không đúng kiểu yêu cầu: {'; '.join(type_errs)}")
            return redirect(url_for("rubric_view", job_id=job_id))
        crit.setdefault("params", {})[pname] = pval
        crit.setdefault("params_filled_by_reviewer", []).append(pname)
        status, label, missing = _criterion_status(crit)
        crit["status"], crit["status_label"], crit["missing_params"] = status, label, missing
        rrl.append("fill_param", job_id, reviewer, detail={"criterion_key": key, "param_name": pname})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/reclassify_unit", methods=["POST"])
    def rubric_reclassify_unit(job_id):
        """Adds back 1 unit dropped by the deterministic filter (round '2A-2c', task 2) -- the unit is NOT lost, the reviewer sees
        it in a separate section and clicks add-back here; it becomes 1 "không kiểm được" criterion like a criterion the
        machine missed, and the reviewer assigns a function/params later if needed."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        try:
            unit_n = int(request.form.get("unit_n"))
        except (TypeError, ValueError):
            flash("Số đơn vị không hợp lệ.")
            return redirect(url_for("rubric_view", job_id=job_id))
        filtered = s["extract_result"].get("filtered_out_units", [])
        unit = next((u for u in filtered if u["n"] == unit_n), None)
        if unit is None:
            flash("Không tìm thấy đơn vị này trong danh sách bị lọc.")
            return redirect(url_for("rubric_view", job_id=job_id))
        new_c = {"quote": unit["text"], "page": unit.get("page"), "function": None, "kind": "không kiểm được",
                 "params": {}, "note": "người duyệt thêm lại từ đơn vị bị bộ lọc tất định loại (lượt 2A-2c, việc 2)",
                 "manual_id": f"RECLASSIFIED-UNIT-{unit_n}", "severity": "bắt buộc",
                 "criterion_key": f"reclass-{unit_n}-{uuid.uuid4().hex[:6]}", "unit_number": unit_n,
                 "levels": None, "group": None, "weight": None, "grader": None, "admin_note": None,
                 "short_sentence": None, "ungrounded_numbers_list": [], "linked_criteria": [], "guidance_links": []}
        status, label, missing = _criterion_status(new_c)
        new_c["status"], new_c["status_label"], new_c["missing_params"] = status, label, missing
        s["extract_result"]["criteria"].append(new_c)
        s["extract_result"]["filtered_out_units"] = [u for u in filtered if u["n"] != unit_n]
        rrl.append("reclassify_unit", job_id, reviewer, detail={"unit_n": unit_n, "quote": unit["text"][:200]})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/set_reason", methods=["POST"])
    def rubric_set_reason(job_id):
        """Round "2A-2e", task 3: the reviewer chooses a structured REASON for a "không kiểm được" criterion (outside the
        file / needs an oral exam / needs source code / needs the grader's judgment / refers to another document [+ a link to
        a reviewed rubric, ONLY the link is stored, NOT run stacked] / other). If the criterion IS CURRENTLY "tất định"/"nội
        dung" (the reviewer deliberately changes its type to "không kiểm được"), `reclassified_from` is also recorded --
        rubric_review_stats.py counts it separately, NOT counting an ordinary reason assignment as a machine error."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        reason = request.form.get("reason")
        detail_text = request.form.get("reason_detail", "").strip()
        linked_hash = request.form.get("linked_rubric_hash", "").strip()
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is None or reason not in UNSUPPORTED_REASONS:
            flash("Không tìm thấy tiêu chí hoặc lý do không hợp lệ.")
            return redirect(url_for("rubric_view", job_id=job_id))
        chosen = []
        if reason == "tham chiếu văn bản khác":
            refs = request.form.getlist("link_refs")
            by_ref = {f"{it['rubric_hash']}|{it['id']}|{it['sub'] or ''}": it for it in rcr.list_linkable_criteria()}
            chosen = [by_ref[r] for r in refs if r in by_ref]
        has_content = any(it["group"] == CONTENT_LINK_GROUP for it in chosen)
        if (len(chosen) > LINK_CONFIRM_THRESHOLD or has_content) and request.form.get("confirm_links") != "yes":
            # Check BEFORE any write (criterion not changed yet, log not written yet) -- a refusal leaves no half-done trace
            groups = {}
            for it in chosen:
                groups[it["group"]] = groups.get(it["group"], 0) + 1
            why = []
            if len(chosen) > LINK_CONFIRM_THRESHOLD:
                why.append(f"nhiều hơn {LINK_CONFIRM_THRESHOLD}")
            if has_content:
                why.append("có tiêu chí loại nội dung (SEM-*)")
            flash(f"⚠ CHƯA GHI: đã chọn {len(chosen)} tiêu chí liên kết ({' và '.join(why)}) — các nhóm: "
                  + "; ".join(f"{g}: {n}" for g, n in groups.items())
                  + ". Kiểm lại lựa chọn, bấm \"Gán lý do\" và xác nhận trong hộp thoại nếu đúng ý.")
            return redirect(url_for("rubric_view", job_id=job_id))
        reclassified_from = None
        if crit.get("kind") != "không kiểm được":
            reclassified_from = crit.get("kind")
            crit["kind"] = "không kiểm được"
            crit["function"] = None
        crit["unsupported_reason"] = reason
        crit["unsupported_reason_detail"] = detail_text if reason in ("tham chiếu văn bản khác", "khác") else None
        crit["linked_rubric_hash"] = linked_hash if reason == "tham chiếu văn bản khác" and linked_hash else None
        log_detail = {"criterion_key": key, "reason": reason, "reason_detail": crit["unsupported_reason_detail"],
                      "linked_rubric_hash": crit["linked_rubric_hash"]}
        if reclassified_from:
            log_detail["reclassified_from"] = reclassified_from
        rrl.append("set_reason", job_id, reviewer, detail=log_detail)

        # REAL links to another rubric's criteria (including QĐ 2020) chosen RIGHT IN the "Gán lý do" form (the link box
        # next to the button) -- previously a separate collapsed block had to be used; the reviewer stayed next to the "Gán lý
        # do" button so no real link was ever created (found when checking the reopened session 8a804b59...).
        old_links = crit.get("linked_criteria") or []
        if reason == "tham chiếu văn bản khác":
            new_links = [{"rubric_hash": it["rubric_hash"], "rubric_name": it["rubric_name"], "id": it["id"],
                          "sub": it["sub"]} for it in chosen]
        else:
            new_links = []  # a different reason -> links no longer make sense
        if new_links != old_links:
            crit["linked_criteria"] = new_links
            rrl.append("set_links", job_id, reviewer, detail={"criterion_key": key, "linked_criteria": new_links,
                                                               "via": "set_reason"})
        if new_links:
            names = ", ".join(f"{lc['id']}/{lc['sub']}" for lc in new_links)
            crit["note"] = f"Liên kết tới: {names} -- chỉ lưu liên kết, chưa chạy chồng (giai đoạn 2B)."
        elif reason == "tham chiếu văn bản khác":
            flash(f"⚠ {_NO_REAL_LINK_WARNING}")
        status, label, missing = _criterion_status(crit)
        crit["status"], crit["status_label"], crit["missing_params"] = status, label, missing
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/set_links", methods=["POST"])
    def rubric_set_links(job_id):
        """Task 1 "2A-3f": the reviewer picks (SEVERAL) criteria of another reviewed rubric (including QĐ 2020 --
        rcr.list_linkable_criteria()) to LINK to 1 criterion -- ONLY THE LINK IS STORED, not run stacked (2B). Fully
        replaces this criterion's old link list (chosen afresh on each submit)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        refs = request.form.getlist("link_refs")
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is None:
            flash("Không tìm thấy tiêu chí.")
            return redirect(url_for("rubric_view", job_id=job_id))
        linkable_by_ref = {f"{it['rubric_hash']}|{it['id']}|{it['sub'] or ''}": it for it in rcr.list_linkable_criteria()}
        chosen = [linkable_by_ref[r] for r in refs if r in linkable_by_ref]
        if refs and not chosen:
            flash("Lựa chọn liên kết không hợp lệ.")
            return redirect(url_for("rubric_view", job_id=job_id))
        reclassified_from = None
        if not chosen and crit.get("kind") == "không kiểm được" and crit.get("linked_criteria"):
            reclassified_from = None  # all links removed -- stays "không kiểm được" as before, not counted as a type change
        elif chosen and crit.get("kind") != "không kiểm được":
            reclassified_from = crit.get("kind")
        crit["linked_criteria"] = [{"rubric_hash": it["rubric_hash"], "rubric_name": it["rubric_name"],
                                    "id": it["id"], "sub": it["sub"]} for it in chosen]
        if chosen:
            crit["kind"], crit["function"] = "không kiểm được", None
            names = ", ".join(f"{it['id']}/{it['sub']}" for it in chosen)
            crit["note"] = f"Liên kết tới: {names} -- chỉ lưu liên kết, chưa chạy chồng (giai đoạn 2B)."
        status, label, missing = _criterion_status(crit)
        crit["status"], crit["status_label"], crit["missing_params"] = status, label, missing
        log_detail = {"criterion_key": key, "linked_criteria": crit["linked_criteria"]}
        if reclassified_from:
            log_detail["reclassified_from"] = reclassified_from
        rrl.append("set_links", job_id, reviewer, detail=log_detail)
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/add_question", methods=["POST"])
    def rubric_add_question(job_id):
        """Task 2a "2A-3f": adds 1 sub-question to a "nội dung" criterion."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        text = request.form.get("question_text", "").strip()
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        if crit is None or crit.get("kind") != "nội dung" or not text:
            flash("Không tìm thấy tiêu chí 'nội dung' hoặc câu hỏi rỗng.")
            return redirect(url_for("rubric_view", job_id=job_id))
        crit.setdefault("questions", []).append(text)
        rrl.append("add_question", job_id, reviewer, detail={"criterion_key": key, "question_text": text,
                                                              "index": len(crit["questions"]) - 1})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/edit_question", methods=["POST"])
    def rubric_edit_question(job_id):
        """Task 2a "2A-3f": edits 1 sub-question by index (the index in the criterion's questions list)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        new_text = request.form.get("question_text", "").strip()
        try:
            idx = int(request.form.get("index"))
        except (TypeError, ValueError):
            return redirect(url_for("rubric_view", job_id=job_id))
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        questions = (crit or {}).get("questions") or []
        if crit is None or not new_text or not (0 <= idx < len(questions)):
            flash("Không tìm thấy tiêu chí/câu hỏi hoặc nội dung rỗng.")
            return redirect(url_for("rubric_view", job_id=job_id))
        old_text = questions[idx]
        questions[idx] = new_text
        rrl.append("edit_question", job_id, reviewer, detail={"criterion_key": key, "index": idx,
                                                               "old_text": old_text, "new_text": new_text})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/delete_question", methods=["POST"])
    def rubric_delete_question(job_id):
        """Task 2a "2A-3f": deletes 1 sub-question by index."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt tiêu chí.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        key = request.form.get("criterion_key")
        try:
            idx = int(request.form.get("index"))
        except (TypeError, ValueError):
            return redirect(url_for("rubric_view", job_id=job_id))
        crit = next((c for c in s["extract_result"]["criteria"] if c["criterion_key"] == key), None)
        questions = (crit or {}).get("questions") or []
        if crit is None or not (0 <= idx < len(questions)):
            flash("Không tìm thấy tiêu chí/câu hỏi.")
            return redirect(url_for("rubric_view", job_id=job_id))
        removed = questions.pop(idx)
        rrl.append("delete_question", job_id, reviewer, detail={"criterion_key": key, "index": idx, "text": removed})
        _update(upload_folder, job_id, extract_result=s["extract_result"], reviewer=reviewer)
        return redirect(url_for("rubric_view", job_id=job_id))

    @app.route("/rubric/<job_id>/reopen", methods=["POST"])
    def rubric_reopen(job_id):
        """Reopens 1 SAVED session to keep editing -- ONLY when the user deliberately clicks + confirms (the `confirm` checkbox).
        NEVER overwrites the saved version: creates 1 NEW JOB_ID with exactly the old version's reviewed content, the old version
        (file + hash) stays completely intact, and every result already run with the old hash still points correctly. Logged
        append-only under the OLD job_id (time, new job_id, the hash of the version being reopened)."""
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "saved":
            flash("Chỉ mở lại được phiên đã lưu.")
            return redirect(url_for("rubric_index"))
        if request.form.get("confirm") != "yes":
            flash("Phải tick xác nhận trước khi mở lại phiên đã lưu.")
            return redirect(url_for("rubric_view", job_id=job_id))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        new_job_id = uuid.uuid4().hex
        new_state = {
            "status": "review_pending", "filename": s.get("filename"), "pdf_path": s.get("pdf_path"),
            "classify": s.get("classify"), "confirmed_stream": s.get("confirmed_stream"),
            "extract_result": json.loads(json.dumps(s["extract_result"])),  # deep copy, khong dung chung tham chieu
            "approved": json.loads(json.dumps(s.get("approved", []))),
            "added": json.loads(json.dumps(s.get("added", []))),
            "role_detail": s.get("role_detail"), "rubric_cham_pages": s.get("rubric_cham_pages"),
            "guidance_pages": s.get("guidance_pages"), "reviewer": reviewer,
            "review_started_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "reopened_from_job_id": job_id, "reopened_from_hash": s.get("rubric_hash"),
        }
        with _LOCK:
            JOBS[new_job_id] = new_state
        _save(upload_folder, new_job_id)
        rrl.append("reopen_rubric", job_id, reviewer, detail={"new_job_id": new_job_id,
                                                               "reopened_rubric_hash": s.get("rubric_hash")})
        _update(upload_folder, job_id, reopened_into_job_id=new_job_id)
        return redirect(url_for("rubric_view", job_id=new_job_id))

    @app.route("/rubric/<job_id>/save", methods=["POST"])
    def rubric_save(job_id):
        s = _load(upload_folder, job_id)
        if s is None or s.get("status") != "review_pending":
            flash("Phiên duyệt không ở trạng thái chờ duyệt — không lưu được.")
            return redirect(url_for("rubric_index"))
        reviewer = request.form.get("reviewer", s.get("reviewer", ""))
        final_criteria = _final_criteria(s)
        if not final_criteria:
            flash("Chưa duyệt (chấp nhận/sửa/thêm) tiêu chí nào — không lưu rubric rỗng.")
            return redirect(url_for("rubric_view", job_id=job_id))
        try:
            rub = ra.assemble_rubric(name=f"Rubric người dùng tải lên — {s['filename']}", stream=s["confirmed_stream"],
                                     source_filename=s["filename"], approved_criteria=final_criteria)
            if s.get("reopened_from_hash"):
                # "Reopen a saved session": saving AGAIN creates a NEW FILE (this job_id is the NEW job_id, entirely different
                # from the old one -- see rubric_reopen()) -- NEVER overwrites the old file, only records the origin in the new version's content.
                rub["derived_from_hash"] = s["reopened_from_hash"]
                rub["derived_from_job_id"] = s.get("reopened_from_job_id")
            rub_path = os.path.join(RUBRICS_DIR, f"{job_id}.json")
            # Write a TEMP FILE -> check -> write the log -> atomic rename (os.replace) to the real file. An error at any step
            # -> the temp file is deleted, leaving NO rubric file unrecorded in the log (incident 3f4c10cf: the real file had been
            # written and then the log write crashed). The temp name ends in ".tmp-..." so places listing "*.json" don't see it.
            tmp_path = f"{rub_path}.tmp-{uuid.uuid4().hex[:8]}"
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(rub, f, ensure_ascii=False, indent=2)
                loaded, errs = rl.load_rubric(tmp_path)
                if errs:
                    flash(f"Rubric không hợp lệ, KHÔNG lưu: {errs[:3]}")
                    return redirect(url_for("rubric_view", job_id=job_id))
                # ROUND-TRIP CHECK: re-reads the VERY file just written (the temp file -- the exact bytes that become the real
                # file via os.replace), rebuilds each criterion's content, compares with the review-page state. 1 mismatched field -> NOT recorded.
                diffs = _roundtrip_diffs(final_criteria, loaded)
                if diffs:
                    flash(f"⚠ KIỂM KHỨ HỒI THẤT BẠI — KHÔNG lưu: file rubric dựng lại KHÔNG khớp trang duyệt ở "
                          f"{len(diffs)} chỗ (bản lưu này không được ghi nhận):")
                    for d in diffs[:30]:
                        flash(f"• {d}")
                    if len(diffs) > 30:
                        flash(f"• ... và {len(diffs) - 30} chỗ khác")
                    return redirect(url_for("rubric_view", job_id=job_id))
                rrl.append("save_rubric", job_id, reviewer,
                           detail={"rubric_hash": loaded["content_hash"], "n_criteria": len(loaded["criteria"])})
                os.replace(tmp_path, rub_path)
            finally:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
        except Exception as e:
            flash(f"Lỗi khi lưu rubric, KHÔNG lưu: {e}")
            return redirect(url_for("rubric_view", job_id=job_id))
        _update(upload_folder, job_id, status="saved", rubric_path=rub_path, rubric_hash=loaded["content_hash"],
               finished=datetime.datetime.now().isoformat(timespec="seconds"))
        return redirect(url_for("rubric_view", job_id=job_id))
