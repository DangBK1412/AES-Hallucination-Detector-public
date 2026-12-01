# -*- coding: utf-8 -*-
"""
User feedback store (the "True/False/Not sure" button on the content lane, "Report an error" on the compliance
lane of the /review page).

DATA POLICY (decided by the project owner, 2026-09-25): a thesis is a student's unpublished work -- the FULL TEXT is
NEVER stored. Each record ONLY contains: a hash of the file (sha256 truncated to 16 chars, no filename), a hash of
the finding, the EXACT related sentence (truncated to <= 400 chars), the clause/type code, the label, a note
(<= 500 chars), the confirming reviewer (identified), a timestamp, the tool version.
STORED SEPARATELY: this is identified user opinion, NOT mixed into the original manual-label set
(eval/pipeline5_manual_accuracy_labels_*.json) until reviewed.
File: feedback/feedback_log.jsonl (append-only, existing records are never edited).
"""
import datetime
import hashlib
import json
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE_DIR = REPO / "feedback"
LOG = STORE_DIR / "feedback_log.jsonl"
MAX_SENTENCE, MAX_NOTE, MAX_NAME = 400, 500, 60
CONTENT_VERDICTS = {"đúng", "sai", "không chắc"}
_LOCK = threading.Lock()


def report_key(pdf_path):
    h = hashlib.sha256()
    with open(pdf_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def finding_key(lane, ident, sentence):
    return hashlib.sha256(f"{lane}|{ident}|{sentence}".encode("utf-8")).hexdigest()[:16]


def registry_version():
    p = REPO / "checker" / "compliance_registry_2026-09-23.json"
    return hashlib.sha256(p.read_bytes()).hexdigest()[:8]


def record(lane, rep_key, reviewer, ident, sentence, verdict, note="", extra=None, path=None):
    """lane: 'content' | 'compliance'. ident: claim type (content) or clause_id (compliance). Returns the written record."""
    reviewer = (reviewer or "").strip()[:MAX_NAME]
    if not reviewer:
        raise ValueError("cần tên người xác nhận (ý kiến phải có danh tính)")
    if lane == "content" and verdict not in CONTENT_VERDICTS:
        raise ValueError(f"nhãn không hợp lệ: {verdict!r}")
    sentence = (sentence or "").strip()[:MAX_SENTENCE]
    rec = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "lane": lane, "report_key": rep_key,
           "finding_key": finding_key(lane, ident, sentence), "ident": ident, "sentence": sentence, "verdict": verdict,
           "note": (note or "").strip()[:MAX_NOTE], "reviewer": reviewer, "tool_version": {"registry": registry_version()}}
    if extra:
        rec["extra"] = {k: str(v)[:120] for k, v in extra.items()}
    log = Path(path) if path else LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec
