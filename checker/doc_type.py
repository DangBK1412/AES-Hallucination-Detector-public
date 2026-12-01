# -*- coding: utf-8 -*-
"""
Looks up the MAIN DOCUMENT metadata for an item in the corpus (round 31, revised in round 33 — split doc_type/eval_stream). Data lives in
`eval/corpus_doc_type.json`, NOT a label store.

TWO DIFFERENT FIELDS (round 33, task 0d):
  doc_type    = the ACTUAL document type (confirmed from the cover page/user) — not used for scope warnings.
  eval_stream = the REGULATORY stream used for evaluation — decided by a human, used for scope warnings (Task 0g: warn based on eval_stream,
                NOT doc_type — e.g. baocao2 has doc_type='dự án CNTT' but eval_stream='khóa luận/đồ án tốt nghiệp (QĐ 2020)'
                per the user's decision, so it should NOT be warned about)."""
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parent / "corpus_doc_type.json"
STREAM_THESIS = "khóa luận/đồ án tốt nghiệp (QĐ 2020)"
STREAM_COURSE = "báo cáo/đồ án môn học"


def registry():
    if not _PATH.is_file():
        return {}
    d = json.loads(_PATH.read_text(encoding="utf-8"))
    d.pop("_readme", None)
    return d


def lookup(pdf_hash):
    """-> dict (doc_type, doc_type_source, eval_stream, eval_stream_source, cover_evidence, name) or None."""
    return registry().get(pdf_hash)


def eval_stream_of(pdf_hash):
    r = lookup(pdf_hash)
    return r.get("eval_stream") if r else None


def is_thesis_stream(pdf_hash):
    """True if eval_stream has been DETERMINED to be the thesis QĐ 2020 stream; False if determined to be a different stream;
    None if not yet in the registry (no guessing)."""
    s = eval_stream_of(pdf_hash)
    if s is None:
        return None
    return s == STREAM_THESIS
