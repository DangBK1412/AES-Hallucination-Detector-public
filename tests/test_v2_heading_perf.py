# -*- coding: utf-8 -*-
"""3A-7 (v2) fix 3b — the reference-heading search stays fast on long whitespace runs, and runs once per text.
Self-authored text, offline.
    python tests/run_all.py tests/test_v2_heading_perf.py
  a. texts with whitespace runs of 1000+ characters (spaces, tabs and line breaks mixed, also next to «#», «**», numbers
     and heading-like words) -> one REFERENCES_HEADER_PATTERN search takes < 1 s, with and without a real heading
  b. the heading is still found on its own line after such runs; a heading split by a line break is not one
  c. find_context_sentence for many entries of the same text searches the heading ONCE (cached), with the same result as
     an uncached search
"""
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import citation_extractor as ce  # noqa: E402

LIMIT_S = 1.0
RUNS = [" " * 1200, "\n" * 1200, (" \t\n" * 400), ("  \n\n " * 250), "\r\n" * 600]
NEAR = ["", "#", "## **", "6.", "Chương 6.", "References to", "tài liệu", "**_", "VI ."]


def _timed_search(text):
    t = time.perf_counter()
    m = ce.REFERENCES_HEADER_PATTERN.search(ce._clean_markdown_noise(text))
    return time.perf_counter() - t, m


def test_a_long_whitespace_runs():
    worst = 0.0
    for run in RUNS:
        for near in NEAR:
            for text in (f"Body text {near}{run}{near} more body.", f"{near}{run}x" * 3,
                         f"Intro.\n{run}## {near}{run}\n\n## References\n\n[1] A. Doe, \"Example,\" 2020."):
                dt, _m = _timed_search(text)
                worst = max(worst, dt)
                assert dt < LIMIT_S, (repr(near), len(run), dt)
    print(f"a. whitespace runs of 1000+ characters: slowest search {worst * 1000:.1f} ms (< {LIMIT_S:.0f} s) -- pass")


def test_b_still_whole_line():
    run = " \t\n" * 400
    _dt, m = _timed_search(f"Body.{run}\n## **6. Tài liệu tham khảo**\n\n[1] A. Doe, \"Example,\" 2020.")
    assert m and m.group(1).lower() == "tài liệu tham khảo" and "\n" not in m.group(0), m
    _dt, m = _timed_search("Body.\n## Tài liệu\ntham khảo\n\n[1] x")
    assert m is None, m
    print("b. heading still found on its own line after long runs; split over two lines -> not a heading -- pass")


def test_c_searched_once_per_text():
    names = [f"Ex{a}{b}son" for a in "abcde" for b in "abcdefgh"]            # 40 distinct self-made surnames
    body = "Mở đầu. " + " ".join(f"Mẫu số {i} được nêu ({n}, 2020)." for i, n in enumerate(names)) + \
        "\n\n## References\n\n"
    refs = [{"raw": f"{n}, A. (2020). Example title {i}. Example J.", "id": None, "year": "2020"}
            for i, n in enumerate(names)]
    text = body + "\n\n".join(r["raw"] for r in refs)
    ce._reference_heading.cache_clear()
    calls = []
    orig = ce._clean_markdown_noise
    ce._clean_markdown_noise = lambda t: calls.append(1) or orig(t)
    try:
        got = [ce.find_context_sentence(text, r) for r in refs]
    finally:
        ce._clean_markdown_noise = orig
    assert len(calls) == 1, len(calls)
    cleaned = orig(text)
    m = ce.REFERENCES_HEADER_PATTERN.search(cleaned)
    assert ce._reference_heading(text) == (cleaned, ce._reference_heading(text)[1])
    assert ce._reference_heading(text)[1].span() == m.span()
    assert all(g and n in g for n, g in zip(names, got)), got[:3]
    print("c. 40 entries of one text -> the heading searched once; same match as an uncached search -- pass")


if __name__ == "__main__":
    test_a_long_whitespace_runs()
    test_b_still_whole_line()
    test_c_searched_once_per_text()
    print("ALL PASS")
