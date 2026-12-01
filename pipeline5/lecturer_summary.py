"""Lecturer-mode summary data + CLI printer -- moved verbatim out of
run_pipeline_5.py (pure file-split, no logic changes).

=====================================================================
LECTURER EVALUATION MODE  --  Step 1 (only RE-PRESENTS the existing
categories; NO new categories, NO changes to the detailed mode).

Audience: the INSTRUCTOR grading -- who needs to assess the level of ACADEMIC
SERIOUSNESS, not "how to fix each sentence". Grouped by IMPACT ON THE
ASSESSMENT (not by technical category), merging "writing habit" claims
by CHAPTER instead of listing each sentence.

Steps 2-4 (factual_error / contradicted_by_evidence / unverified_own_
requirement) aren't implemented yet -- the corresponding sections here only print the note
"not enabled".
=====================================================================
"""

import os
import re
from collections import Counter

_LEC_TIER1_TYPES = ["factual_error", "contradicted_by_evidence"]        # Buoc 2-3
_LEC_TIER2_TYPES = ["overgeneralization", "opinion_attribution",
                    "unattributed_quality_claim", "self_assessment",
                    "unverified_statistic"]
_LEC_TIER3_TYPES = ["factual_definition", "design_specification"]

_LEC_TIER2_LABEL = {
    "vi": {
        "overgeneralization": "Khẳng định tuyệt đối / so sánh công nghệ không có benchmark",
        "opinion_attribution": "Ý kiến gán cho một chủ thể nhưng không dẫn nguồn",
        "unattributed_quality_claim": "Khẳng định chất lượng công nghệ, không dẫn chứng",
        "self_assessment": "Nhóm tác giả tự đánh giá sản phẩm của mình",
        "unverified_statistic": "Số liệu / tỷ lệ cụ thể nhưng không dẫn nguồn",
    },
    "en": {
        "overgeneralization": "Absolute claims / technology comparisons with no benchmark",
        "opinion_attribution": "Opinions attributed to a group but left unsourced",
        "unattributed_quality_claim": "Bare quality claims about third-party technology",
        "self_assessment": "Authors evaluating their own product",
        "unverified_statistic": "Specific numbers / rates with no source",
    },
}
_LEC_TIER3_LABEL = {
    "vi": {
        "factual_definition": "Định nghĩa / mô tả kỹ thuật thiếu trích dẫn",
        "design_specification": "Mô tả thiết kế / hành vi hệ thống đang xây",
    },
    "en": {
        "factual_definition": "Technical definitions / descriptions missing a citation",
        "design_specification": "Descriptions of the system being built",
    },
}

_ROMAN_NUM = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6,
              "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _chapter_key(section_title: str) -> tuple[int, str]:
    """(chapter number for sorting, display label) inferred from the section_title prefix:
    '2.1.3. How MERN works' -> (2, 'Chương 2'). Unnumbered sections (bullet
    '• Flexible', 'English'...) -> (99, 'Mục không đánh số')."""
    t = (section_title or "").strip()
    m = re.match(r"^\s*(\d+)\s*[.\)]", t)
    if m:
        n = int(m.group(1))
        return (n, f"Chương {n}")
    m = re.match(r"^\s*(?:chapter|chương)\s+([ivx]+|\d+)\b", t, re.I)
    if m:
        tok = m.group(1).lower()
        n = int(tok) if tok.isdigit() else _ROMAN_NUM.get(tok, 98)
        return (n, f"Chương {n}")
    return (99, "Mục không đánh số")


def _build_chapter_of(ordered_titles: list[str]) -> dict[str, tuple[int, str]]:
    """Tweak 1: assigns EVERY section (including unnumbered subsections like '• Flexible',
    'English') to the right PARENT CHAPTER -- walks the content sections in DOCUMENT
    ORDER, and a section that can't infer its own chapter number inherits the chapter of the nearest
    numbered section before it."""
    out: dict[str, tuple[int, str]] = {}
    cur = (99, "Mục không đánh số")
    for title in ordered_titles or []:
        key = _chapter_key(title)
        if key[0] < 90:                     # title tu no da co so chuong
            cur = key
        out[title] = cur
    return out


def _lec_pick_examples(claims: list[dict], chapter_fn, limit: int = 3) -> list[dict]:
    """The 2-4 most representative examples for 1 group: preferring high confidence, and SPREAD
    EVENLY across chapters (not 3 sentences from the same chapter).

    Sorted by (confidence, claim, section_title) -- NOT just -confidence
    -- so the RESULT IS STABLE when claims tie on confidence: the order of the input `claims`
    depends on ThreadPoolExecutor's completion order (unpredictable,
    changing between runs whether or not the cache hits 100%), so
    sorting by -confidence alone (Python's stable sort -> keeps the input order
    for equal values) could change the chosen examples between 2 runs
    on the SAME set of claims. claim/section_title are added as secondary keys for a
    deterministic tie-break, independent of thread completion order."""
    ordered = sorted(
        claims,
        key=lambda c: (-c.get("confidence", 0), c.get("claim", ""), c.get("section_title", "")),
    )
    picked, seen_ch = [], set()
    for c in ordered:
        ch = chapter_fn(c["section_title"])[1]
        if ch not in seen_ch:
            picked.append(c)
            seen_ch.add(ch)
        if len(picked) >= limit:
            break
    for c in ordered:                       # if still short, fill up by confidence
        if len(picked) >= limit:
            break
        if c not in picked:
            picked.append(c)
    return picked


