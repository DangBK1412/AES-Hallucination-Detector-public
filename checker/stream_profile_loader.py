# -*- coding: utf-8 -*-
"""Loads stream profiles (round 33, task 3) — `checker/stream_profiles/*.json`. Each profile DESCRIBES an assessment stream (name,
how the structure is split, citation style, content-question templates) and POINTS to the real rubric (`rubric_path`) — a profile
is NOT a rubric.

CHOOSING THE STREAM (not wired into the UI yet — the functions below are pure-Python infrastructure):
  - An essay in the dataset: by `eval_stream` in `eval/corpus_doc_type.json` (see `checker/doc_type.py`).
  - A newly uploaded essay: the user chooses on the upload page (UI NOT built yet — round 33's scope is "skeleton only").
    The `checker/doc_type_detect.py` result is only a SUGGESTION, it doesn't switch the stream by itself.
"""
import json
from pathlib import Path

PROFILES_DIR = Path(__file__).resolve().parent / "stream_profiles"

NAME_TO_FILE = {
    "khóa luận/đồ án tốt nghiệp (QĐ 2020)": "qd2020_khoaluan.json",
    "báo cáo/đồ án môn học": "course_report.json",
    "paper CNTT": "paper_cntt.json",
}


def list_profiles():
    """-> {stream name: profile dict} for all 3 profiles."""
    out = {}
    for name, fname in NAME_TO_FILE.items():
        d = json.loads((PROFILES_DIR / fname).read_text(encoding="utf-8"))
        d.pop("_readme", None)
        out[name] = d
    return out


def load_profile(stream_name):
    """-> the profile dict of ONE stream by name (matching `eval_stream`/`doc_type.STREAM_*`), or None for an unknown name — NO guessing."""
    fname = NAME_TO_FILE.get(stream_name)
    if fname is None:
        return None
    d = json.loads((PROFILES_DIR / fname).read_text(encoding="utf-8"))
    d.pop("_readme", None)
    return d


def rubric_path_for_stream(stream_name):
    """-> the stream's rubric path (str), or None for an unknown name."""
    p = load_profile(stream_name)
    return p["rubric_path"] if p else None


def allowed_functions_for_stream(stream_name):
    """-> the set of 'tất định' function names this stream profile uses (round 33 '2A-2', task 3: limiting the LLM catalogue
    'within the chosen stream profile'), or None for an unknown name."""
    import json
    from pathlib import Path
    path = rubric_path_for_stream(stream_name)
    if path is None:
        return None
    rub = json.loads((Path(__file__).resolve().parent.parent / path).read_text(encoding="utf-8"))
    return {c["check"]["function"] for c in rub["criteria"] if c["kind"] == "tất định"}
