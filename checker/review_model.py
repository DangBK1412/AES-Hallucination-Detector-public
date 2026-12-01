# -*- coding: utf-8 -*-
"""
Display model for the MERGED-TWO-SOURCES page (/review): the COMPLIANCE lane (deterministic,
checker/compliance_report.build_view) + the CONTENT lane (pipeline5). ONE SINGLE PLACE defines how grouping/
ordering/confidence work; the web page and tests both reuse it.

Principles (approved spec, eval/merge_two_sources_proposal_2026-09-25.md):
  - the two lanes stay separated by source, NEVER added into one number, NO total score;
  - three confidence badges: DETERMINED (deterministic compliance) / ESTIMATED (content) / CANNOT BE CHECKED;
  - precision is displayed PER TYPE (with n and a 95% Wilson confidence interval), NOT attached as a probability
    to individual rows;
  - the content lane is collapsed by type by default; each type shows the TOTAL count and a "show N more" (so you
    never see 10 of 125 without knowing 115 remain);
  - the semantic layer (NLI/heading) is NOT present here (the project owner's decision).
"""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATS_PATH = HERE / "pipeline5_manual_accuracy_labels_2026-09-23.json"
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
SEVERITY_VI = {"high": "cao", "medium": "trung bình", "low": "thấp"}
PER_TYPE_SHOWN = 10          # number of rows shown by default for each type; the rest is behind the "show N more" button
MIN_N_FOR_PLAIN_PERCENT = 20  # n < 20: the number is still shown but tagged "few samples — a very rough estimate"

BADGES = {
    "xac_dinh": ("Xác định", "kết quả tất định của module tuân thủ, truy được về câu của quy định"),
    "uoc_luong": ("Ước lượng", "phát hiện nội dung do mô hình sinh, CHƯA xác nhận; chưa có số đo độ chính xác đã xác nhận"),
    "chua_kiem_duoc": ("Chưa kiểm được", "có áp dụng nhưng công cụ không xác định nổi"),
}
TYPE_VI = {
    "factual_error": "Sai sự thật (gán nhầm đặc điểm công nghệ)", "contradicted_by_evidence": "Mâu thuẫn với bằng chứng trong bài",
    "factual_definition": "Định nghĩa/sự thật cần nguồn", "overgeneralization": "Khái quát hóa quá mức",
    "unverified_statistic": "Số liệu chưa có nguồn", "self_assessment": "Tự đánh giá chưa kiểm chứng",
    "opinion_attribution": "Ý kiến/quan điểm chưa dẫn nguồn", "unattributed_quality_claim": "Khẳng định chất lượng chưa dẫn nguồn",
    "design_specification": "Đặc tả thiết kế",
}
TYPE_ORDER = list(TYPE_VI)


# 2026-10-17 (BUG FIX, eval/changes/2026-10-17_agent_labels_pipeline5.md): the 95 labels in STATS_PATH were most
# likely written by an AGENT (no entered-by field; the verdict is hardcoded in
# eval/build_pipeline5_manual_labels.py), predating the entered_by rule -- they must NOT be displayed as "manual-
# label accuracy". Disabled by default: content_view() does not load these numbers, the UI hides the per-type
# accuracy row and does not sort types by them. The label file is KEPT UNCHANGED.
TYPE_STATS_ENABLED = False


def load_type_stats(path=STATS_PATH, force=False):
    """{type: {n, correct, precision, ci}} from the n=95 label file. OFF by default (TYPE_STATS_ENABLED=False) ->
    {} unless force=True."""
    if not (TYPE_STATS_ENABLED or force):
        return {}
    d = json.load(open(path, encoding="utf-8"))
    return {k: {"n": v["n"], "correct": v["correct"], "precision": v["precision"], "ci": v["wilson_95ci"]} for k, v in d["category_stats"].items()}


def precision_text(stat):
    """The confidence text PER TYPE. stat=None -> '' (the UI hides this row — 2026-10-17: no confirmed manual-label
    measurement exists yet)."""
    if not stat:
        return ""
    pct = round(100 * stat["precision"])
    lo, hi = round(100 * stat["ci"][0]), round(100 * stat["ci"][1])
    s = f"Loại này đúng khoảng {pct}% ({stat['correct']}/{stat['n']} mẫu nhãn tay; khoảng tin cậy 95%: {lo}–{hi}%)"
    if stat["n"] < MIN_N_FOR_PLAIN_PERCENT:
        s += f" — ít mẫu (n={stat['n']}), ước lượng rất thô"
    return s


def no_action_types():
    """Types that pipeline5 (ACTION_BY_TYPE) assigns 'no_action_needed' -> not an issue, not in the main list."""
    try:
        from pipeline5.taxonomy import ACTION_BY_TYPE
        return {t for t, a in ACTION_BY_TYPE.items() if a == "no_action_needed"}
    except Exception:
        return {"design_specification"}


def _group_key(t, section, page):
    return hashlib.sha256(f"{t}|{section}|{page}".encode("utf-8")).hexdigest()[:12]


LOW_PRIORITY_TYPE = "uu_tien_thap"   # 2D-4: the low-priority sentence block (downgrade-priority mode)


