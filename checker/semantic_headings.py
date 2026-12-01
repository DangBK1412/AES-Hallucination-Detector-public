# -*- coding: utf-8 -*-
"""
The semantic layer using SUB-SECTION HEADINGS (deterministic, no model) — the MAIN path for "part X must contain Y" requirements (TRK-005).

The idea (from hand-checking bai_B): chapter I has 1.1 Background, 1.2 Aim and Objective, 1.3 Purpose/Scope, 1.4 Practical
significance — the Introduction's components live in the SUB-SECTION HEADINGS. For each requirement with heading keywords
(eval/semantic_heading_keywords_2026-09-26.json, Vietnamese + English, provenance noted in the file): find a sub-section heading in
the ASSIGNED chapter (sharing semantic_checks.chapters_and_roles) that matches a keyword and has a paragraph ≥ MIN_WORDS.

  - a matching heading + a paragraph ≥ MIN_WORDS  -> PASS (structural evidence: the section exists and isn't empty; its content
                                                    NOT read yet)
  - no matching heading                         -> NOT CHECKABLE. NEVER ✗: the requirement may be in prose; the NLI fallback
                                                    (semantic_checks.py) hasn't been shown to beat the baseline (see
                                                    eval/changes/2026-09-26_semantic-layer.md), so it must NOT be used.
  - no assigned chapter                         -> NOT CHECKABLE
  - the Tóm tắt/Abstract requirement (no sub-headings), SEM-CONC-NOCOMMENT: outside this layer -> NOT CHECKABLE.
"""
import json
import re
import sys
from pathlib import Path

import fitz

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from checker.compliance_checks_v1 import PASS, UNK, _f  # noqa: E402
from checker.semantic_checks import SEM_CLAUSES, SEM_FIXED_UNK, chapters_and_roles  # noqa: E402

KW_PATH = HERE / "semantic_heading_keywords_2026-09-26.json"
PROJECT_MIN_WORDS = 8   # the paragraph right after a sub-section heading needs ≥ 8 words to count as a non-empty section (set by the project)
_NUM_ONLY = re.compile(r"^\s*\d+(?:\s*\.\s*\d+)*\.?\s*$")
_NUM_HEAD = re.compile(r"^\s*\d+(?:\s*\.\s*\d+)+\.?\s*\S")


def load_keywords():
    kw = json.load(open(KW_PATH, encoding="utf-8"))
    return {k: v for k, v in kw.items() if not k.startswith("_")}


def subsections(chapter):
    """[(heading, page, paragraph_word_count)] of the chapter's sub-sections. Word headings split "1.1" and "Background" into 2 lines -> joined."""
    subs, cur = [], None
    prev_was_head = False
    for cat, line, page in chapter["items"]:
        if cat == "heading":
            if prev_was_head and cur is not None and cur["words"] == 0 and _NUM_ONLY.match(cur["title"]):
                cur["title"] = (cur["title"] + " " + line).strip()   # "1.1" + "Background"
            elif prev_was_head and cur is not None and cur["words"] == 0 and _NUM_ONLY.match(line):
                cur["title"] = (cur["title"] + " " + line).strip()
            else:
                cur = {"title": line, "page": page, "words": 0}
                subs.append(cur)
            prev_was_head = True
        else:
            if cur is not None and cat == "body":
                cur["words"] += len(line.split())
            prev_was_head = False
    return [(s["title"], s["page"], s["words"]) for s in subs if _NUM_HEAD.match(s["title"]) or not _NUM_ONLY.match(s["title"])]


def _hit(title, kws):
    t = title.lower()
    return next((k for k in kws if k in t), None)


def check_headings(doc):
    kw = load_keywords()
    chapters, roles = chapters_and_roles(doc)
    subs = {role: [(c["title"], sub) for c in cs for sub in subsections(c)] for role, cs in roles.items()}
    out = []
    for cid, (quote, line, role, claim) in SEM_CLAUSES.items():
        if cid not in kw:
            for sub in (("vi", "en") if role == "abstract" else (None,)):
                out.append(_f(cid, UNK, "Yêu cầu này không có tiêu đề mục con để khớp (Tóm tắt/Abstract là một khối văn xuôi) — không kiểm được bằng tiêu đề.", sub=sub))
            continue
        if role not in roles:
            f = _f(cid, UNK, f"Không có chương được chỉ định ({role}) nên không có tiêu đề để khớp (việc vắng chương đã tính ở STRUCT-01).")
            f["chapter_exists"] = False
            out.append(f)
            continue
        cands = subs.get(role, [])
        found = None
        for k in kw[cid]["vi"] + kw[cid]["en"]:   # in the keyword list's priority order (specific keywords first)
            for ch_title, (title, page, words) in cands:
                if k in title.lower() and words >= PROJECT_MIN_WORDS:
                    found = (title, page, words, k)
                    break
            if found:
                break
        if found:
            f = _f(cid, PASS, f"Có mục '{found[0]}' (tr.{found[1]}, {found[2]} từ) khớp từ khóa '{found[3]}' trong chương được chỉ định — "
                              f"bằng chứng cấu trúc (mục có mặt, không rỗng), chưa đọc nội dung mục.", [found[0]])
            f.update(chapter_exists=True, chapter=" + ".join(c["title"] for c in roles[role]), page=found[1])
            out.append(f)
        else:
            f = _f(cid, UNK, f"Không tiêu đề mục con nào trong chương được chỉ định khớp từ khóa ({len(cands)} mục con xét); yêu cầu có thể nằm trong "
                              f"văn xuôi nên chưa kết luận (không báo ✗ từ việc thiếu tiêu đề).")
            f.update(chapter_exists=True, chapter=" + ".join(c["title"] for c in roles[role]), heading_capable=True)
            out.append(f)
    for cid, (quote, line, why) in SEM_FIXED_UNK.items():
        out.append(_f(cid, UNK, why))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for f in check_headings(fitz.open(sys.argv[1])):
        print(f"[{f['status']:16s}] {f['clause_id']}{'/' + f['sub'] if f.get('sub') else '':6s} {f['message'][:170]}")
