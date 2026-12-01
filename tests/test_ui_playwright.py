# -*- coding: utf-8 -*-
"""3C: a UI test with Playwright (Microsoft Edge or Chrome already on the machine, channel «msedge» / «chrome»). A minimal
Flask app at 127.0.0.1, a TEMPORARY upload folder, the self-authored demo essay, REPLAYED lookups; the Python side under
eval/net_guard; every browser request is recorded, and a request outside 127.0.0.1 is blocked and fails the test.
    python eval/test_ui_playwright.py
No playwright package or no Edge / Chrome -> prints «SKIPPED» and exits 0 (requirements-dev.txt).
The 3C version-3 result page: a one-line top bar + the essay (pdf.js, static/vendor/pdfjs) | a 3-group source table.
  a. every page (upload, waiting, result, no result) has a non-empty <title> and <h1>, in both languages
  b. source table: each group's source count = the number of entries carrying that group's verdicts; every row has a
     label in the right language and an SVG icon
  c. the numbers on the highlights match the numbers in the table: the set of round badges in the essay = the set of
     entries with pdf_boxes, each number in its verdict's color
  d. clicking a source in the table -> the essay scrolls to the right page and highlight (the selected source's
     highlight, inside the visible essay frame)
  e. clicking a highlight in the essay -> the table opens the right source
  f. pdf.js loads from /static/vendor/pdfjs/; highlights already in the PDF file don't show through (the canvas has no
     colored pixels)
  g. keyboard in the table: down / up arrows move between sources, Enter opens the details
  h. the visible text (innerText) contains no internal codes, in both languages
  i. 390 px: no horizontal scroll; the table is the main screen; «View in essay» opens the essay full-screen at the
     highlight; «Source list» goes back
  j. the «⋯» menu + the delete-confirmation dialog (<dialog>): «Keep» doesn't delete; «Delete now» deletes and returns
     to the upload page
  k. no browser request goes outside 127.0.0.1; net_guard blocks nothing
  l. (3F round 2, the self-authored in-text demo tests/fixtures/demo_in_text.pdf) the citing sentences: the number of
     highlighted sentences in each mode («only sentences to review», the default / «every citing sentence»); the
     «not yet matched» group is hidden on load, shown by its switch, with no warning color, not counted in «to review»;
     no element shows a mismatch or an uncited entry; clicking a citing sentence (mouse, keyboard) scrolls the essay to
     it; the matched_raw note; the new text passes WCAG AA contrast with prefers-color-scheme light and dark
  m. (1.2.0) the rubric part (tests/fixtures/demo_rubric_content.json): with EN, no Vietnamese system text is left in
     the side table (texts from the rubric file / the essay, marked .rubric-text / .essay-text, excepted); with VI the
     criteria and the Vietnamese system texts are shown
  n. (1.2.0) the round badges in the margin stay inside the page, also for a sentence citing 3 or more sources (two
     columns, then one row down), at 1366 px and 390 px, in both citing-sentence modes; badges of one line don't overlap
  o. (3F round 2b) each citing sentence of a source is a card: «in the essay» / «closest in the source abstract» (or the
     title) / «closeness in meaning N/100 · level» with a bar; a Fabricated source's card says the right document was not
     found; a low level has no red (and the source gets the «not close» line at the top); the caption is shown
"""
import contextlib
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from flask import Flask  # noqa: E402

import rubric_web  # noqa: E402
import ui_i18n  # noqa: E402
from checker import in_text_support  # noqa: E402
import unified_web  # noqa: E402
from checker import lookup_replay  # noqa: E402
from tests import net_guard  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
PDF_IT = ROOT / "tests" / "fixtures" / "demo_in_text.pdf"      # 3F round 2 (tests/build_in_text_demo.py)
RUBRIC_CONTENT = ROOT / "tests" / "fixtures" / "demo_rubric_content.json"   # 1.2.0 (tests/test_content_i18n.py)
VI_LETTERS = "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
REPLAY = ROOT / "tests" / "fixtures" / "demo_essay_responses.json"
LABELS = {"vi": ["Bịa", "Không tìm thấy", "Nghi vấn", "Cần xác minh", "Không kiểm được", "Đã xác minh"],
          "en": ["Fabricated", "Not found", "Doubtful", "Needs verification", "Unverifiable", "Verified"]}
CLS = {"HALLUCINATED": "fabricated", "NOT_FOUND": "not-found", "SUSPICIOUS": "suspicious",
       "NEEDS_VERIFICATION": "needs-check", "UNVERIFIABLE": "unverifiable", "VERIFIED": "verified"}
GROUP = {"look": ("HALLUCINATED", "NOT_FOUND"), "review": ("SUSPICIOUS", "NEEDS_VERIFICATION", "UNVERIFIABLE"),
         "ok": ("VERIFIED",)}
INTERNAL = ("HALLUCINATED", "NOT_FOUND", "SUSPICIOUS", "NEEDS_VERIFICATION", "UNVERIFIABLE", "VERIFIED", "claim_type",
            "token_sort", "partial_ratio", "best_match", "author_year_match", "strict_score", "pdf_boxes")


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _put(up, res, files, status="done", mutate=None):
    job = uuid.uuid4().hex
    d = Path(up) / "unified" / job
    d.mkdir(parents=True)
    if res is not None:
        res = json.loads(json.dumps(res))
        res["run"]["files"] = files
        (d / "result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    st = unified_web._new_state(files["pdf"], None, True)
    st["status"] = status
    if mutate:
        mutate(st)
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    return job, d


def mark_matched_raw(res_it):
    """The in-text demo has no `matched_raw` (see build_in_text_demo.py): one matched citation is marked so in the JSON."""
    raw = next(c for c in res_it["in_text"]["citations"] if (c["sentence"] or "").startswith("Representation learning"))
    raw.update(kind="matched_raw", reason_code="in_raw_list_unsplit")


def mark_low_support(res_it):
    """The levels are off (1.2.0) and the demo has no `low` closeness: the second Vaswani et al. sentence (VERIFIED,
    compared with its abstract) is marked low in the JSON, to check the low look is never red."""
    c = next(c for c in res_it["in_text"]["citations"] if (c["sentence"] or "").startswith("Attention layers"))
    assert c["support"]["compared"] and c["support"]["basis"] == "abstract", c["support"]
    c["support"]["level"] = "low"
    return c["entry_index"] + 1


def setup(up, tmp):
    import fitz
    with net_guard.block_external() as att, lookup_replay.replay(str(REPLAY)), contextlib.redirect_stdout(io.StringIO()):
        res = run_unified(PDF, online_lookup=True, annotated_pdf=tmp / unified_web.ANNOTATED_NAME, job_dir=str(tmp))
        blank = tmp / "trong.pdf"
        doc = fitz.open()
        doc.new_page()
        doc.save(str(blank))
        res_empty = run_unified(blank, online_lookup=True)
        (tmp / "it").mkdir()
        res_it = run_unified(PDF_IT, online_lookup=True, annotated_pdf=tmp / "it" / unified_web.ANNOTATED_NAME,
                             job_dir=str(tmp / "it"))
    assert att == [], att
    mark_matched_raw(res_it)
    mark_low_support(res_it)
    jobs = {}
    jobs["result"], d = _put(up, res, {"pdf": "demo_essay.pdf", "rubric": None})
    shutil.copy(tmp / unified_web.ANNOTATED_NAME, d / unified_web.ANNOTATED_NAME)
    jobs["empty"], _ = _put(up, res_empty, {"pdf": "trong.pdf", "rubric": None})
    jobs["in_text"], d = _put(up, res_it, {"pdf": "demo_in_text.pdf", "rubric": None})
    shutil.copy(tmp / "it" / unified_web.ANNOTATED_NAME, d / unified_web.ANNOTATED_NAME)
    res_r = dict(res, content=json.loads(RUBRIC_CONTENT.read_text(encoding="utf-8")))
    jobs["rubric"], d = _put(up, res_r, {"pdf": "demo_essay.pdf", "rubric": "demo_rubric.xlsx"})
    shutil.copy(tmp / unified_web.ANNOTATED_NAME, d / unified_web.ANNOTATED_NAME)

    def running(st):
        st["steps"]["pdf"]["state"] = st["steps"]["references"]["state"] = "xong"
        st["steps"]["verify"]["state"] = "đang chạy"
        st.update(n_refs=10, verify={"done": 7, "total": 10})
    jobs["waiting"], _ = _put(up, None, {"pdf": "demo_essay.pdf", "rubric": None}, status="running", mutate=running)
    return jobs, {"result": res, "in_text": res_it}


def serve(up, port):
    app = Flask("test_ui_playwright", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "test-ui-playwright"
    app.context_processor(lambda: {"lab_mode": False})
    rubric_web.register(app, up)
    unified_web.register(app, up)
    threading.Thread(target=lambda: app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False), daemon=True).start()
    import urllib.request
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            return
        except OSError:
            time.sleep(0.25)
    raise AssertionError("the test server didn't come up")


def launch(p):
    for ch in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=ch), ch
        except Exception:
            continue
    return None, None


def _wait_pdf(pg):
    pg.wait_for_selector("#essay-pages[data-page-count]", timeout=30000)
    pg.wait_for_selector(".pdf-page[data-drawn]", timeout=30000)


def _in_view(pg, sel):
    """The element is inside the essay's visible scroll frame."""
    return pg.evaluate("""s => { const e = document.querySelector(s), b = document.getElementById('essay');
        if (!e) return false; const r = e.getBoundingClientRect(), q = b.getBoundingClientRect();
        return r.top >= q.top - 1 && r.bottom <= q.bottom + 1 && r.width > 0; }""", sel)


COLOR_PIXELS = """() => { let n = 0; for (const c of document.querySelectorAll('#essay-pages canvas')) {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    for (let i = 0; i < d.length; i += 16) { const r = d[i], g = d[i + 1], b = d[i + 2];
      if (Math.max(r, g, b) - Math.min(r, g, b) > 60) n++; } } return n; }"""


NEED_LOOK = ("HALLUCINATED", "NOT_FOUND", "SUSPICIOUS", "NEEDS_VERIFICATION")
WARNING_COLORS = {"rgb(140, 28, 28)", "rgb(116, 21, 21)", "rgb(247, 218, 218)", "rgb(142, 64, 12)", "rgb(107, 49, 10)",
                  "rgb(244, 201, 168)", "rgb(122, 96, 0)", "rgb(87, 68, 0)", "rgb(251, 244, 214)"}   # unified.css tokens
NEW_TEXT = (".cc-label, .cc-span, .cc-note, .cc-ref, .support-caption, "
            "fieldset.cite-mode legend, fieldset.cite-mode label, .cites-title, .cite-text, .cite-page, .cite-raw, "
            ".cite-more, dd.used-sentence, dd.used-sentence q, .unmatched-switch label, #unmatched summary, "
            ".unmatched-note, .u-item, .u-sentence")
# WCAG contrast of each visible new text element against its first opaque background
CONTRAST = r"""sel => { const lum = c => { const v = c.match(/[\d.]+/g).slice(0, 3).map(x => +x / 255)
      .map(x => x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
    const bg = e => { for (; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor;
      const a = c.match(/[\d.]+/g); if (a && (a.length < 4 || +a[3] > 0.5)) return c; } return "rgb(255, 255, 255)"; };
    return [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length && e.innerText.trim()).map(e => {
      const a = lum(getComputedStyle(e).color), b = lum(bg(e));
      return [e.className || e.tagName, (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)]; }); }"""
VISIBLE_SIDS = """() => new Set([...document.querySelectorAll('#essay-pages .hl[data-sid]')]
    .filter(e => e.getClientRects().length).map(e => e.dataset.sid)).size"""


def run_in_text(base, job, res, browser, route, lang):
    """l. the in-text citations on the result page (3F round 2: links only)."""
    it = res["in_text"]
    assert it["display"] == "links_only"
    cits = res["citations"]
    linked = [c for c in it["citations"] if c["kind"] in ("matched", "matched_raw") and c["pdf_boxes"]]
    sents = {c["sentence"] for c in linked}
    look = {c["sentence"] for c in linked if c["entry_index"] is not None and cits[c["entry_index"]]["status"] in NEED_LOOK}
    missing = [c for c in it["citations"] if c["kind"] == "missing_in_list"]
    hidden_texts = [c["item"] for c in it["citations"] if c["kind"] == "mismatch"]
    assert look and sents - look and missing and hidden_texts, "the demo must have each case"
    for scheme in ("light", "dark"):
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, color_scheme=scheme)
        ctx.route("**/*", route)
        pg = ctx.new_page()
        pg.goto(f"{base}/r/{job}?lang={lang}")
        _wait_pdf(pg)
        # the mode switch: «only sentences to review» by default, then every citing sentence
        assert pg.locator('input[name="cite-mode"][value="look"]').is_checked()
        assert pg.evaluate(VISIBLE_SIDS) == len(look), (lang, pg.evaluate(VISIBLE_SIDS), len(look))
        pg.locator('input[name="cite-mode"][value="all"]').check()
        assert pg.evaluate(VISIBLE_SIDS) == len(sents), (lang, pg.evaluate(VISIBLE_SIDS), len(sents))
        pg.locator('input[name="cite-mode"][value="look"]').check()
        assert pg.evaluate(VISIBLE_SIDS) == len(look)
        # the «not yet matched» group: hidden on load, shown by its own switch, neutral, not counted
        n_look = sum(1 for c in cits if c["status"] in NEED_LOOK)
        assert f"{n_look}/{len(cits)}" in pg.locator("#to-review").inner_text()
        assert not pg.locator("#unmatched").is_visible()
        pg.locator("#show-unmatched").check()
        assert pg.locator("#unmatched").is_visible() and pg.locator("#unmatched").get_attribute("open") is None
        pg.locator("#unmatched summary").click()
        assert pg.locator("#unmatched .unmatched-list li").count() == len(missing)
        colors = pg.evaluate("""() => [...document.querySelectorAll('#unmatched, #unmatched *, .unmatched-switch, .unmatched-switch *')]
            .flatMap(e => { const s = getComputedStyle(e); return [s.color, s.backgroundColor, s.borderTopColor, s.borderLeftColor]; })""")
        assert not WARNING_COLORS & set(colors), (lang, WARNING_COLORS & set(colors))
        assert not pg.locator("#unmatched .verdict, #unmatched svg, #unmatched .num-badge").count()
        # WCAG AA (4.5:1) for every new text element (every source's details open, every sentence shown)
        pg.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
        pg.evaluate("document.querySelectorAll('.details, .cite-list li').forEach(e => e.hidden = false)")
        measured = pg.evaluate(CONTRAST, NEW_TEXT)
        kinds = {c.split()[0] for c, _ in measured}
        assert {"cite-text", "cite-page", "cite-raw", "u-item", "unmatched-note", "used-sentence", "LEGEND"} <= kinds, kinds
        low = [(c, round(r, 2)) for c, r in measured if r < 4.5]
        assert not low, (lang, scheme, low)
        # no mismatch / uncited anywhere: open everything first
        pg.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
        pg.evaluate("document.querySelectorAll('.details, .cite-list li').forEach(e => e.hidden = false)")
        text = pg.locator("body").inner_text()
        for t in hidden_texts + ["Ensembles of trees"]:
            assert t not in text, (lang, t)
        for k in ("kq.khong_thay_trich", "kq.trich_khong_dinh_vi"):
            assert ui_i18n.text(k, lang) not in text, (lang, k)
        assert not pg.locator('[data-kind="mismatch"], [data-kind="uncited"], .uncited').count()
        # the matched_raw note, once (the citation marked in setup belongs to entry 1)
        assert pg.locator("#detail-1 .cite-raw").count() == 1
        assert pg.locator("#detail-1 .cite-raw").inner_text() == ui_i18n.text("tb.ghep_van_ban", lang)
        # the sentence the semantic part compared, next to its line
        assert pg.locator("dd.used-sentence").count() >= 1
        ctx.close()
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    ctx.route("**/*", route)
    pg = ctx.new_page()
    pg.goto(f"{base}/r/{job}?lang={lang}")
    _wait_pdf(pg)
    # clicking a citing sentence scrolls the essay to it: a VERIFIED source cited in 2 sentences, «+1 more», the 2nd one
    n = next(i for i, c in enumerate(cits, 1) if c["status"] == "VERIFIED"
             and len({x["sentence"] for x in linked if x["entry_index"] == i - 1}) >= 2)
    pg.evaluate("document.querySelectorAll('details.group').forEach(d => d.open = true)")
    pg.locator(f"#row-{n}").click()
    more = pg.locator(f"#detail-{n} .cite-more")
    assert pg.locator(f"#cites-{n} li:visible").count() == 1 and more.get_attribute("aria-expanded") == "false"
    more.click()
    assert pg.locator(f"#cites-{n} li:visible").count() >= 2 and more.inner_text() == ui_i18n.text("tb.thu_gon", lang)
    link = pg.locator(f"#cites-{n} li").nth(1).locator(".cite-link")
    sid = link.get_attribute("data-sid")
    pg.evaluate("document.getElementById('essay').scrollTo(0, 0)")
    link.focus()
    pg.keyboard.press("Enter")                 # keyboard: Enter on the focused sentence
    pg.wait_for_timeout(800)
    sel = f'#essay-pages .hl[data-sid="{sid}"]'
    assert pg.locator(f"{sel}.current").count() >= 1 and _in_view(pg, sel), (lang, n, sid)
    # a VERIFIED source's sentence is neutral: the click switched the mode to every citing sentence
    assert pg.locator('input[name="cite-mode"][value="all"]').is_checked()
    # the page shown next to the sentence is where the highlight is
    page = pg.evaluate(f"document.querySelector('{sel}').closest('.pdf-page').dataset.page")
    assert ui_i18n.text("tb.trang", lang, trang=page) in link.inner_text()
    # mouse: the first sentence, from the bottom of the essay
    first = pg.locator(f"#cites-{n} li").first.locator(".cite-link")
    sid0 = first.get_attribute("data-sid")
    pg.evaluate("document.getElementById('essay').scrollTo(0, 1e6)")
    first.click()
    pg.wait_for_timeout(800)
    assert _in_view(pg, f'#essay-pages .hl[data-sid="{sid0}"]'), (lang, sid0)
    ctx.close()


SYSTEM_TEXT = """() => { const t = document.getElementById('refs').cloneNode(true);
    t.querySelectorAll('.rubric-text, .essay-text').forEach(e => e.remove()); return t.textContent; }"""


def run_rubric(base, job, browser, route):
    """m. the rubric part: no Vietnamese system text with EN."""
    content = json.loads(RUBRIC_CONTENT.read_text(encoding="utf-8"))
    quotes = [r["criterion"]["quote"][:40] for r in content["rows"]]
    for lang in ("en", "vi"):
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        ctx.route("**/*", route)
        pg = ctx.new_page()
        pg.goto(f"{base}/r/{job}?lang={lang}")
        pg.evaluate("document.querySelectorAll('#refs details').forEach(d => d.open = true)")
        assert pg.locator("#content .content-row").count() == len(content["rows"])
        for q in quotes:                                    # the rubric's criteria, as written, in both languages
            assert q in pg.locator("#content").inner_text(), (lang, q)
        text = pg.evaluate(SYSTEM_TEXT)
        left = sorted({w for w in re.findall(r"\S+", text) if any(ch in VI_LETTERS for ch in w.lower())})
        if lang == "en":
            assert not left, left
            assert "needs an oral defence" in text and "REFLIST-SORT-01: 6 pairs of consecutive entries" in text
        else:
            assert "cần vấn đáp" in text and "Rubric do máy tự hiểu" in text
        ctx.close()


BADGES = """() => [...document.querySelectorAll('#essay-pages .pdf-page .num-badge')].filter(b => b.getClientRects().length)
    .map(b => { const r = b.getBoundingClientRect(), p = b.closest('.pdf-page').getBoundingClientRect();
      return {n: b.dataset.n, page: b.closest('.pdf-page').dataset.page, top: b.style.top,
              r: [r.left, r.top, r.right, r.bottom], p: [p.left, p.top, p.right, p.bottom]}; })"""


def run_badges(base, job, browser, route):
    """n. the margin badges stay inside the page and don't overlap."""
    seen_three = False
    for width, height in ((1366, 900), (390, 844)):
        ctx = browser.new_context(viewport={"width": width, "height": height})
        ctx.route("**/*", route)
        pg = ctx.new_page()
        pg.goto(f"{base}/r/{job}")
        pg.evaluate("document.body.classList.add('viewing-essay')")        # 390 px: the essay is shown full-screen
        _wait_pdf(pg)
        for mode in ("look", "all"):
            pg.evaluate(f"document.querySelector('input[name=\"cite-mode\"][value=\"{mode}\"]').click()")   # hidden at 390 px
            assert pg.evaluate("document.querySelector('.split').dataset.citeMode") == mode
            bs = pg.evaluate(BADGES)
            assert bs, (width, mode)
            rows = {}
            for b in bs:
                rows.setdefault((b["page"], b["top"]), []).append(b)
                (x0, y0, x1, y1), (p0, q0, p1, q1) = b["r"], b["p"]
                assert x0 >= p0 - 0.5 and x1 <= p1 + 0.5 and y0 >= q0 - 0.5 and y1 <= q1 + 0.5, (width, mode, b)
            seen_three |= any(len(v) >= 3 for v in rows.values())
            for i, a in enumerate(bs):
                for b in bs[i + 1:]:
                    if (a["page"], a["top"]) != (b["page"], b["top"]):
                        continue                         # badges of the same line (adjacent lines may touch at 390 px)
                    w = min(a["r"][2], b["r"][2]) - max(a["r"][0], b["r"][0])
                    h = min(a["r"][3], b["r"][3]) - max(a["r"][1], b["r"][1])
                    assert w <= 1 or h <= 1, (width, mode, a, b)
        ctx.close()
    assert seen_three, "the demo must have a sentence citing 3 or more sources"


REDDISH = """sel => [...document.querySelectorAll(sel)].flatMap(e => { const s = getComputedStyle(e);
    return [s.color, s.backgroundColor, s.borderTopColor]; }).filter(c => { const v = (c.match(/[\d.]+/g) || []).map(Number);
    return v.length >= 3 && (v.length < 4 || v[3] > 0) && v[0] > v[1] + 60 && v[0] > v[2] + 60; })"""


def run_support(base, job, res, browser, route):
    """o. the citing-sentence cards (closeness to the source abstract)."""
    cits = res["citations"]
    low_n = next(c["entry_index"] + 1 for c in res["in_text"]["citations"]
                 if (c.get("support") or {}).get("level") == "low")
    fab_n = next(i for i, c in enumerate(cits, 1) if c["status"] == "HALLUCINATED"
                 and any(x["entry_index"] == i - 1 and x["kind"] == "matched" for x in res["in_text"]["citations"]))
    ver_n = next(i for i, c in enumerate(cits, 1) if c["status"] == "VERIFIED" and any(
        x["entry_index"] == i - 1 and (x.get("support") or {}).get("basis") == "abstract" for x in res["in_text"]["citations"]))
    for lang in ("vi", "en"):
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        ctx.route("**/*", route)
        pg = ctx.new_page()
        pg.goto(f"{base}/r/{job}?lang={lang}")
        pg.evaluate("document.querySelectorAll('details.group').forEach(d => d.open = true)")
        pg.evaluate("document.querySelectorAll('.details, .cite-list li').forEach(e => e.hidden = false)")
        # a compared card has the three parts, in the page's language
        card = pg.locator(f"#cites-{ver_n} .cite-card").filter(has=pg.locator(".cc-source")).first
        assert card.locator(".cc-essay .cite-text").count() == 1 and card.locator(".cc-source .cc-span").inner_text().strip()
        assert card.locator(".cc-score .support-bar .support-fill").count() == 1
        label = card.locator(".cc-score .cc-label").inner_text()
        prefix = ui_i18n.text("ht.muc", lang, diem="§").split("§")[0]
        assert label.startswith(prefix) and re.search(r"\d+/100", label), (lang, label)
        assert ui_i18n.text("ht.chu_thich", lang) in pg.locator(f"#detail-{ver_n}").inner_text()
        # the cleaned sentence: no citation marker left
        assert not re.search(r"\(\D*\d{4}\)", card.locator(".cc-essay .cite-text").inner_text())
        # a Fabricated source: not compared
        fab = pg.locator(f"#cites-{fab_n} .cite-card").first
        assert fab.locator(".cc-not-compared").inner_text() == ui_i18n.text("ht.ly_do.no_document", lang)
        assert fab.locator(".cc-score, .cc-source").count() == 0
        # 1.2.0: a source compared with its title only: the title and «no abstract — content not compared», no score, no bar
        tit_n = next(x["entry_index"] + 1 for x in res["in_text"]["citations"]
                     if (x.get("support") or {}).get("basis") == "title" and x["support"]["compared"])
        tit = pg.locator(f"#cites-{tit_n} .cite-card").filter(has=pg.locator('.cc-source[data-basis="title"]')).first
        assert tit.locator(".cc-title-only").inner_text() == ui_i18n.text("ht.ly_do.title_only", lang)
        assert tit.locator(".cc-score, .support-bar").count() == 0 and not re.search(r"\d+/100", tit.inner_text())
        assert tit.locator(".cc-source .cc-label").inner_text() == ui_i18n.text("ht.ten_bai", lang)
        # 1.2.0: a Google Scholar snippet (Russell & Norvig in the demo): its own label and note, no reference line
        sn_n = next(x["entry_index"] + 1 for x in res["in_text"]["citations"] if (x.get("support") or {}).get("basis") == "snippet")
        sn = pg.locator(f"#cites-{sn_n} .cite-card").filter(has=pg.locator('.cc-source[data-basis="snippet"]')).first
        assert sn.locator(".cc-source .cc-label").inner_text() == ui_i18n.text("ht.doan_scholar", lang)
        assert sn.locator(".cc-snippet").inner_text() == ui_i18n.text("ht.ghi_chu_scholar", lang)
        assert sn.locator(".support-bar").count() == 1 and sn.locator(".cc-ref").count() == 0
        # 1.2.0: the reference line under the bar, its numbers from the calibration file (not typed)
        ref = in_text_support.reference()
        assert card.locator(".cc-score .cc-ref").inner_text() == ui_i18n.text(
            "ht.tham_chieu", lang, ngau_nhien=ref["swapped_median"], that=ref["true_median"], so_bai=ref["papers"])
        # levels are off (ui.in_text_support.show_levels): no level word on a real card, no «low» line at the top
        assert pg.locator(".support-low-note").count() == 0
        assert all(ui_i18n.text(f"ht.muc.{lv}", lang) not in t for lv in ("high", "medium")
                   for t in pg.locator(f'#cites-{ver_n} .cc-score[data-level="none"] .cc-label').all_inner_texts())
        # a low level (only from an older result / the levels turned on; set in the JSON here): never red
        low = pg.locator(f'#cites-{low_n} .cc-score[data-level="low"]')
        assert low.count() == 1 and ui_i18n.text("ht.muc.low", lang) in low.inner_text()
        red = pg.evaluate(REDDISH, f'#cites-{low_n} .cc-score[data-level="low"], #cites-{low_n} .cc-score[data-level="low"] *')
        assert not red, (lang, red)
        # the low level does not move the source: same group as its verdict, «to review» count unchanged
        n_look = sum(1 for c in cits if c["status"] in NEED_LOOK)
        assert f"{n_look}/{len(cits)}" in pg.locator("#to-review").inner_text()
        assert pg.locator(f'details.group[data-group="ok"] #row-{low_n}').count() == 1
        ctx.close()


def run(base, jobs, results, browser):
    reqs = []
    res = results["result"]

    def route(r):
        url = r.request.url
        ok = url.startswith(base) or url.startswith(("data:", "blob:", "about:"))
        reqs.append((url, ok))
        return r.continue_() if ok else r.abort()

    cits = res["citations"]
    with_boxes = {n for n, c in enumerate(cits, 1) if c.get("pdf_boxes")}
    for lang in ("vi", "en"):
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        ctx.route("**/*", route)
        pg = ctx.new_page()
        # a + h. page title + h1, no internal codes
        for path in ("/", f"/r/{jobs['waiting']}", f"/r/{jobs['result']}", f"/r/{jobs['empty']}"):
            pg.goto(f"{base}{path}?lang={lang}")
            assert pg.title().strip() and pg.locator("h1").first.inner_text().strip(), (lang, path)
            assert pg.locator("html").get_attribute("lang") == lang
            text = pg.locator("body").inner_text()
            bad = [w for w in INTERNAL if re.search(rf"(?<![\w-]){w}(?![\w-])", text)]
            assert not bad, (lang, path, bad)
        pg.goto(f"{base}/r/{jobs['result']}?lang={lang}")
        _wait_pdf(pg)
        # b. groups + labels + icons
        for key, sts in GROUP.items():
            want = sum(1 for c in cits if c["status"] in sts)
            g = pg.locator(f'details.group[data-group="{key}"]')
            if not want:
                assert g.count() == 0, key
                continue
            assert int(g.locator("summary .count").inner_text()) == want == g.locator(".row").count(), (lang, key)
        pg.evaluate("document.querySelectorAll('details.group').forEach(d => d.open = true)")
        for n, c in enumerate(cits, 1):
            row = pg.locator(f"#row-{n}")
            assert row.locator(".verdict").inner_text().strip() == LABELS[lang][list(CLS).index(c["status"])], (lang, n)
            assert row.locator(".verdict svg use").count() == 1 and row.locator(".num-badge").inner_text() == str(n)
        # c. numbers on the highlights match the table, in the right verdict color
        nums = pg.evaluate("[...document.querySelectorAll('#essay-pages .num-badge')]"
                           ".map(e => [e.dataset.n, e.className, e.dataset.kind])")
        assert {int(x) for x, _, _ in nums} == with_boxes, (sorted({int(x) for x, _, _ in nums}), sorted(with_boxes))
        for x, cls, kind in nums:                  # 3F round 2: a citing sentence of a source not to review is neutral
            st = cits[int(x) - 1]["status"]
            assert ("cite" if kind == "cite" and st not in NEED_LOOK else CLS[st]) in cls.split(), (x, cls, kind)
        # f. pdf.js from static/vendor; built-in highlights aren't drawn over (the canvas only has black text on white)
        assert pg.evaluate("document.querySelectorAll('#essay-pages canvas').length") >= 1
        pg.evaluate("document.getElementById('essay').scrollTo(0, 1e6)")
        pg.wait_for_function("document.querySelectorAll('.pdf-page[data-drawn]').length === +document.getElementById('essay-pages').dataset.pageCount",
                             timeout=30000)
        assert pg.evaluate(COLOR_PIXELS) == 0, "a highlight already in the PDF was drawn over the page"
        # d. clicking a source in the table -> the essay scrolls to the right page and highlight
        for n in (9, 2):
            pg.locator(f"#row-{n}").click()
            pg.wait_for_timeout(700)
            c = cits[n - 1]
            sent = [b for b in c["pdf_boxes"] if b["kind"] == "sentence"]
            page = (sent or c["pdf_boxes"])[0]["page"]
            kind = "sentence" if sent else c["pdf_boxes"][0]["kind"]
            sel = f'#page-{page} .num-badge[data-n="{n}"][data-kind="{kind}"]'
            assert pg.locator(sel).count() == 1 and _in_view(pg, sel), (lang, n, sel)
            n_cite = sum(len(x["pdf_boxes"]) for x in res["in_text"]["citations"] if x["entry_index"] == n - 1
                         and x["kind"] in ("matched", "matched_raw") and x["pdf_boxes"] != [b for b in c["pdf_boxes"]
                                                                                           if b["kind"] == "sentence"])
            assert pg.locator(f'#essay-pages .hl.selected[data-n="{n}"]').count() == len(c["pdf_boxes"]) + n_cite  # 3F: + cite
            assert pg.locator(f"#row-{n}").get_attribute("aria-expanded") == "true" and pg.locator(f"#detail-{n}").is_visible()
        # e. clicking a highlight -> the table opens the right source
        pg.locator('#page-2 .hl[data-n="7"]').first.click()
        assert pg.locator("#row-7").get_attribute("aria-expanded") == "true" and pg.locator("#detail-7").is_visible()
        assert pg.locator("#row-9").get_attribute("aria-expanded") == "false"
        # g. keyboard
        pg.locator("#row-9").focus()
        pg.keyboard.press("ArrowDown")
        assert pg.evaluate("document.activeElement.id") == "row-10"
        pg.keyboard.press("ArrowUp")
        assert pg.evaluate("document.activeElement.id") == "row-9"
        pg.keyboard.press("Enter")
        assert pg.locator("#row-9").get_attribute("aria-expanded") == "true"
        ctx.close()
        run_in_text(base, jobs["in_text"], results["in_text"], browser, route, lang)     # l
    run_rubric(base, jobs["rubric"], browser, route)                                    # m
    run_badges(base, jobs["in_text"], browser, route)                                   # n
    run_support(base, jobs["in_text"], results["in_text"], browser, route)              # o
    # i. 390 px
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
    ctx.route("**/*", route)
    pg = ctx.new_page()
    for path in ("/", f"/r/{jobs['waiting']}", f"/r/{jobs['result']}", f"/r/{jobs['empty']}"):
        pg.goto(f"{base}{path}")
        assert pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"), path
    pg.goto(f"{base}/r/{jobs['result']}")
    assert pg.locator("#refs").is_visible() and not pg.locator("#essay").is_visible()
    pg.locator("#row-9").click()
    pg.locator('[data-view="9"]').click()
    _wait_pdf(pg)
    pg.wait_for_timeout(700)
    assert pg.locator("#essay").is_visible() and not pg.locator("#refs").is_visible() and pg.locator("#back").is_visible()
    assert _in_view(pg, '.num-badge[data-n="9"][data-kind="sentence"]')
    pg.locator("#back").click()
    assert pg.locator("#refs").is_visible() and not pg.locator("#essay").is_visible()
    ctx.close()
    # j. the «⋯» menu + the delete-confirmation dialog
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    ctx.route("**/*", route)
    pg = ctx.new_page()
    pg.goto(f"{base}/r/{jobs['result']}")
    assert not pg.locator("#delete-btn").is_visible()
    pg.locator("#menu-btn").click()
    assert pg.locator("#menu-btn").get_attribute("aria-expanded") == "true"
    pg.locator("#delete-btn").click()
    assert pg.locator("dialog#delete-dialog").is_visible()
    pg.locator("#delete-cancel").click()
    assert not pg.locator("dialog#delete-dialog").is_visible() and pg.url.endswith(jobs["result"])
    if not pg.locator("#delete-btn").is_visible():
        pg.locator("#menu-btn").click()
    pg.locator("#delete-btn").click()
    pg.locator("#delete-confirm").click()
    pg.wait_for_url(f"{base}/")
    assert "Đã xóa kết quả và bản PDF đã tô." in pg.locator("body").inner_text()
    ctx.close()
    return reqs


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIPPED: playwright isn't installed (requirements-dev.txt)")
        return 0
    up = tempfile.mkdtemp(prefix="test_ui_pw_")
    tmp = Path(tempfile.mkdtemp(prefix="test_ui_pw_tmp_"))
    port = _port()
    base = f"http://127.0.0.1:{port}"
    try:
        jobs, res = setup(up, tmp)
        serve(up, port)
        with sync_playwright() as p:
            browser, ch = launch(p)
            if browser is None:
                print("SKIPPED: no Microsoft Edge / Chrome available for Playwright")
                return 0
            with net_guard.block_external() as att:
                reqs = run(base, jobs, res, browser)
            browser.close()
        outside = sorted({u for u, ok in reqs if not ok})
        assert outside == [] and att == [], (outside, att)
        pdfjs = sorted({u.split("/static/vendor/pdfjs/")[1] for u, _ in reqs if "/static/vendor/pdfjs/" in u})
        assert "pdf.min.mjs" in pdfjs and "pdf.worker.min.mjs" in pdfjs, pdfjs                       # f
        assert not os.path.exists(Path(up) / "unified" / jobs["result"]), "the delete button must delete the job folder"
        print(f"a–k on {ch}: title + h1 on 4 pages × 2 languages, 3 groups + labels + icons, round badges match the table, "
              f"clicking a source -> scrolls to the highlight, clicking a highlight -> opens the source, pdf.js from "
              f"static/vendor ({len(pdfjs)} files), old highlights not drawn over, keyboard, no internal codes, 390 px, "
              f"menu + delete dialog; in-text links (2 modes, hidden «not yet matched» group, no mismatch / uncited, "
              f"sentence -> essay, AA contrast); rubric part with EN: no Vietnamese system text; margin badges inside the page; citing-sentence cards; {len(reqs)} browser requests, 0 outbound -- pass")
    finally:
        shutil.rmtree(up, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
