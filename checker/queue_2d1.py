# -*- coding: utf-8 -*-
"""2D-1 task 4: the MANUAL-GRADING QUEUE for the self-description sentence filter — built from the results of two
audit versions (eval/run_2d1_audits.py).

- A flagged sentence = a claim still present in one version's `claims`, EXCEPT the no_action_needed type
  (design_specification — the machine considers it needing no fix). Both versions are merged, the sentence is
  located in the PDF (checker.evidence.locate_claim, the version with fixed boundaries), the highlighted area is
  widened to the EXACT SENTENCE BOUNDARY, deduplicated by POSITION (page + normalized sentence), shuffled with a
  fixed seed; if > MAX_ITEMS, a simple random sample of MAX_ITEMS is taken (same seed) — the sampling method is
  recorded in the queue file.
- The queue file lives at feedback/queues_2d1/<PDF hash>.json (the feedback/ directory isn't in git). Which version
  flagged it, the claim_type, and the machine's reason are ONLY in the `_hidden` field — the grading page never
  reads this field.
- Labels are written to a SEPARATE store feedback/labels_2d1.jsonl (same format, same hash chain as
  checker.label_store) so they don't get mixed into measure_agreement.py's numbers.
"""
import hashlib
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE_DIR = ROOT / "feedback" / "queues_2d1"
LABELS_2D1 = ROOT / "feedback" / "labels_2d1.jsonl"
RUNS = ROOT / "eval_scratch" / "2d1" / "runs"
SEED = 20261012
MAX_ITEMS = 60
LANE, IDENT = "content_2d1", "2d1"
NO_ACTION = {"design_specification"}

ANSWERS = ("có vấn đề", "không có vấn đề", "không xác định được")
REASONS = {
    "có vấn đề": {"b": "quy tắc (b) — tự đánh giá KẾT QUẢ hoặc CHẤT LƯỢNG hệ thống của bài, không có bằng chứng trong bài hay nguồn",
                  "c": "quy tắc (c) — khẳng định về đặc tính công nghệ/sản phẩm/ngành bên ngoài (kể cả trong đoạn mô tả hệ thống), không có nguồn",
                  "khác": "khác (ghi chú)"},
    "không có vấn đề": {"a": "(a) mô tả trung tính về hệ thống của bài (kể cả yêu cầu hệ thống)",
                        "nguồn": "đã có nguồn hoặc kết quả đo",
                        "phổ thông": "kiến thức phổ thông",
                        "khác": "khác (ghi chú)"},
    "không xác định được": {},
}
NOTE_MIN = 15


def _norm(t):
    return re.sub(r"\s+", " ", t or "").strip()


def sentence_span(before, match, after):
    """Widens the matched region to the sentence boundary: the tail of `before` after its last sentence-ending mark
    + match + the head of `after` up to its first sentence-ending mark. Returns (before', sentence, after')."""
    before, match, after = before or "", match or "", after or ""
    if re.search(r"[.!?]\s*$", match):
        tail_after = ""
        rest_after = after
    else:
        m = re.search(r"[.!?](?=\s|$)", after)
        tail_after = after[: m.end()] if m else after
        rest_after = after[m.end():] if m else ""
    starts = [m.end() for m in re.finditer(r"[.!?]\s+", before)]
    cut = starts[-1] if starts else 0          # no sentence-ending mark in `before` -> the sentence starts at the beginning of the passage
    return before[:cut], _norm(before[cut:] + match + tail_after), rest_after


def item_key(pdf_hash, page, sentence):
    return hashlib.sha256(f"{pdf_hash}|{page}|{_norm(sentence).lower()}".encode("utf-8")).hexdigest()[:16]


def flagged(run):
    return [c for c in run.get("claims", []) if c.get("claim_type") not in NO_ACTION]


def build(pdf_hash, runs, pdf_path, seed=SEED, max_items=MAX_ITEMS, locate=None):
    """runs: {'old': run_pipeline5_collect result, 'new': …}. locate(claim)->{'page','before','match','after','method'}|None
    (default: checker.evidence.locate_claim on pdf_path). Returns the queue dict (not yet written to disk)."""
    doc = None
    if locate is None:
        import fitz
        from checker import evidence as ev
        doc = fitz.open(str(pdf_path))
        locate = lambda claim: ev.locate_claim(doc, claim)  # noqa: E731
    items = {}
    try:
        for ver in ("old", "new"):
            for c in flagged(runs[ver]):
                loc = locate(c["claim"])
                if loc:
                    b, s, a = sentence_span(loc["before"], loc["match"], loc["after"])
                    page, method = loc["page"], loc["method"]
                else:
                    b, s, a, page, method = "", _norm(c["claim"]), "", None, "không định vị được"
                k = item_key(pdf_hash, page, s)
                it = items.setdefault(k, {"key": k, "page": page, "sentence": s[:400], "before": _norm(b)[-600:], "after": _norm(a)[:600],
                                          "locate_method": method, "_hidden": {"versions": [], "claims": []}})
                if ver not in it["_hidden"]["versions"]:
                    it["_hidden"]["versions"].append(ver)
                it["_hidden"]["claims"].append({"version": ver, "claim": c["claim"], "claim_type": c.get("claim_type"),
                                                "reason": c.get("reason", ""), "scope": c.get("scope"), "abs_keyword": c.get("abs_keyword")})
    finally:
        if doc is not None:
            doc.close()
    order = sorted(items)                       # a stable order before shuffling
    rng = random.Random(f"{seed}|{pdf_hash}")
    rng.shuffle(order)
    n_all = len(order)
    sampled = n_all > max_items
    if sampled:
        order = order[:max_items]               # simple random sample = the first 60 items of the shuffled order (same seed)
    return {"pdf_hash": pdf_hash, "seed": seed, "max_items": max_items,
            "sampling": {"n_after_dedupe": n_all, "sampled": sampled,
                         "method": f"xáo trộn random.Random('{seed}|{pdf_hash}') trên danh sách khóa đã sắp xếp; "
                                   + (f"lấy {max_items} mục đầu (mẫu ngẫu nhiên đơn giản)" if sampled else "giữ tất cả")},
            "items": [items[k] for k in order]}


def save(queue, pdf_job, name, qdir=None):
    qdir = Path(qdir or QUEUE_DIR)
    qdir.mkdir(parents=True, exist_ok=True)
    queue = dict(queue, job=pdf_job, name=name)
    (qdir / f"{queue['pdf_hash']}.json").write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
    return queue


def load(pdf_hash, qdir=None):
    p = Path(qdir or QUEUE_DIR) / f"{pdf_hash}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


# 2D-2 task 4: HARD-CODED GRADING/MEASUREMENT ORDER — baocao2 (tuning) first, bai_B (holdout) second.
MEASURE_ORDER = ["35592f1621d1ef2d", "441555a431568d1d"]


def list_queues(qdir=None):
    qdir = Path(qdir or QUEUE_DIR)
    qs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(qdir.glob("*.json"))] if qdir.is_dir() else []
    rank = {h: i for i, h in enumerate(MEASURE_ORDER)}
    return sorted(qs, key=lambda q: (rank.get(q["pdf_hash"], len(rank)), q["pdf_hash"]))


def public_item(it):
    """ONLY what the grading page is allowed to display: the sentence (exact boundary), surrounding context, page
    number, item key."""
    return {k: it[k] for k in ("key", "page", "sentence", "before", "after")}


def validate(answer, reason, note):
    """-> an error message (str) or None. Depends only on the human's choices, not on the machine."""
    note = (note or "").strip()
    if answer not in ANSWERS:
        return "Hãy chọn một đáp án."
    if answer == "không xác định được":
        return None if len(note) >= NOTE_MIN else f"«không xác định được» cần ghi chú tối thiểu {NOTE_MIN} ký tự."
    if reason not in REASONS[answer]:
        return "Hãy chọn lý do cho đáp án."
    if reason == "khác" and len(note) < NOTE_MIN:
        return f"Lý do «khác» cần ghi chú tối thiểu {NOTE_MIN} ký tự."
    return None


def done_keys(pdf_hash, reviewer, path=None):
    from checker import label_store as ls
    return {r["extra"]["item_key"] for r in ls.effective(ls.read_all(path or LABELS_2D1))
            if r.get("kind") == "label" and r.get("lane") == LANE and r["report_key"] == pdf_hash and r["reviewer"] == reviewer
            and r.get("extra", {}).get("item_key")}


def record(pdf_hash, reviewer, it, answer, reason, note, session="", path=None, page=None):
    """Writes a BLIND label into the separate store. Stores: file hash, sentence (<=400), item key, answer, reason,
    note (<=500), page. `machine` = 'có phát hiện' (has a finding) for EVERY item (every item in the queue was
    flagged by at least one version — a constant, revealing neither version)."""
    from checker import label_store as ls
    err = validate(answer, reason, note)
    if err:
        raise ValueError(err)
    return ls.add_label("mù", pdf_hash, reviewer, LANE, IDENT, "cần sửa:" + it["key"], it["sentence"][:400], "có phát hiện", answer,
                        (note or "")[:500], path=path or LABELS_2D1, pages_seen=str(page if page is not None else (it["page"] or "")),
                        extra={"item_key": it["key"], "reason": reason or "", "session": session})


# ---------------------------------------------------------------------------------------------------------------------
# 2D-2 task 3: shows the FULL highlighted sentence + relocates items that have no page. Does NOT rebuild the queue:
# the queue file stays byte-identical (order, seed, the 60-item sample, item keys). Display information lives in
# the auxiliary file feedback/queues_2d1/aux/<PDF hash>.display.json and is only read by the grading page for
# DISPLAY. Labels still only store the sentence up to <=400 characters (record() truncates it).
AUX_DIR = QUEUE_DIR / "aux"
FRAG_WORDS, FRAG_MIN_HITS = 5, 3


def relocate_by_fragments(doc, claims, n=FRAG_WORDS, min_hits=FRAG_MIN_HITS):
    """A sentence that can't be located whole: tries every window of n consecutive words ('exact' matches only);
    picks the page with the most matched fragments, requires >= min_hits fragments. Returns a locate-dict (the
    first matched fragment on that page) or None."""
    from collections import Counter
    from checker import evidence as ev
    for claim in claims:
        w = (claim or "").split()
        hits = Counter()
        first = {}
        for i in range(0, max(0, len(w) - n + 1)):
            r = ev.locate_claim(doc, " ".join(w[i:i + n]))
            if r and r["method"] == "exact":
                hits[r["page"]] += 1
                first.setdefault(r["page"], r)
        if hits:
            page, k = hits.most_common(1)[0]
            if k >= min_hits:
                return dict(first[page], method=f"đoạn {n} từ, {k} đoạn khớp trang {page}")
    return None


def build_display(queue, pdf_path):
    """-> {item key: {'sentence','before','after','page','page_note'}} for display; an item that can't be processed
    simply has no key."""
    import fitz
    from checker import evidence as ev
    out = {}
    doc = fitz.open(str(pdf_path))
    try:
        for it in queue["items"]:
            claims = [c["claim"] for c in it["_hidden"]["claims"]]
            if it["page"] is not None:
                for cl in claims:
                    loc = ev.locate_claim(doc, cl)
                    if not loc:
                        continue
                    b, s, a = sentence_span(loc["before"], loc["match"], loc["after"])
                    if item_key(queue["pdf_hash"], loc["page"], s) == it["key"]:   # confirms it's the item already graded/to be graded
                        out[it["key"]] = {"sentence": s, "before": _norm(b)[-600:], "after": _norm(a)[:600], "page": loc["page"], "page_note": None}
                        break
            else:
                loc = relocate_by_fragments(doc, claims)
                if loc:
                    b, s, a = sentence_span(loc["before"], loc["match"], loc["after"])
                    out[it["key"]] = {"sentence": s, "before": _norm(b)[-600:], "after": _norm(a)[:600], "page": loc["page"],
                                      "page_note": f"định vị lại ({loc['method']})"}
                else:
                    out[it["key"]] = {"sentence": it["sentence"], "before": "", "after": "", "page": None, "page_note": "không rõ trang"}
    finally:
        doc.close()
    return out


def load_display(pdf_hash, aux_dir=None):
    p = Path(aux_dir or AUX_DIR) / f"{pdf_hash}.display.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def save_display(pdf_hash, disp, aux_dir=None):
    d = Path(aux_dir or AUX_DIR)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{pdf_hash}.display.json").write_text(json.dumps(disp, ensure_ascii=False, indent=1), encoding="utf-8")


def display_item(it, disp):
    """The item for the grading page: the FULL sentence (not truncated to 400) if a display file exists; the
    relocated page; the 'page_unknown' flag -> the grading page lets the human note the page themselves. Contains
    no hidden fields."""
    base = public_item(it)
    d = disp.get(it["key"])
    if d and "highlight" in d:          # 2D-4: the highlighted area = exactly the sentence the machine cited; context is shown separately, not highlighted
        base.update(sentence=d["highlight"], before=d["context_before"], after=d["context_after"], page=d["page"],
                    page_note=d.get("page_note"), context_separate=True)
    elif d:
        base.update(sentence=d["sentence"], before=d["before"] or base["before"], after=d["after"] or base["after"], page=d["page"],
                    page_note=d.get("page_note"))
    base["page_unknown"] = base["page"] is None
    return base


# ---------------------------------------------------------------------------------------------------------------------
# 2D-4 task 1: THE HIGHLIGHTED AREA = EXACTLY THE SENTENCE THE MACHINE CITED (the sentence the filter examined).
# Context is shown SEPARATELY, not highlighted. Sentence splitting handles sentences stuck together
# ("retrieve.This") and bullet dashes ("+", "-", "•"...). The item list, keys, seed, and order are unchanged: only
# the display file changes (aux/<hash>.display.json; the 2D-2 version is kept as aux/<hash>.display_2d2.json).
_ABBR = r"(?<!\be\.g)(?<!\bi\.e)(?<!\bvs)(?<!\betc)(?<!\bFig)(?<!\bNo)(?<!\bal)"
_BULLETS = "+•●▪◦‣"


def split_sentences(text):
    """Splits sentences: (1) a sentence-ending mark + whitespace; (2) sentences STUCK TOGETHER — lowercase letter +
    [.!?] + UPPERCASE letter + lowercase letter ("retrieve.This"; does NOT split "Node.js", ".NET", "3.5");
    (3) bullet dashes: "+ • ● ▪ ◦ ‣" preceded by whitespace or a sentence-ending mark, followed by whitespace;
    "-", "–", "*" only when at the start of the string or right after a sentence-ending mark/colon (avoids
    splitting a mid-sentence hyphen)."""
    t = re.sub(r"[​‌‍﻿]", " ", text or "")
    t = re.sub(r"(?<=[a-zà-ỹ)\]\"”’]{2})([.!?])(?=[A-ZÀ-Ỹ][a-zà-ỹ])", r"\1\n", t)
    t = re.sub(_ABBR + r"([.!?])\s+", r"\1\n", t)
    t = re.sub(r"(?:(?<=^)|(?<=\s)|(?<=[.!?:]))([" + re.escape(_BULLETS) + r"])(?=\s)", r"\n\1", t)
    t = re.sub(r"(^|[.!?:]\s*|\n)([-–*])(?=\s)", r"\1\n\2", t)
    return [s for s in (_norm(x) for x in t.split("\n")) if s and not re.fullmatch(r"[" + re.escape(_BULLETS) + r"\-–*]", s)]


def _ctoks(t):
    return set(re.findall(r"[0-9a-zà-ỹ]{3,}", (t or "").lower()))


def highlight_and_context(loc, claim):
    """-> (highlighted area, context before, context after). EXACT match: the highlighted area = exactly the
    matched span of the sentence the machine cited (not widened). Fuzzy match / located via a short fragment:
    splits the whole passage into sentences, picks the run of consecutive sentences covering the most words of the
    cited sentence. Context = one sentence before + the remainder of the sentence containing the highlighted area
    (before) and the remainder + one sentence after (after) — shown separately."""
    b, m, a = _norm(loc.get("before")), _norm(loc.get("match")), _norm(loc.get("after"))
    if loc.get("method") == "exact" and m:
        sb = split_sentences(b)
        sa = split_sentences(a)
        ctx_b = " ".join(sb[-2:]) if sb else ""
        ctx_a = " ".join(sa[:2]) if sa else ""
        return m, ctx_b[-600:], ctx_a[:600]
    sents = split_sentences(" ".join(x for x in (b, m, a) if x))
    ct = _ctoks(claim)
    if not sents or not ct:
        return _norm(claim), "", ""
    score = [len(_ctoks(s) & ct) for s in sents]
    i = j = max(range(len(sents)), key=lambda k: score[k])
    covered = _ctoks(sents[i]) & ct
    while len(covered) < 0.8 * len(ct):
        gain_l = len((_ctoks(sents[i - 1]) & ct) - covered) if i > 0 else 0
        gain_r = len((_ctoks(sents[j + 1]) & ct) - covered) if j + 1 < len(sents) else 0
        if max(gain_l, gain_r) == 0:
            break
        if gain_l >= gain_r:
            i -= 1
            covered |= _ctoks(sents[i]) & ct
        else:
            j += 1
            covered |= _ctoks(sents[j]) & ct
    return " ".join(sents[i:j + 1]), " ".join(sents[max(0, i - 1):i])[-600:], " ".join(sents[j + 1:j + 2])[:600]


def build_display_v3(queue, pdf_path):
    """The 2D-4 display file: {key: {'highlight','context_before','context_after','page','page_note','method'}}. A
    located item MUST produce the SAME key (via the old key computation) -- guaranteeing it's the right item; the
    cited sentences used are the old version's claims within that item."""
    import fitz
    from checker import evidence as ev
    out = {}
    doc = fitz.open(str(pdf_path))
    try:
        for it in queue["items"]:
            claims = list(dict.fromkeys(c["claim"] for c in it["_hidden"]["claims"] if c["version"] == "old"))
            parts, page, note, method = [], it["page"], None, None
            for cl in claims:
                loc = ev.locate_claim(doc, cl)
                if loc and it["page"] is not None:
                    if item_key(queue["pdf_hash"], loc["page"], sentence_span(loc["before"], loc["match"], loc["after"])[1]) != it["key"]:
                        loc = None
                if loc is None and it["page"] is None:
                    loc = relocate_by_fragments(doc, [cl])
                    if loc:
                        note = f"định vị lại ({loc['method']})"
                if loc is None:
                    continue
                page, method = loc["page"], loc["method"]
                parts.append(highlight_and_context(loc, cl))
            if not parts:
                out[it["key"]] = {"highlight": " … ".join(_norm(c) for c in claims), "context_before": "", "context_after": "",
                                  "page": None, "page_note": "không rõ trang", "method": None}
                continue
            uniq = {}
            for p in parts:   # dedupe by alphanumeric content; drop a fragment entirely contained in another (two near-identical claims from the same sentence)
                k = re.sub(r"[^0-9a-zà-ỹ]", "", p[0].lower())
                if not any(k in o for o in uniq):
                    uniq = {o: v for o, v in uniq.items() if o not in k}
                    uniq[k] = p[0]
            out[it["key"]] = {"highlight": " … ".join(uniq.values()), "context_before": parts[0][1],
                              "context_after": parts[-1][2], "page": page, "page_note": note, "method": method}
    finally:
        doc.close()
    return out


def highlight_changed(old_disp_entry, new_disp_entry, fallback_sentence=""):
    """The highlighted area has changed when its alphanumeric string (diacritics, whitespace, and case stripped)
    differs."""
    f = lambda t: re.sub(r"[^0-9a-zà-ỹ]", "", (t or "").lower())  # noqa: E731
    old = (old_disp_entry or {}).get("sentence") or fallback_sentence
    return f(old) != f(new_disp_entry.get("highlight"))


# ---------------------------------------------------------------------------------------------------------------------
# 2D-4 task 3: the RE-GRADING QUEUE for baocao2 (/review2d4). Contains (i) items whose highlighted area changed in
# 2D-4 task 1 and (ii) items where the grader picked reason (a) and the cited sentence names an external
# technology/product (the technology_names list ALREADY IN the rule (c) config at build time -- the config hash is
# recorded in the file). Shuffled with a fixed seed. The grading page shows NEITHER the old label NOR any filter's
# decision. A new label replaces the old one via supersedes; basis records the re-grading reason; the old label
# stays unchanged in the store.
QUEUE_DIR_2D4 = ROOT / "feedback" / "queues_2d4"
SEED_2D4 = 20261015
RELABEL_BASIS = "chấm lại theo hướng dẫn v3 / vùng tô đã sửa"
ROUND_2D4 = "2d4"


def build_relabel(pdf_hash, labels_path=None, seed=SEED_2D4, changed_keys=None, tech_names_hit=None, qdir=None):
    """-> the re-grading queue (not yet written to disk). changed_keys: keys whose highlighted area changed
    (default: read from aux/<hash>.changed_2d4.json). tech_names_hit(claim)->name|None (default: the
    technology_names list from pipeline5/self_description_config.json)."""
    from checker import label_store as ls
    q = load(pdf_hash, qdir)
    if changed_keys is None:
        changed_keys = json.loads((AUX_DIR / f"{pdf_hash}.changed_2d4.json").read_text(encoding="utf-8"))
    if tech_names_hit is None:
        from pipeline5 import self_description as sd
        tech_names_hit = sd.tech_name
    eff = [r for r in ls.effective(ls.read_all(labels_path or LABELS_2D1)) if r.get("kind") == "label" and r.get("lane") == LANE
           and r["report_key"] == pdf_hash]
    latest = {}
    for r in eff:
        k = r.get("extra", {}).get("item_key")
        if k and (k not in latest or r["ts"] >= latest[k]["ts"]):
            latest[k] = r
    src = {}
    for it in q["items"]:
        tags = []
        if it["key"] in set(changed_keys):
            tags.append("i")
        r = latest.get(it["key"])
        if r and r.get("extra", {}).get("reason") == "a" and any(tech_names_hit(c["claim"]) for c in it["_hidden"]["claims"] if c["version"] == "old"):
            tags.append("ii")
        if tags:
            src[it["key"]] = tags
    order = sorted(src)
    random.Random(f"{seed}|{pdf_hash}|relabel").shuffle(order)
    by_key = {it["key"]: it for it in q["items"]}
    from pipeline5 import self_description as sd
    return {"pdf_hash": pdf_hash, "seed": seed, "job": q.get("job"), "name": q.get("name"), "config_hash_used": sd.config_hash(),
            "items": [dict(by_key[k], _relabel={"sources": src[k]}) for k in order],
            "counts": {"total": len(order), "i": sum(1 for v in src.values() if "i" in v), "ii": sum(1 for v in src.values() if "ii" in v),
                       "both": sum(1 for v in src.values() if len(v) == 2)}}


def save_relabel(queue, qdir=None):
    d = Path(qdir or QUEUE_DIR_2D4)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{queue['pdf_hash']}.json").write_text(json.dumps(queue, ensure_ascii=False, indent=1), encoding="utf-8")
    return queue


def load_relabel(pdf_hash, qdir=None):
    p = Path(qdir or QUEUE_DIR_2D4) / f"{pdf_hash}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def relabel_done_keys(pdf_hash, reviewer, path=None):
    from checker import label_store as ls
    return {r["extra"]["item_key"] for r in ls.effective(ls.read_all(path or LABELS_2D1))
            if r.get("kind") == "label" and r.get("lane") == LANE and r["report_key"] == pdf_hash and r["reviewer"] == reviewer
            and r.get("extra", {}).get("round") == ROUND_2D4}


def record_relabel(pdf_hash, reviewer, it, answer, reason, note, session="", path=None, page=None):
    """A re-grading label: supersedes = the CURRENTLY EFFECTIVE label for the same (report, item, grader) if one
    exists; basis = RELABEL_BASIS."""
    from checker import label_store as ls
    err = validate(answer, reason, note)
    if err:
        raise ValueError(err)
    path = path or LABELS_2D1
    prev = [r for r in ls.effective(ls.read_all(path)) if r.get("kind") == "label" and r.get("lane") == LANE and r["report_key"] == pdf_hash
            and r["reviewer"] == reviewer and r.get("extra", {}).get("item_key") == it["key"]]
    sup = max(prev, key=lambda r: r["ts"])["id"] if prev else None
    return ls.add_label("mù", pdf_hash, reviewer, LANE, IDENT, "cần sửa:" + it["key"], it["sentence"][:400], "có phát hiện", answer,
                        (note or "")[:500], path=path, pages_seen=str(page if page is not None else (it["page"] or "")), supersedes=sup,
                        basis=RELABEL_BASIS, extra={"item_key": it["key"], "reason": reason or "", "session": session, "round": ROUND_2D4})


# 2D-4b: adds every baocao2 item NOT YET in the re-grading queue (source "iii") so all 60 items get graded per the v3 guidelines.
SEED_2D4B = 20261016


def extend_relabel(pdf_hash, reviewer_done=None, seed=SEED_2D4B, qdir=None, qdir_2d4=None):
    """Adds items from the 2D-1 queue not already in the re-grading queue (source 'iii'). Items ALREADY re-graded
    (reviewer_done: a set of keys) keep their position at the front in the old order; the NOT-YET-graded part (old
    ungraded items + new items) is re-shuffled with a new seed. Returns the new queue (not yet written to disk)
    and the number of items added."""
    q = load(pdf_hash, qdir)
    rq = load_relabel(pdf_hash, qdir_2d4)
    have = {it["key"] for it in rq["items"]}
    added = [dict(it, _relabel={"sources": ["iii"]}) for it in q["items"] if it["key"] not in have]
    done = set(reviewer_done or ())
    kept_done = [it for it in rq["items"] if it["key"] in done]
    rest = [it for it in rq["items"] if it["key"] not in done] + added
    rest.sort(key=lambda it: it["key"])
    random.Random(f"{seed}|{pdf_hash}|relabel-extend").shuffle(rest)
    counts = dict(rq["counts"])
    counts["iii"] = len(added)
    counts["total"] = len(kept_done) + len(rest)
    out = dict(rq, items=kept_done + rest, counts=counts,
               extend_2d4b={"seed": seed, "added": len(added), "kept_done_in_place": len(kept_done),
                            "method": f"giữ {len(kept_done)} mục đã chấm ở đầu; xáo lại {len(rest)} mục chưa chấm bằng "
                                      f"random.Random('{seed}|{pdf_hash}|relabel-extend') trên danh sách khóa đã sắp xếp"})
    return out, len(added)