def content_view(audit, stats=None, per_type=PER_TYPE_SHOWN):
    """audit: a dict with 'by_severity' {high|medium|low: [claim...]} (the AUDIT_JOBS format; each claim may carry
    page/para from checker.evidence).
    Returns the content-lane model:
      main  = the types that NEED ACTION, each type containing GROUPS (same type + same section + same page merged
              into ONE row with a count);
      noted = the 'no_action_needed' types (Noted, no fix needed) — excluded from the main issue list;
      counts: before/after merging. Types are sorted by descending precision (unmeasured types go last)."""
    stats = stats if stats is not None else load_type_stats()
    skip = no_action_types()
    by_type = {}
    for sev in ("high", "medium", "low"):
        for c in (audit.get("by_severity") or {}).get(sev, []):
            it = dict(c, severity=sev, severity_vi=SEVERITY_VI[sev])
            by_type.setdefault(c.get("claim_type", "khác"), []).append(it)

    def build(t, items):
        items.sort(key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), -(x.get("confidence") or 0) if isinstance(x.get("confidence"), (int, float)) else 0))
        groups = {}
        for it in items:
            k = (it.get("section_title") or "", it.get("page"))
            g = groups.setdefault(k, {"key": _group_key(t, *k), "section": k[0], "page": k[1], "claims": [], "para": None})
            g["claims"].append(it)
            if g["para"] is None and it.get("para"):
                g["para"] = it["para"]
        gl = []
        for g in groups.values():
            g["count"] = len(g["claims"])
            reasons = [c.get("reason", "") for c in g["claims"]]
            g["reasons_identical"] = g["count"] > 1 and len(set(reasons)) == 1
            g["severity_vi"] = g["claims"][0]["severity_vi"]
            gl.append(g)
        st = stats.get(t)
        return {"type": t, "label": TYPE_VI.get(t, t), "raw_total": len(items), "total": len(gl), "shown": gl[:per_type], "hidden": gl[per_type:],
                "rest": max(0, len(gl) - per_type), "rest_claims": sum(g["count"] for g in gl[per_type:]), "precision_text": precision_text(st),
                "stat": st, "no_action": t in skip}

    # 2D-4 DOWNGRADE-PRIORITY mode: sentences with 'priority' == 'thấp' (only present when the self-description
    # filter is enabled) are NOT hidden -- they're split into ONE separate, clearly-labeled block placed at the
    # END of the main list. No 'priority' field (filter disabled) -> nothing changes.
    low_items = []
    for t in list(by_type):
        keep = [it for it in by_type[t] if it.get("priority") != "thấp"]
        low_items += [it for it in by_type[t] if it.get("priority") == "thấp"]
        if keep:
            by_type[t] = keep
        else:
            del by_type[t]
    main = [build(t, v) for t, v in by_type.items() if t not in skip]
    noted = [build(t, v) for t, v in by_type.items() if t in skip]
    main.sort(key=lambda x: (-(x["stat"]["precision"]) if x["stat"] else 1, -x["raw_total"], x["type"]))
    if low_items:
        low = build(LOW_PRIORITY_TYPE, low_items)
        low["label"] = low_items[0].get("priority_label") or "Ưu tiên thấp"
        low["low_priority"] = True
        main.append(low)
    raw_all = sum(t["raw_total"] for t in main + noted)
    return {"types": main, "noted": noted,
            "counts": {"raw_all": raw_all, "raw_main": sum(t["raw_total"] for t in main), "groups_main": sum(t["total"] for t in main),
                       "raw_noted": sum(t["raw_total"] for t in noted), "groups_noted": sum(t["total"] for t in noted)},
            "total": sum(t["total"] for t in main), "excluded": len(audit.get("excluded") or [])}


_PAGE = re.compile(r"tr\.\s*(\d+)")


def _page_of(item):
    for e in [item.get("message", "")] + list(item.get("evidence") or []):
        m = _PAGE.search(e)
        if m:
            return int(m.group(1))
    return None


def location_view(compliance, content, sections):
    """'By position in the report' view mode: merges both lanes by section (each row carries its lane's badge).
    sections: [{title, page_start}] in document order. A compliance finding with 'tr.N' in its message/evidence ->
    the section containing page N; otherwise -> 'Toàn bài' (whole report). A content finding -> its section_title.
    Doesn't change the content, only the way it's viewed."""
    starts = [(s.get("page_start") or 0, s["title"]) for s in sections if s.get("title")]
    order = {t: i for i, (_, t) in enumerate(starts)}

    def section_of_page(p):
        cur = None
        for ps, t in starts:
            if ps and ps <= p:
                cur = t
        return cur

    groups = {}

    def add(loc, it):
        groups.setdefault(loc, []).append(it)

    comp_items = []
    for sec in compliance["sections"]:
        comp_items += sec["fails"] + sec["unknown"]
    comp_items += [i for i in compliance["heavy"] if i["status"] == "không đạt"]
    seen = set()
    for i in comp_items:
        if i["id"] in seen:
            continue
        seen.add(i["id"])
        p = _page_of(i)
        loc = (section_of_page(p) if p else None) or ("Toàn bài" if p is None else f"Trang {p}")
        add(loc, {"lane": "tuân thủ", "badge": "xac_dinh", "text": f"{i['icon']} {i['id']} — {i['message'][:160]}", "severity": i["severity"]})
    for t in content["types"]:
        for g in t["shown"] + t["hidden"]:
            for c in g["claims"]:
                add(c.get("section_title") or "Toàn bài", {"lane": "nội dung", "badge": "uoc_luong", "text": f"[{t['label']}] {c['claim'][:160]}", "severity": c["severity_vi"]})
    keys = sorted(groups, key=lambda k: (order.get(k, 10 ** 6 if k != "Toàn bài" else -1), k))
    return [{"location": k, "items": groups[k]} for k in keys]
