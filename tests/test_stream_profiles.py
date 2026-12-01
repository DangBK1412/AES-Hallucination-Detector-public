# -*- coding: utf-8 -*-
"""Tests the stream profiles (round 33, task 3): all 3 profiles load, rubric_path points at a valid rubric, the names match doc_type.STREAM_*.
    python eval/test_stream_profiles.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import stream_profile_loader as spl  # noqa: E402
from checker import rubric_loader as rl  # noqa: E402
from checker import doc_type as dt  # noqa: E402


def main():
    profiles = spl.list_profiles()
    assert set(profiles) == {dt.STREAM_THESIS, dt.STREAM_COURSE, "paper CNTT"}, profiles.keys()

    for name, p in profiles.items():
        for field in ("name", "structure_split", "citation_style", "rubric_path", "content_question_templates"):
            assert field in p, (name, field)
        assert p["content_question_templates"] == [], "left empty this round (content-question templates not done yet)"
        rubric, errs = rl.load_rubric(ROOT / p["rubric_path"])
        assert not errs, (name, errs)
        print(f"{name}: rubric {p['rubric_path']} -- {len(rubric['criteria'])} criteria, valid")

    qd = spl.load_profile(dt.STREAM_THESIS)
    course = spl.load_profile(dt.STREAM_COURSE)
    paper = spl.load_profile("paper CNTT")
    qd_r, _ = rl.load_rubric(ROOT / qd["rubric_path"])
    course_r, _ = rl.load_rubric(ROOT / course["rubric_path"])
    paper_r, _ = rl.load_rubric(ROOT / paper["rubric_path"])
    assert len(qd_r["criteria"]) == 76, "round 33b: STRUCT13-ABSTRACT-01 split into 4 subs (vi/en/length-vi/length-en)"
    assert len(course_r["criteria"]) == 67, "67/76 (drops the 7 thesis-only criteria + the Vietnamese abstract/length ones)"
    assert len(paper_r["criteria"]) == 76, "paper CNTT keeps all 76 rows but changes their kind, dropping none"
    n_unk = sum(1 for c in paper_r["criteria"] if c["kind"] == "không kiểm được" and c.get("note", "").startswith("chưa hỗ trợ"))
    assert n_unk == 35, n_unk
    assert spl.load_profile("tên luồng không tồn tại") is None, "an unknown name must return None, never guess"

    print("test_stream_profiles: pass")


if __name__ == "__main__":
    main()
