# -*- coding: utf-8 -*-
"""3F round 2 / 2b: the docs/img/in_text_{vi,en}.png, in_text_unmatched_{vi,en}.png and in_text_support_{vi,en}.png
screenshots of the result page, from the self-authored
in-text demo (tests/fixtures/demo_in_text.pdf, recorded lookups replayed, no network; same setup as
tests/test_ui_playwright.py). Shows: «show every citing sentence», one source's details with its citing sentences
(«+N more» opened, one clicked -> the essay scrolled to it) and the «not yet matched» group switched on.
    python tests/shoot_in_text_screens.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests import net_guard  # noqa: E402
from tests import test_ui_playwright as ui  # noqa: E402

OUT = ROOT / "docs" / "img"


SETTLED = """() => new Promise(res => requestAnimationFrame(() => requestAnimationFrame(() => {
    const ess = document.getElementById('essay').getBoundingClientRect();
    const vis = [...document.querySelectorAll('.pdf-page')].filter(p => { const r = p.getBoundingClientRect();
      return r.bottom > ess.top && r.top < ess.bottom; });
    res(vis.every(p => p.dataset.drawn)); })))"""


def shot(pg, path):
    pg.wait_for_function(SETTLED, timeout=30000)
    pg.wait_for_timeout(800)
    pg.screenshot(path=str(path))


def main():
    from playwright.sync_api import sync_playwright
    up = tempfile.mkdtemp(prefix="shoot_in_text_")
    tmp = Path(tempfile.mkdtemp(prefix="shoot_in_text_tmp_"))
    port = ui._port()
    base = f"http://127.0.0.1:{port}"
    outside = []
    try:
        ui.mark_low_support = lambda res_it: None       # the screenshots show the release as it is: no level (levels off)
        jobs, results = ui.setup(up, tmp)
        res = results["in_text"]
        cits = res["citations"]
        linked = [c for c in res["in_text"]["citations"] if c["kind"] in ("matched", "matched_raw") and c["pdf_boxes"]]
        n = next(i for i, c in enumerate(cits, 1) if c["status"] == "VERIFIED"
                 and len({x["sentence"] for x in linked if x["entry_index"] == i - 1}) >= 2)
        ui.serve(up, port)
        with sync_playwright() as p, net_guard.block_external() as att:
            # 1.2.0: software rendering — on this machine's GPU the headless browser's canvas showed broken glyphs at random
            # places («Kecursive», «writin_»): the pdf.js canvas itself had the bad pixels, gone with --disable-gpu
            browser = p.chromium.launch(channel="msedge", args=["--disable-gpu"])
            for lang in ("vi", "en"):
                # 1.2.0: no smooth scrolling, and each shot waits until the visible PDF pages are painted — a shot taken
                # while pdf.js was still repainting after a scroll showed broken glyphs («Kecursive», «writin_»)
                ctx = browser.new_context(viewport={"width": 1366, "height": 900}, reduced_motion="reduce")

                def route(r):
                    ok = r.request.url.startswith((base, "data:", "blob:", "about:"))
                    if not ok:
                        outside.append(r.request.url)
                    return r.continue_() if ok else r.abort()
                ctx.route("**/*", route)
                pg = ctx.new_page()
                pg.goto(f"{base}/r/{jobs['in_text']}?lang={lang}")
                ui._wait_pdf(pg)
                # 1. the default mode, the «not yet matched» group switched on and opened
                pg.locator("#show-unmatched").check()
                pg.locator("#unmatched summary").click()
                pg.locator("#unmatched").evaluate("e => e.scrollIntoView({block: 'end'})")
                pg.wait_for_timeout(400)
                shot(pg, OUT / f"in_text_unmatched_{lang}.png")
                # 2. «show every citing sentence», one source's citing sentences, the second one clicked
                pg.locator('input[name="cite-mode"][value="all"]').check()
                pg.evaluate("document.querySelectorAll('details.group').forEach(d => d.open = true)")
                pg.locator(f"#row-{n}").click()
                pg.locator(f"#detail-{n} .cite-more").click()
                pg.locator(f"#cites-{n} li").nth(1).locator(".cite-link").click()
                pg.wait_for_timeout(1200)
                pg.locator(f"#detail-{n} .cites").evaluate("e => e.scrollIntoView({block: 'center'})")
                pg.wait_for_timeout(400)
                shot(pg, OUT / f"in_text_{lang}.png")
                # 3. (round 2b) the citing-sentence cards of a source compared with its abstract (Vaswani et al.)
                v = next(i for i, c in enumerate(cits, 1) if (c["title"] or "").startswith("Attention is all"))
                pg.locator(f"#row-{v}").click()
                if pg.locator(f"#detail-{v} .cite-more").count():
                    pg.locator(f"#detail-{v} .cite-more").click()
                pg.locator(f"#detail-{v} .cites").evaluate("e => e.scrollIntoView({block: 'center'})")
                pg.wait_for_timeout(400)
                shot(pg, OUT / f"in_text_support_{lang}.png")
                ctx.close()
            browser.close()
        assert outside == [] and att == [], (outside, att)
        print("saved docs/img/in_text_{vi,en}.png, in_text_unmatched_{vi,en}.png, in_text_support_{vi,en}.png; source", n,
              "; 0 outbound")
    finally:
        shutil.rmtree(up, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
