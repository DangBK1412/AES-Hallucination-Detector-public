# -*- coding: utf-8 -*-
"""1.2.0: the docs/img/result_rubric_ai_vi.png and result_rubric_ai_en.png screenshots (docs/LLM_RUBRIC_OUTPUT.md): the
self-authored demo essay + the self-authored demo rubric (tests/fixtures/demo_rubric.xlsx) read by the LOCAL Ollama model
(answers cached on disk in eval_scratch/ollama_call_cache.json), source lookups replayed
(tests/fixtures/demo_essay_responses.json), AI comments replayed (tests/fixtures/demo_essay_ai_responses.json, no
OpenAI call); the browser requests nothing outside 127.0.0.1. Needs Ollama running.
    python tests/shoot_rubric_screens.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["CITATION_AI_REPLAY"] = str(ROOT / "tests" / "fixtures" / "demo_essay_ai_responses.json")
from checker import lookup_replay  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests import net_guard  # noqa: E402
from tests import test_ui_playwright as ui  # noqa: E402
import unified_web  # noqa: E402

OUT = ROOT / "docs" / "img"


def main():
    from playwright.sync_api import sync_playwright
    up = tempfile.mkdtemp(prefix="shoot_rubric_")
    tmp = Path(tempfile.mkdtemp(prefix="shoot_rubric_tmp_"))
    port = ui._port()
    base = f"http://127.0.0.1:{port}"
    outside = []
    try:
        with lookup_replay.replay(str(ROOT / "tests/fixtures/demo_essay_responses.json")), \
                contextlib.redirect_stdout(io.StringIO()):
            res = run_unified(ROOT / "tests/fixtures/demo_essay.pdf", ROOT / "tests/fixtures/demo_rubric.xlsx",
                              online_lookup=True, external_ai=True, ai_consent=True,
                              annotated_pdf=tmp / unified_web.ANNOTATED_NAME, job_dir=str(tmp))
        assert res["content"]["status"] == "done" and res["ai_comment"]["status"] == "done", (res["content"]["status"],
                                                                                            res["ai_comment"]["status"])
        job, d = ui._put(up, res, {"pdf": "demo_essay.pdf", "rubric": "demo_rubric.xlsx"})
        shutil.copy(tmp / unified_web.ANNOTATED_NAME, d / unified_web.ANNOTATED_NAME)
        ui.serve(up, port)
        with sync_playwright() as p, net_guard.block_external() as att:
            browser, _ch = ui.launch(p)
            for lang in ("vi", "en"):
                ctx = browser.new_context(viewport={"width": 1440, "height": 2300})

                def route(r):
                    ok = r.request.url.startswith((base, "data:", "blob:", "about:"))
                    if not ok:
                        outside.append(r.request.url)
                    return r.continue_() if ok else r.abort()
                ctx.route("**/*", route)
                pg = ctx.new_page()
                pg.goto(f"{base}/r/{job}?lang={lang}")
                ui._wait_pdf(pg)
                pg.evaluate("document.querySelectorAll('details.group').forEach(d => d.open = d.dataset.group === 'other')")
                pg.locator('details.group[data-group="other"]').evaluate("e => e.scrollIntoView({block: 'start'})")
                pg.wait_for_timeout(800)
                pg.screenshot(path=str(OUT / f"result_rubric_ai_{lang}.png"))
                ctx.close()
            browser.close()
        assert outside == [] and att == [], (outside, att)
        print(f"saved docs/img/result_rubric_ai_{{vi,en}}.png; S̄ {res['overview']['citation_score']}, "
              f"{len(res['content']['rows'])} rubric rows, {len(res['ai_comment']['items'])} AI items; 0 outbound")
    finally:
        shutil.rmtree(up, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
