# -*- coding: utf-8 -*-
"""
The RUBRIC REVIEW log (round 33 "2A-2", task 4) — APPEND ONLY, NEVER EDITED, exactly like checker/label_store.py
(a `prev` hash chain to detect edits/deletions/insertions outside the tool, see verify_chain()).

Every review action (confirming the stream, accepting/editing/deleting/adding criteria, saving the rubric) writes 1 line.
`eval.rubric_review_stats` (task 6c) reads this file to compute: the number of machine-extracted criteria, the number accepted
as is, edited, deleted, added — per rubric_job_id.
"""
import datetime
import hashlib
import json
import threading
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE_DIR = REPO / "feedback"
LOG = STORE_DIR / "rubric_review_log.jsonl"
ACTIONS = ("confirm_kind", "confirm_stream", "override_stream", "accept", "edit", "delete", "add", "save_rubric",
           "fill_param", "reclassify_unit", "set_reason", "assign_roles", "change_check", "remove_guidance_link",
           "batch_accept_reason", "set_links", "add_question", "edit_question", "delete_question", "reopen_rubric",
           "flag_rubric", "interp_save", "interp_edit")
# interp_save / interp_edit (2C-1): written to a SEPARATE LOG feedback/rubric_interpretation_log.jsonl (the path= parameter),
# NOT into the rubric review log -- rubric_review_stats.py doesn't read that file.
# flag_rubric (2026-10-09h): attaches a FLAG to a SAVED rubric (the rubric file isn't edited) -- e.g. "missing links/reasons/
# questions due to the save bug ... -- not for running". detail: {"rubric_hash", "label", "fixed_in_commit", "do_not_run": bool}.
# NOT a review action: rubric_review_stats.py counts it separately (n_flags), not adding it to n_actions/time marks.
_LOCK = threading.Lock()


def _last_line(path):
    """Returns the last line INTACT (for hashing `prev`). Reads backwards block by block until the line break BEFORE the last
    line is found -- the old version only read the last 4096 bytes, so a longer line (e.g. set_links to many criteria) was cut
    mid UTF-8 character (UnicodeDecodeError) or, if the cut hit a character boundary, a fragment of the line was hashed by
    mistake, breaking the chain."""
    if not path.is_file():
        return None
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        buf, pos, chunk = b"", end, 4096
        while pos > 0:
            step = min(chunk, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + buf
            if buf.rstrip(b"\r\n").count(b"\n") >= 1:
                break
    lines = buf.splitlines()
    return lines[-1].decode("utf-8") if lines else None


def append(action, rubric_job_id, reviewer, detail=None, auto_approved=False, path=None):
    """Writes 1 review log line. `auto_approved` (round 33, task 6b): ONLY True in mechanism tests (its own flag, NEVER
    settable from the UI — see rubric_web.py, which has no path setting this value from a request)."""
    if action not in ACTIONS:
        raise ValueError(f"action không hợp lệ: {action!r}")
    path = Path(path) if path else LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "action": action, "rubric_job_id": rubric_job_id,
           "reviewer": (reviewer or "").strip()[:60] or "không_rõ", "detail": detail or {}, "auto_approved": bool(auto_approved)}
    with _LOCK:
        last = _last_line(path)
        rec["id"] = uuid.uuid4().hex[:12]
        rec["prev"] = hashlib.sha256(last.encode("utf-8")).hexdigest()[:16] if last else "GENESIS"
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def verify_chain(path=None):
    path = Path(path) if path else LOG
    if not path.is_file():
        return []
    errs, prev = [], "GENESIS"
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, l in enumerate(lines):
        r = json.loads(l)
        if r.get("prev") != prev:
            errs.append(f"dòng {i + 1}: prev không khớp (file bị sửa/xóa/chèn)")
        prev = hashlib.sha256(l.encode("utf-8")).hexdigest()[:16]
    return errs


def flagged_rubrics(path=None):
    """-> {rubric_hash: the detail of the LATEST flag_rubric line for that hash} -- read from the append-only log (the single
    source of truth for flags; saved rubric files are NOT edited)."""
    out = {}
    for r in read_all(path):
        if r.get("action") == "flag_rubric" and (r.get("detail") or {}).get("rubric_hash"):
            out[r["detail"]["rubric_hash"]] = dict(r["detail"], ts=r.get("ts"), rubric_job_id=r.get("rubric_job_id"))
    return out


def read_all(path=None):
    path = Path(path) if path else LOG
    if not path.is_file():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