def build_lecturer_summary_data(result: dict) -> dict:
    """Computes the DATA STRUCTURE for lecturer mode (tier 1/2/3, distribution by
    chapter, statistics) -- SHARED by the CLI (_print_lecturer_summary) and the web
    (app.py stores it in AUDIT_JOBS[...]['lecturer']). Returns a JSON-
    serializable, BILINGUAL dict (both claim/claim_vi, label_en/label_vi...) so the
    frontend toggles EN/VI without calling the server again -- like the existing
    by_severity mechanism. Prints NOTHING."""
    claims = result.get("claims", [])
    n_cand = result.get("n_candidates", len(claims))
    n_kept = len(claims)
    n_excluded = result.get("severity_counts", {}).get("excluded", max(0, n_cand - n_kept))

    # Tweak 1: map moi section (ke ca bullet '• Flexible') -> chuong cha.
    chapter_of = _build_chapter_of(result.get("content_sections_ordered", []))

    def _ch(section_title: str) -> tuple[int, str]:
        return chapter_of.get(section_title) or _chapter_key(section_title)

    by_type: dict[str, list[dict]] = {}
    for c in claims:
        by_type.setdefault(c.get("claim_type", "?"), []).append(c)

    tier1 = [c for c in claims if c.get("claim_type") in _LEC_TIER1_TYPES]
    tier2 = [c for c in claims if c.get("claim_type") in _LEC_TIER2_TYPES
             or c.get("claim_type") not in _LEC_TIER1_TYPES + _LEC_TIER3_TYPES]
    tier3 = [c for c in claims if c.get("claim_type") in _LEC_TIER3_TYPES]

    tier1_items = [{
        "claim": c["claim"], "claim_vi": c.get("claim_vi", c["claim"]),
        "reason": c["reason"], "reason_vi": c.get("reason_vi", c["reason"]),
        "section_title": c["section_title"], "claim_type": c.get("claim_type", "?"),
        "confidence_note": c.get("confidence_note", ""),
        "review_flag": bool(c.get("review_flag")), "review_reason": c.get("review_reason", ""),
    } for c in tier1]

    tier2_groups = []
    for ct in _LEC_TIER2_TYPES:
        group = by_type.get(ct, [])
        if not group:
            continue
        ch_counts = Counter(_ch(c["section_title"])[1] for c in group)
        clustered = [{"chapter": ch, "count": n} for ch, n in
                     sorted(ch_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        examples = [{"claim": c["claim"], "claim_vi": c.get("claim_vi", c["claim"]),
                     "section_title": c["section_title"]}
                    for c in _lec_pick_examples(group, _ch)]
        tier2_groups.append({
            "claim_type": ct, "label_vi": _LEC_TIER2_LABEL["vi"][ct],
            "label_en": _LEC_TIER2_LABEL["en"][ct], "count": len(group),
            "clustered": clustered, "examples": examples,
        })

    tier3_counts = [{
        "claim_type": ct, "label_vi": _LEC_TIER3_LABEL["vi"][ct],
        "label_en": _LEC_TIER3_LABEL["en"][ct], "count": len(by_type.get(ct, [])),
    } for ct in _LEC_TIER3_TYPES]

    n_notable = len(tier1) + len(tier2)

    per_ch_total = Counter(_ch(c["section_title"]) for c in claims)
    per_ch_notable = Counter(_ch(c["section_title"]) for c in (tier1 + tier2))
    chapter_rows = []
    for key in sorted(per_ch_total, key=lambda k: k[0]):
        total = per_ch_total[key]
        notable = per_ch_notable.get(key, 0)
        pct = (100 * notable / total) if total else 0
        chapter_rows.append({"chapter": key[1], "notable": notable, "total": total,
                             "pct": round(pct, 1)})

    _MIN_N = 10
    ranked = [r for r in chapter_rows if r["total"] >= _MIN_N]
    observation = None
    if len(ranked) >= 2:
        observation = {"hi": max(ranked, key=lambda r: r["pct"]),
                       "lo": min(ranked, key=lambda r: r["pct"])}

    return {
        "n_candidates": n_cand, "n_kept": n_kept, "n_excluded": n_excluded,
        "n_chunks": result.get("n_chunks", 0),
        "tier1": tier1_items,
        "tier2_groups": tier2_groups,
        "tier3_counts": tier3_counts,
        "n_notable": n_notable, "n_low": len(tier3),
        "chapter_distribution": chapter_rows,
        "chapter_observation": observation,
        "min_n_for_ranking": _MIN_N,
        "check_factual_errors": bool(result.get("check_factual_errors")),
        "check_contradictions": bool(result.get("check_contradictions")),
        "n_factual_errors": result.get("n_factual_errors", 0),
        "n_contradictions": result.get("n_contradictions", 0),
        "elapsed_seconds": result.get("elapsed_seconds", 0),
        "stage_times": result.get("stage_times", {}),
    }


def _print_lecturer_summary(result: dict, lang: str = "vi",
                            json_path: str = "", backend: str = "openai") -> None:
    """Step 1: prints the SUMMARY for the instructor -- the text is generated from
    build_lecturer_summary_data() (shared with the web, see app.py)."""
    vi = lang != "en"
    data = build_lecturer_summary_data(result)

    def _lbl(g):
        return g["label_vi"] if vi else g["label_en"]

    W = 70
    print("\n" + "=" * W)
    print("TÓM TẮT ĐÁNH GIÁ ĐỘ TIN CẬY HỌC THUẬT" if vi
          else "ACADEMIC-RELIABILITY EVALUATION SUMMARY")
    print("(chế độ giảng viên - chỉ trình bày dữ kiện, KHÔNG tính điểm/xếp loại)" if vi
          else "(lecturer mode - analysis only, NO score or grade is computed)")
    print("=" * W)
    if json_path:
        print(("Tài liệu: " if vi else "Document: ") + os.path.basename(json_path))
    print((f"Đã audit: {data['n_candidates']} câu ứng viên trên {data['n_chunks']} đoạn văn"
           if vi else
           f"Audited: {data['n_candidates']} candidate claims across {data['n_chunks']} chunks"))

    # ---- ① HIGH SEVERITY -----------------------------------
    print("\n" + "-" * W)
    print("① MỨC ĐỘ NGHIÊM TRỌNG CAO - ảnh hưởng đến tính trung thực của luận văn" if vi
          else "① HIGH SEVERITY - affects the thesis's academic honesty")
    print("-" * W)
    if data["tier1"]:
        for c in data["tier1"]:
            claim_txt = c["claim_vi"] if vi else c["claim"]
            reason_txt = c["reason_vi"] if vi else c["reason"]
            cn = c["confidence_note"]
            rmark = " [R]" if c["review_flag"] else ""
            print(f'  • "{claim_txt}"  [{c["section_title"]}]'
                  + (f"  ({cn})" if cn else "") + rmark)
            print(f'      → {reason_txt}')
            if c["review_flag"]:
                print(f'      ⚠ {"Rà lại" if vi else "Review"}: {c["review_reason"]}')
    else:
        print(("  (Hai kiểm tra 'nội dung sai về kỹ thuật' (factual_error) và 'mâu "
               "thuẫn với số liệu trong chính tài liệu' (contradicted_by_evidence) "
               "ĐÃ CHẠY trên toàn văn bản - không phát hiện trường hợp nào.)") if vi
              else ("  (Both the 'technical factual_error' and 'contradicted_by_evidence' "
                    "checks RAN over the whole document - none found.)"))

    # ---- ② MEDIUM SEVERITY -----------------------------------------
    print("\n" + "-" * W)
    print("② MỨC ĐỘ TRUNG BÌNH - thói quen viết học thuật cần lưu ý" if vi
          else "② MEDIUM - academic-writing habits worth noting")
    print("-" * W)
    if not data["tier2_groups"]:
        print("  (Không có.)" if vi else "  (None.)")
    for g in data["tier2_groups"]:
        ch_str = ", ".join(f"{cl['chapter']} ({cl['count']})" for cl in g["clustered"])
        print(f"\n  ▸ {_lbl(g)}: {g['count']} " + ("câu" if vi else "claims")
              + f"  [{g['claim_type']}]")
        print(("     Tập trung ở: " if vi else "     Clustered in: ") + ch_str)
        print("     Ví dụ tiêu biểu:" if vi else "     Representative examples:")
        for ex in g["examples"]:
            claim_txt = ex["claim_vi"] if vi else ex["claim"]
            print(f'       - "{claim_txt}"  [{ex["section_title"]}]')

    print(("\n  ▸ Yêu cầu phi chức năng không có test case tương ứng "
           "(unverified_own_requirement): không triển khai - chương Testing của "
           "luận văn dạng này thường không có text mô tả test case, chỉ có ảnh "
           "chụp màn hình.") if vi
          else ("\n  ▸ Non-functional requirements with no matching test case "
                "(unverified_own_requirement): not implemented - the Testing "
                "chapter in this kind of thesis usually has no descriptive text "
                "for test cases, only screenshots."))

    # ---- ③ LOW SEVERITY --------------------------------------------------
    print("\n" + "-" * W)
    print("③ MỨC ĐỘ THẤP - không ảnh hưởng đánh giá" if vi
          else "③ LOW - does not affect evaluation")
    print("-" * W)
    for t3 in data["tier3_counts"]:
        print(f"  - {_lbl(t3)} [{t3['claim_type']}]: {t3['count']} "
              + ("câu" if vi else "claims"))
    print(("  Ghi chú: phổ biến trong luận văn sinh viên, không phải vấn đề nghiêm trọng."
           if vi else
           "  Note: common in student theses, not a serious problem."))

    # ---- OVERVIEW STATISTICS -----------------------------------------
    print("\n" + "=" * W)
    print("THỐNG KÊ TỔNG QUAN" if vi else "OVERVIEW STATISTICS")
    print("=" * W)
    _excl_note = (f" ({data['n_excluded']} bị loại là boilerplate)" if vi
                  else f" ({data['n_excluded']} excluded as boilerplate)")
    print((f"- Claim đáng lưu ý (mức cao + trung bình): {data['n_notable']} / {data['n_kept']} "
           f"claim đã giữ{_excl_note}." if vi else
           f"- Notable claims (high + medium): {data['n_notable']} / {data['n_kept']} "
           f"kept{_excl_note}."))
    print(("  (Đây là SỐ TUYỆT ĐỐI trên số claim đã audit - không tính được tổng "
           "số câu của toàn tài liệu nên không quy ra tỷ lệ phần trăm.)") if vi else
          ("  (Absolute count over audited claims - total sentence count for the "
           "whole document is not available, so no percentage is given.)"))
    print((f"- Mức thấp (không nghiêm trọng): {data['n_low']} câu." if vi
           else f"- Low severity (not serious): {data['n_low']} claims."))

    print("\n" + ("- Phân bố theo chương (claim đáng lưu ý / tổng claim audit của chương):"
                  if vi else
                  "- Distribution by chapter (notable / total audited in that chapter):"))
    for row in data["chapter_distribution"]:
        print(f"    {row['chapter']:<24} {row['notable']:>3} / {row['total']:<3}  ({row['pct']:4.0f}%)")

    obs = data["chapter_observation"]
    _MIN_N = data["min_n_for_ranking"]
    if obs:
        hi, lo = obs["hi"], obs["lo"]
        print(("\n  Nhận xét: " if vi else "\n  Observation: ")
              + (f"trong các chương có ≥{_MIN_N} claim, {hi['chapter']} có tỷ lệ claim đáng "
                 f"lưu ý cao nhất ({hi['pct']:.0f}%); {lo['chapter']} thấp nhất ({lo['pct']:.0f}%) - "
                 f"phần này của luận văn đáng tin hơn."
                 if vi else
                 f"among chapters with ≥{_MIN_N} claims, {hi['chapter']} has the highest share "
                 f"of notable claims ({hi['pct']:.0f}%); {lo['chapter']} the lowest ({lo['pct']:.0f}%) "
                 f"- that part reads as more reliable."))
    else:
        print(("\n  Nhận xét: không đủ chương có ≥%d claim để so sánh có ý nghĩa."
               % _MIN_N if vi else
               "\n  Observation: not enough chapters with ≥%d claims for a meaningful "
               "comparison." % _MIN_N))

    # ---- processing time --------------------------------------------------
    st = data["stage_times"]
    print("\n" + ("Thời gian xử lý:" if vi else "Processing time:"))
    _tl = {"parsing": "parse + chunk", "backend_check": "backend check",
           "claim_extraction_and_support_check": "audit chính (LLM/chunk)",
           "contradiction_check": "pass mâu thuẫn (Step 3)"}
    for k, lbl in _tl.items():
        if k in st:
            print(f"    {lbl:<28} {st[k]:>7.1f}s")
    print(f"    {'TỔNG' if vi else 'TOTAL':<28} {data['elapsed_seconds']:>7.1f}s"
          f"   (factual_error={data['n_factual_errors']}, "
          f"contradicted_by_evidence={data['n_contradictions']})")

    # ---- closing note ------------------------------------------------
    cmd = (f"python run_pipeline_5.py {json_path or '<sections.json>'} "
           f"--unsupported-only --backend {backend} --mode detailed")
    print("\n" + ("Ghi chú cuối: danh sách đầy đủ từng câu + đề xuất sửa (cho sinh viên) "
                  "xem ở report chi tiết:" if vi else
                  "Footnote: the full per-sentence list + fix suggestions (for students) "
                  "is in the detailed report:"))
    print("  " + cmd)
    print("=" * W)
