# -*- coding: utf-8 -*-
"""3C: builds the display data for the main-flow UI from state.json / result.json (READ ONLY; no JSON changes, no verdict
changes). All text comes from the dictionary (ui_i18n) in the selected language.
"""
import re

import content_i18n
import ui_i18n

WAIT_SKIP_STATES = ("bỏ qua", "đang tắt")
DETAIL_MAX = 160                    # display length of a step detail on the wait page


def clip_detail(text):
    """Shortens a step detail for display. Applied AFTER translation: cutting first would break message_en's patterns."""
    if not text or len(text) <= DETAIL_MAX:
        return text
    return text[:DETAIL_MAX - 1] + "…"


def _t(key, lang, **kw):
    return ui_i18n.text(key, lang, **kw)


# ---------------------------------------------------------------- wait page
def wait_view(st, ui_steps, state_css, message_en, lang):
    """-> a dict for unified_wait.html: the steps (label, status, extra), the list of steps not run, the current step,
    the job's error message, the dictionary embedded for JS."""
    steps, skipped, current = [], [], None
    for key, _label, _ in ui_steps:
        s = st["steps"][key]
        state = s.get("state")
        label = _t(f"buoc.{key}", lang)
        extra = None
        if key == "references" and st.get("n_refs") is not None:
            extra = _t("buoc.them_nguon", lang, n=st["n_refs"])
        elif key == "verify" and (st.get("verify") or {}).get("total"):
            extra = _t("buoc.them_tra_cuu", lang, **st["verify"])
        elif key == "ai_comment" and (st.get("ai") or {}).get("total"):
            extra = _t("buoc.them_ai", lang, **st["ai"])
        detail = s.get("detail")
        if detail and lang == "en":
            detail = message_en(detail)
        detail = clip_detail(detail)
        off = state in WAIT_SKIP_STATES
        state_label = _t(f"trang_thai.{state}", lang)
        if off:
            skipped.append(f"{label} ({state_label})")
        if state == "đang chạy":
            current = label + (f" ({extra})" if key == "verify" and extra else "")
        steps.append({"key": key, "label": label, "state_label": state_label, "css": state_css.get(state, ""),
                      "detail": detail, "extra": extra, "skipped": off})
    msg = st.get("message")
    return {"steps": steps, "skipped": ", ".join(skipped), "current": current,
            "job_message": message_en(msg) if lang == "en" else msg,
            "js_ui": {"lang": lang, "states": {k: _t(f"trang_thai.{k}", lang) for k in state_css}, "css": state_css,
                      "steps": {k: _t(f"buoc.{k}", lang) for k, _l, _ in ui_steps},
                      "extra_refs": _t("buoc.them_nguon", lang), "extra_verify": _t("buoc.them_tra_cuu", lang),
                      "extra_ai": _t("buoc.them_ai", lang), "skipped": _t("cho.bo_qua", lang),
                      "current": _t("cho.buoc_hien_tai", lang), "done": _t("cho.da_xong", lang),
                      "error_title": _t("cho.loi_tieu_de", lang)}}


# ---------------------------------------------------------------- result page
# The 6 verdicts in the order they should be reviewed: code -> (short CSS class, icon)
VERDICTS = {"HALLUCINATED": ("fabricated", "i-fabricated"), "NOT_FOUND": ("not-found", "i-not-found"),
            "SUSPICIOUS": ("suspicious", "i-suspicious"), "NEEDS_VERIFICATION": ("needs-check", "i-needs-check"),
            "UNVERIFIABLE": ("unverifiable", "i-unverifiable"), "VERIFIED": ("verified", "i-verified")}
ORDER = list(VERDICTS)
NEED_LOOK = ("HALLUCINATED", "NOT_FOUND", "SUSPICIOUS", "NEEDS_VERIFICATION")
T_MATCH = 0.85                      # verifier: the automatic title-confirmation threshold (token_sort 85)
T_OTHER_WORK = 0.60                 # verifier: below this threshold the DOI record is another work (rule C.2)
SCORE_PARTS = ("existence", "completeness", "format", "semantic")


def source_name(src, lang):
    if not src:
        return _t("nguon.khac", lang)
    return _t(f"nguon.{src}", lang) if f"nguon.{src}" in ui_i18n.load(lang) else src


def first_author(c):
    """The first-author surname of the cited entry (read only; the same function verifier uses for comparing)."""
    from citation_extractor import first_author_surname
    return (c.get("first_author") if "first_author" in c else first_author_surname(c.get("raw") or "")) or None


def _pct(x):
    return round((x or 0) * 100)


def _year4(y):
    s = str(y or "")
    return s if len(s) == 4 and s.isdigit() else None


def reason_key(c, online):
    """The reason sentence built from the STRUCTURED FIELDS (status, best_match, author_year_match, whether the entry has a DOI /
    URL), NOT reading the reason string. -> (dictionary key, params), or None when there's not enough data (the UI shows the original reason)."""
    s, bm, aym = c.get("status"), c.get("best_match"), c.get("author_year_match") or {}
    sim = (bm or {}).get("similarity")
    src = (bm or {}).get("source")
    if s == "HALLUCINATED":
        if not bm:
            return None
        if c.get("doi") and sim is not None and sim < T_OTHER_WORK:
            return "ly_do.bia_doi", {"ten": bm.get("title")}
        if aym.get("author") is False and aym.get("year") is False:
            return "ly_do.bia_tac_gia_nam", {"src": src, "tg_bai": first_author(c), "nam_bai": c.get("year"),
                                             "tg_ghi": aym.get("candidate_author"), "nam_ghi": aym.get("candidate_year")}
        return None
    if s == "NOT_FOUND":
        return ("ly_do.ktt_gan_nhat", {"pct": _pct(sim)}) if bm else ("ly_do.ktt_khong_ung_vien", {})
    if s == "NEEDS_VERIFICATION":
        if not bm:
            return None
        if src == "web":
            return "ly_do.cxm_web", {}
        if sim is not None and sim >= T_MATCH and aym.get("author") is False and aym.get("year") is False:
            return "ly_do.cxm_khac_loai", {"src": src}
        return "ly_do.cxm_gan_giong", {"pct": _pct(sim), "src": src}
    if s == "SUSPICIOUS":
        if not bm:
            return ("ly_do.nv_web_chet", {}) if c.get("url") else None
        if aym.get("author") is False:
            return "ly_do.nv_tac_gia", {"src": src, "tg_bai": first_author(c), "tg_ghi": aym.get("candidate_author")}
        if aym.get("year") is False:
            return "ly_do.nv_nam", {"src": src, "nam_bai": c.get("year"), "nam_ghi": aym.get("candidate_year")}
        return "ly_do.nv_lien_ket", {"src": src}
    if s == "UNVERIFIABLE":
        if not online:
            return "ly_do.kkd_tat_tra_cuu", {}
        if not (c.get("title") or "").strip():
            return "ly_do.kkd_khong_ten", {}
        return "ly_do.kkd_chung", {}
    if s == "VERIFIED":
        if not bm:
            return None
        if src == "web":
            return "ly_do.dxm_web", {}
        if aym.get("author") is True and aym.get("year") is True:
            return "ly_do.dxm", {"src": src}
        if aym.get("author") is True and aym.get("year") is None and _year4(c.get("year")) and aym.get("candidate_year"):
            return "ly_do.dxm_an_ban", {"src": src, "nam_bai": c.get("year"), "nam_ghi": aym.get("candidate_year")}
        return "ly_do.dxm_ten", {"src": src}
    return None


def reason_text(c, online, lang):
    """One reason sentence in the selected language; can't be built -> the JSON's original reason."""
    k = reason_key(c, online)
    if k is None:
        return c.get("reason") or ""
    key, params = k
    params = dict(params)
    if "src" in params:
        params["nguon"] = source_name(params.pop("src"), lang)
    params = {p: ("—" if v is None or v == "" else v) for p, v in params.items()}
    return _t(key, lang, **params)


_WORD = re.compile(r"\w+")


def mark_diff(a, b):
    """HTML: the words of a not found in b are wrapped in <mark class="diff"> (case-insensitive comparison, punctuation dropped)."""
    from markupsafe import Markup, escape
    other = {w.lower() for w in _WORD.findall(b or "")}
    out = []
    for tok in re.split(r"(\s+)", a or ""):
        core = {w.lower() for w in _WORD.findall(tok)}
        out.append(Markup('<mark class="diff">{}</mark>').format(tok) if core and not core <= other else escape(tok))
    return Markup("").join(out)


def collation(c, lang):
    """The «Trong bài» (in the essay) ↔ «Tìm thấy» (found) comparison: title, first author, year, DOI (when the entry has a DOI). -> dict or None."""
    from markupsafe import Markup, escape
    bm, aym = c.get("best_match"), c.get("author_year_match") or {}
    if not bm:
        return None
    sim = bm.get("similarity")
    t_c, t_b = c.get("title") or "", bm.get("title") or ""
    same = sim is not None and sim >= T_MATCH
    rows = [("dc.ten", escape(t_c) if same else mark_diff(t_c, t_b), escape(t_b) if same else mark_diff(t_b, t_c),
             "trung" if same else "khac", False)]

    def field(key, flag, v_c, v_b):
        v_c, v_b = (escape(v) if v not in (None, "") else Markup("—") for v in (v_c, v_b))
        if flag is False:
            mk = Markup('<mark class="diff">{}</mark>')
            return key, mk.format(v_c), mk.format(v_b), "khac", False
        return key, v_c, v_b, ("trung" if flag else "khong_so"), False
    rows.append(field("dc.tac_gia", aym.get("author"), first_author(c), aym.get("candidate_author")))
    rows.append(field("dc.nam", aym.get("year"), c.get("year"), aym.get("candidate_year")))
    if c.get("doi"):
        if c.get("status") == "HALLUCINATED" and sim is not None and sim < T_OTHER_WORK:
            rows.append(("dc.doi", Markup('<mark class="diff">{}</mark>').format(c["doi"]),
                         escape(_t("dc.doi_dan_toi", lang, ten=t_b)), "khac", False))
        else:
            rows.append(("dc.doi", escape(c["doi"]), escape(_t("dc.doi_khong_ghi", lang)), "khong_so", True))
    return {"title": _t("dc.tieu_de", lang, nguon=source_name(bm.get("source"), lang), pct=_pct(sim)),
            "rows": [{"label": _t(k, lang), "cited": a, "found": b, "state": st, "state_label": _t(f"dc.{st}", lang),
                      "found_muted": muted} for k, a, b, st, muted in rows]}


def check_links(c, lang):
    """«Kiểm ở đâu» (where to check): an entry with a DOI -> https://doi.org/<the entry's own DOI>; without -> a title search on
    Crossref and Google Scholar. Only links: they open when the user clicks, the page never calls out by itself."""
    from urllib.parse import quote, quote_plus
    if c.get("doi"):
        return [{"href": "https://doi.org/" + quote(c["doi"].strip(), safe="/:;()._-"), "text": _t("kq.mo_doi", lang)}]
    t = (c.get("title") or "").strip()
    if not t:
        return []
    return [{"href": "https://search.crossref.org/search/works?from_ui=yes&q=" + quote_plus(t), "text": _t("kq.tim_crossref", lang)},
            {"href": "https://scholar.google.com/scholar?q=" + quote_plus(t), "text": _t("kq.tim_scholar", lang)}]


def _ref_page(c):
    boxes = c.get("pdf_boxes") or []
    pages = [b["page"] for b in boxes if b.get("kind") == "reference"] or [b["page"] for b in boxes]
    return pages[0] if pages else None


def card(n, c, online, lang):
    s = c.get("status")
    cls, icon = VERDICTS.get(s, ("unverifiable", "i-unverifiable"))
    bd = c.get("breakdown") or {}
    parts = [{"label": _t(f"kq.tp.{k}", lang), "weight": _pct(bd[k].get("weight")), "value": _pct(bd[k].get("value"))}
             for k in SCORE_PARTS if isinstance(bd.get(k), dict) and bd[k].get("enabled") and bd[k].get("value") is not None]
    if c.get("context_sentence"):
        cited = None
    elif c.get("in_body"):
        cited = _t("kq.trich_khong_dinh_vi", lang)
    else:
        cited = _t("kq.khong_thay_trich", lang)
    return {"n": n, "status": s, "cls": cls, "icon": icon, "label": _t(f"kl.{s}", lang), "need_look": s in NEED_LOOK,
            "reason": reason_text(c, online, lang), "collation": collation(c, lang), "links": check_links(c, lang),
            "sentence": c.get("context_sentence"), "cited_note": cited,
            "raw": re.sub(r"^\s*(?:[-*•]\s+|\[\d+\]\s*)", "", c.get("raw") or ""),
            "score": c.get("score"), "parts": parts, "page": _ref_page(c)}


def summary(counts, n_refs, online, lang):
    """-> (title, summary sentence) by the exact count of each type."""
    n_look = sum(counts.get(s, 0) for s in NEED_LOOK)
    if not online:
        return _t("kq.h1_chua_tra", lang, tong=n_refs), ""
    h1 = _t("kq.h1_can_xem", lang, n=n_look, tong=n_refs) if n_look else _t("kq.h1_khong_can", lang, tong=n_refs)
    va = _t("chung.va", lang)
    heavy = [_t("kq.tt_dem", lang, n=counts[s], nhan=_t(f"kl.{s}", lang)) for s in ("HALLUCINATED", "NOT_FOUND") if counts.get(s)]
    light = [_t("kq.tt_dem", lang, n=counts[s], nhan=_t(f"kl.{s}", lang)) for s in ("SUSPICIOUS", "NEEDS_VERIFICATION")
             if counts.get(s)]
    out = []
    if heavy:
        out.append(_t("kq.tt_nang", lang, ds=va.join(heavy)))
    if light:
        out.append(_t("kq.tt_nhe", lang, ds=va.join(light)))
    if counts.get("UNVERIFIABLE"):
        out.append(_t("kq.tt_kkd", lang, n=counts["UNVERIFIABLE"]))
    if not out:
        out.append(_t("kq.tt_moi_khop", lang))
    if n_look:
        out.append(_t("kq.tt_loi_moi", lang))
    return h1, " ".join(out)


ERROR_STEPS = ("text_layer", "extract", "references", "verify", "score", "content", "ai_comment", "annotate")


def error_view(err, message_en, lang):
    """One run_unified error / warning (with a step field) -> a title + what to do + the original message. The two «empty
    list» reasons are constants of checker/one_step_check (compared for equality, no string matching)."""
    from checker.one_step_check import NO_REFERENCE_ENTRIES, NO_REFERENCE_SECTION
    step, msg = err.get("step"), err.get("message") or ""
    if step == "references" and msg == NO_REFERENCE_SECTION:
        base = "loi.khong_muc_tltk"
    elif step == "references" and msg == NO_REFERENCE_ENTRIES:
        base = "loi.khong_tach_duoc"
    elif step in ERROR_STEPS:
        base = f"loi.{step}"
    else:
        base = "loi.khac"
    return {"step": step, "title": _t(f"{base}.tieu_de", lang), "hint": _t(f"{base}.goi_y", lang),
            "detail": message_en(msg) if lang == "en" else msg}


# 3C version 3: the side table splits into 3 groups by review urgency (replacing the 6 filter buttons)
GROUPS = (("look", ("HALLUCINATED", "NOT_FOUND")), ("review", ("SUSPICIOUS", "NEEDS_VERIFICATION", "UNVERIFIABLE")),
          ("ok", ("VERIFIED",)))


def score_parts(c, lang):
    """The 4 parts of one source's score; a part not counted (value None, e.g. a «Không kiểm được» source) is shown as «không tính» (not counted)."""
    bd = c.get("breakdown") or {}
    out = []
    for k in SCORE_PARTS:
        p = bd.get(k)
        if not isinstance(p, dict) or not p.get("enabled"):
            continue
        counted = p.get("value") is not None
        out.append({"key": k, "label": _t(f"kq.tp.{k}", lang), "weight": _pct(p.get("weight")), "counted": counted,
                    "value": _pct(p.get("value")) if counted else None,
                    # 3F round 2: the citing sentence the semantic match compared with the entry
                    "sentence": (c.get("context_sentence") or None) if k == "semantic" and counted else None})
    return out


# 3F round 2: the in-text citations shown on the result page. ONLY the links citing sentence <-> source (matched,
# matched_raw); the flags are never shown (mismatch, uncited), and missing_in_list only in a neutral, hidden group:
# on two unseen samples the flags' precision was 0.01 and 0.00 (in_text.display = "links_only").
LINK_KINDS = ("matched", "matched_raw")


def in_text_view(res):
    """-> (sentences, links_of, unmatched): the distinct located-or-not citing sentences [{sid, sentence, page, boxes}],
    entry index (0-based) -> [{sid, sentence, page, raw, located}] (one per distinct sentence, in reading order), and
    the missing_in_list citations [{item, sentence, page}]. Reads the JSON only."""
    block = res.get("in_text") or {}
    sentences, sid_of, links_of, unmatched = [], {}, {}, []
    for it in block.get("citations") or []:
        kind, sent = it.get("kind"), (it.get("sentence") or "").strip()
        if kind == "missing_in_list":
            unmatched.append({"item": it.get("item") or it.get("text") or "", "sentence": sent, "page": it.get("page")})
            continue
        if kind not in LINK_KINDS or not sent:
            continue
        if sent not in sid_of:
            sid_of[sent] = len(sentences)
            sentences.append({"sid": len(sentences), "sentence": sent, "page": it.get("page"), "boxes": [], "entries": []})
        s = sentences[sid_of[sent]]
        if not s["boxes"] and it.get("pdf_boxes"):
            s["boxes"] = it["pdf_boxes"]
            s["page"] = it["pdf_boxes"][0]["page"]
        ei = it.get("entry_index")
        if ei not in s["entries"]:
            s["entries"].append(ei)
        if ei is None:
            continue
        lst = links_of.setdefault(ei, [])
        old = next((x for x in lst if x["sid"] == s["sid"]), None)
        if old is None:
            # 3F round 2b: the closeness of the sentence to this source's abstract (checker/in_text_support)
            lst.append({"sid": s["sid"], "raw": kind == "matched_raw", "support": it.get("support")})
        elif kind == "matched":
            old["raw"] = False                              # matched directly in another citation of the sentence
    for lst in links_of.values():
        for x in lst:
            s = sentences[x["sid"]]
            sup = x.get("support") or {}
            x.update(sentence=sup.get("sentence_clean") or s["sentence"], page=s["page"], located=bool(s["boxes"]))
    return sentences, links_of, unmatched


def _support_ref():
    """1.2.0: the calibration medians for the reference line under the closeness bar (checker/in_text_support.reference)."""
    from checker import in_text_support
    ref = in_text_support.reference() or {}
    return ref if all(k in ref for k in ("swapped_median", "true_median", "papers")) else None


def panel_view(res, online, lang, message_en):
    """3C version 3: data for the «view the essay + side table» result page: 3 source groups, each source's details, the highlight overlay."""
    base = result_view(res, online, lang, message_en)
    cards = base["cards_look"] + base["cards_rest"]
    cits = res.get("citations") or []
    sentences, links_of, unmatched = in_text_view(res)
    for c in cards:
        src = cits[c["n"] - 1]
        c["short"] = (src.get("title") or c["raw"] or "").strip()
        c["score_parts"] = score_parts(src, lang)
        c["not_counted"] = [p["label"] for p in c["score_parts"] if not p["counted"]]
        c["cites"] = links_of.get(c["n"] - 1, [])
        sups = [x["support"] for x in c["cites"] if x.get("support")]
        c["support_compared"] = any(s["compared"] and s["basis"] != "title" for s in sups)   # a score is shown
    groups = []
    for key, sts in GROUPS:
        items = [c for c in sorted(cards, key=lambda x: (ORDER.index(x["status"]), x["n"])) if c["status"] in sts]
        if items:
            groups.append({"key": key, "label": _t(f"v3.nhom.{key}", lang), "items": items, "open": key != "ok"})
    marks = []
    for n, c in enumerate(cits, 1):
        cls = VERDICTS.get(c.get("status"), ("unverifiable", ""))[0]
        for b in c.get("pdf_boxes") or []:
            marks.append({"n": n, "cls": cls, "page": b["page"], "bbox": b["bbox"], "kind": b.get("kind")})
    # 3F round 2: every located citing sentence of a matched citation (kind «cite»): in the verdict's color for a source
    # to review (look = 1, shown in both modes), else neutral (look = 0, only in «show every citing sentence»)
    drawn = {(m["n"], m["page"], tuple(m["bbox"])): m for m in marks if m["kind"] == "sentence"}
    for s in sentences:
        for ei in s["entries"]:
            c = cits[ei] if ei is not None and 0 <= ei < len(cits) else None
            look = bool(c) and c.get("status") in NEED_LOOK
            cls = VERDICTS[c["status"]][0] if look else "cite"
            n = ei + 1 if c else None
            for b in s["boxes"]:
                old = drawn.get((n, b["page"], tuple(b["bbox"])))
                if old is not None:                         # already highlighted as the source's citing sentence
                    old.setdefault("sid", s["sid"])
                    continue
                marks.append({"n": n, "cls": cls, "page": b["page"], "bbox": b["bbox"], "kind": "cite", "sid": s["sid"],
                              "look": look})
    for it in (res.get("ai_comment") or {}).get("items") or []:
        for b in it.get("pdf_boxes") or []:
            marks.append({"n": None, "cls": "ai", "page": b["page"], "bbox": b["bbox"], "kind": "ai"})
    n_look = sum(1 for c in cards if c["need_look"])
    base.update(groups=groups, marks=marks, n_look=n_look, n_refs=(res.get("overview") or {}).get("n_refs") or len(cits),
                unmatched=unmatched, n_sentences=len(sentences), support_ref=_support_ref(),
                # 1.2.0: the rubric part with its system texts in the page's language (content_i18n; display only)
                content=content_i18n.content_for(res.get("content"), lang, message_en))
    return base


def result_view(res, online, lang, message_en):
    counts = (res.get("overview") or {}).get("status_counts") or {}
    cits = res.get("citations") or []
    cards = [card(i, c, online, lang) for i, c in enumerate(cits, 1)]
    order = sorted(cards, key=lambda x: (ORDER.index(x["status"]) if x["status"] in ORDER else len(ORDER), x["n"]))
    n_refs = (res.get("overview") or {}).get("n_refs") or len(cits)
    h1, sent = summary(counts, n_refs, online, lang)
    return {"cards_look": [x for x in order if x["need_look"]], "cards_rest": [x for x in order if not x["need_look"]],
            "h1": h1, "summary": sent,
            "filters": [{"status": s, "cls": VERDICTS[s][0], "icon": VERDICTS[s][1], "label": _t(f"kl.{s}", lang),
                         "n": counts.get(s, 0)} for s in ORDER],
            "errors": [error_view(e, message_en, lang) for e in res.get("errors") or []]}
