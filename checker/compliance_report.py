# -*- coding: utf-8 -*-
"""
View model + Markdown export for compliance check results. ONE SINGLE PLACE defines how results are grouped/ordered:
the /compliance web page (app.py), the Markdown/HTML export button, and the eval/report_by_severity.py script all
reuse this, with no copy-pasting.

Display rules (per the project owner's request, 2026-09-25):
  - 4 counts up top (pass / fail / not applicable / cannot be checked), NO total score.
  - HEAVY violations block on top, with the verbatim clause text and the sanction.
  - Then MANDATORY, then RECOMMENDED / MINOR DEVIATION; within each level: fail, standalone "?", "?" grouped under
    the root capability, pass.
  - "not applicable" collapsed at the end. Every finding shows clause_id. The 🔸 marker = severity guessed by the
    project.
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ORDER = ["nặng", "bắt buộc", "khuyến nghị / lệch nhẹ"]
STATUSES = ["đạt", "không đạt", "không áp dụng", "không kiểm được"]
ICON = {"đạt": "✓", "không đạt": "✗", "không áp dụng": "–", "không kiểm được": "?"}
GUESS_EXPLAIN = ("🔸 = mức độ do DỰ ÁN suy đoán: câu chữ của quy định là câu khẳng định, không có “phải”/“nên”/chế tài, "
                 "nên dự án tạm gán mức BẮT BUỘC (hoặc khuyến nghị nếu có lý do). Mức không có 🔸 được suy trực tiếp từ từ ngữ của quy định.")

_REG = {}
_DOCS_TEXT = None


def _registry():
    if not _REG:
        r = json.load(open(HERE / "compliance_registry_2026-09-23.json", encoding="utf-8"))
        _REG.update({c["id"]: c for c in r["clauses"]})
        _REG["_caps"] = r.get("capabilities", {})
    return _REG


def _docs_text():
    global _DOCS_TEXT
    if _DOCS_TEXT is None:
        _DOCS_TEXT = re.sub(r"\s+", " ", open(REPO / "docs" / "huong_dan_extracted_text.txt", encoding="utf-8").read())
    return _DOCS_TEXT


def _sanction_sentence(trigger):
    """The verbatim sentence in the docs containing the sanction (e.g. '... khong duoc duyet de bao ve.')."""
    t = _docs_text()
    k = t.find(trigger)
    if k < 0:
        return trigger
    start = max(t.rfind(". ", 0, k) + 2, 0)
    end = t.find(". ", k)
    return t[start:(end + 1 if end >= 0 else len(t))].strip()


def label(f):
    return f["clause_id"] + ("/" + f["sub"] if f.get("sub") else "")


def _item(f):
    reg = _registry().get(f["clause_id"], {})
    sev = reg.get("severity", {})
    it = {
        "id": label(f), "clause_id": f["clause_id"], "status": f["status"], "icon": ICON[f["status"]], "message": f["message"],
        "evidence": f.get("evidence") or [], "severity": f.get("severity"), "guess": sev.get("basis") == "suy đoán dự án",
        "quote": reg.get("quote", ""), "location": reg.get("location", ""), "trigger": sev.get("trigger_quote", ""),
        "source": sev.get("source", ""), "basis": sev.get("basis", ""), "sev_note": sev.get("note", ""),
        "blocked_by": f.get("blocked_by"), "lowered": bool(f.get("severity") and sev.get("level") and f["severity"] != sev["level"]),
        "disclaimer": f.get("disclaimer"),
    }
    if f.get("severity") == "nặng":
        it["sanction"] = _sanction_sentence(sev.get("trigger_quote", ""))
    return it


def build_view(findings, filename="", semantic=None, stream_info=None):
    """`stream_info` (round 33b, task 2): optional dict {stream, rubric_name, rubric_hash, stream_source, doc_type_guess,
    doc_type_mismatch} — for DISPLAY ONLY (the results page notes the chosen stream/rubric/source), does not affect
    how findings are grouped."""
    reg = _registry()
    caps = {f["clause_id"]: f for f in findings if f["clause_id"].startswith("CAP-")}
    body = [f for f in findings if not f["clause_id"].startswith("CAP-")]
    counts = {s: sum(1 for f in body if f["status"] == s) for s in STATUSES}
    view = {"filename": filename, "counts": counts, "total": len(body), "guess_explain": GUESS_EXPLAIN,
            "heavy": [], "sections": [], "na": [], "caps": [], "manual": [], "manual_found": [], "stream_info": stream_info}
    rank = {"không đạt": 0, "không kiểm được": 1, "đạt": 2}
    items = [_item(f) for f in body]
    view["heavy"] = sorted([i for i in items if i["severity"] == "nặng" and i["status"] != "không áp dụng"], key=lambda i: (rank[i["status"]], i["id"]))
    for lvl in ORDER[1:]:
        sec = {"level": lvl, "fails": [], "unknown": [], "root_groups": [], "passes": []}
        by_root = {}
        for i in sorted([i for i in items if i["severity"] == lvl and i["status"] != "không áp dụng"], key=lambda i: i["id"]):
            if i["status"] == "không đạt":
                sec["fails"].append(i)
            elif i["status"] == "đạt":
                sec["passes"].append(i)
            elif i["blocked_by"]:
                by_root.setdefault(i["blocked_by"], []).append(i)
            else:
                sec["unknown"].append(i)
        for root, its in by_root.items():
            c = caps.get(root, {})
            sec["root_groups"].append({"root": root, "desc": reg["_caps"].get(root, ""), "message": c.get("message", ""), "items": its})
        view["sections"].append(sec)
    # a root shared across several levels: grouped by root WHOLE-DOCUMENT-WIDE (not per level), to keep "grouped under the root, not spread across multiple rows"
    groups = {}
    for sec in view["sections"]:
        for g in sec["root_groups"]:
            groups.setdefault(g["root"], {"root": g["root"], "desc": g["desc"], "message": g["message"], "items": []})["items"].extend(g["items"])
    view["root_groups"] = list(groups.values())
    view["na"] = sorted([i for i in items if i["status"] == "không áp dụng"], key=lambda i: i["id"])
    view["caps"] = [{"id": k, "status": v["status"], "icon": ICON[v["status"]], "message": v["message"], "desc": reg["_caps"].get(k, "")} for k, v in caps.items()]
    # --- Items that need eye-checking (semantic layer via sub-heading titles): ONLY for requirements where the specified chapter DOES exist; NOT a violation conclusion ---
    if semantic:
        from checker.semantic_checks import SEM_CLAUSES
        for f in semantic:
            if not f.get("chapter_exists") or f["clause_id"] not in SEM_CLAUSES:
                continue
            need = SEM_CLAUSES[f["clause_id"]][0]
            if f["status"] == "không kiểm được" and f.get("heading_capable"):
                view["manual"].append({"id": f["clause_id"], "need": need, "chapter": f["chapter"],
                                       "text": f"Không tìm thấy mục nào trong {f['chapter']} nêu yêu cầu này ({need}); nội dung có thể nằm trong văn xuôi — cần kiểm tay."})
            elif f["status"] == "đạt":
                view["manual_found"].append({"id": f["clause_id"], "need": need, "text": f["message"]})
    return view


def _md_item(i):
    star = " 🔸" if i["guess"] else ""
    low = " (hạ mức)" if i["lowered"] else ""
    s = f"- {i['icon']} `{i['id']}`{star}{low} — {i['message']}"
    for e in i["evidence"][:80]:
        s += f"\n  - {e}"
    if i["quote"]:
        s += f"\n  - Điều khoản: “{i['quote'][:400]}”" + (f" ({i['location']})" if i["location"] else "")
    return s


def render_markdown(view):
    c = view["counts"]
    out = [f"# Kết quả kiểm tra tuân thủ trình bày — {view['filename']}", "",
           f"Phạm vi: Khoa CNTT, quy định trình bày Khóa luận/Đồ án (docs/Huong_dan_trinh_bay_khoa_luan_TN.docx). Không có điểm tổng.", "",
           f"**{c['đạt']} đạt · {c['không đạt']} không đạt · {c['không áp dụng']} không áp dụng · {c['không kiểm được']} không kiểm được** "
           f"(trên {view['total']} điều khoản)", "", GUESS_EXPLAIN, ""]
    out.append("## Vi phạm NẶNG (quy định nêu chế tài)\n")
    if not view["heavy"]:
        out.append("_Không có điều khoản mức nặng nào._\n")
    for i in view["heavy"]:
        out.append(_md_item(i))
        out.append(f"  - **Chế tài (nguyên văn):** “{i.get('sanction', '')}” ({i['source']})")
    for sec in view["sections"]:
        out.append(f"\n## Mức: {sec['level']}\n")
        if sec["fails"]:
            out.append("### Không đạt\n")
            out += [_md_item(i) for i in sec["fails"]]
        if sec["unknown"]:
            out.append("\n### Không kiểm được (độc lập)\n")
            out += [_md_item(i) for i in sec["unknown"]]
        if sec["passes"]:
            out.append("\n### Đạt\n")
            out += [f"- ✓ `{i['id']}`{' 🔸' if i['guess'] else ''} — {i['message']}" for i in sec["passes"]]
    if view["root_groups"]:
        out.append("\n## Chưa kiểm được vì năng lực gốc\n")
        for g in view["root_groups"]:
            out.append(f"- **`{g['root']}`** ({g['desc']}): {g['message']} → chưa kiểm được {len(g['items'])} điều khoản:")
            out += [f"  - `{i['id']}`" for i in g["items"]]
    if view.get("manual"):
        out.append("\n## Việc cần xem bằng mắt (phân loại việc, KHÔNG phải kết luận vi phạm)\n")
        out += [f"- `{m['id']}` — {m['text']}" for m in view["manual"]]
    if view.get("manual_found"):
        out.append("\n### Yêu cầu có mục tương ứng (bằng chứng cấu trúc, chưa đọc nội dung)\n")
        out += [f"- ✓ `{m['id']}` — {m['text']}" for m in view["manual_found"]]
    out.append(f"\n## Không áp dụng ({len(view['na'])})\n")
    out += [f"- – `{i['id']}` — {i['message']}" for i in view["na"]]
    return "\n".join(out) + "\n"
