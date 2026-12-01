# -*- coding: utf-8 -*-
"""Tests checker/rubric_review_log.py: a log line LONGER than 4096 bytes (e.g. set_links to 76 QĐ 2020 criteria,
~13 KB, with multi-byte Vietnamese text) must not corrupt the next write, and the `prev` hash chain must hash the
WHOLE line.
    python eval/test_rubric_review_log.py
"""
import hashlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import rubric_review_log as rrl  # noqa: E402


def main():
    path = Path(tempfile.mktemp(suffix=".jsonl"))
    rrl.append("confirm_stream", "jobL", "gv", detail={}, path=path)
    # ~200 links, every name with Vietnamese diacritics -> a line > 4096 bytes, the 4096 boundary lands mid multi-byte character
    links = [{"rubric_hash": "qd2020-system-standard", "rubric_name": "QĐ 2020 (rubric chuẩn của hệ thống, không qua duyệt)",
              "id": f"TIÊU-CHÍ-{i:03d}", "sub": None} for i in range(200)]
    rrl.append("set_links", "jobL", "gv", detail={"criterion_key": "k", "linked_criteria": links}, path=path)
    raw = path.read_bytes().splitlines()
    assert len(raw[-1]) > 3 * 4096, len(raw[-1])
    for pad in range(0, 8):  # shift the read-block boundary across several different byte positions
        assert rrl._last_line(path) == raw[-1].decode("utf-8")
        rec = rrl.append("save_rubric", "jobL", "gv", detail={"rubric_hash": "x", "pad": "đ" * pad}, path=path)
        assert rec["prev"] == hashlib.sha256(raw[-1]).hexdigest()[:16], rec
        raw = path.read_bytes().splitlines()
    assert rrl.verify_chain(path) == [], rrl.verify_chain(path)
    # The file has just 1 long line, with no line before it
    p1 = Path(tempfile.mktemp(suffix=".jsonl"))
    rrl.append("set_links", "jobM", "gv", detail={"linked_criteria": links}, path=p1)
    rrl.append("save_rubric", "jobM", "gv", detail={}, path=p1)
    assert rrl.verify_chain(p1) == []
    print("test_rubric_review_log: pass")


if __name__ == "__main__":
    main()
