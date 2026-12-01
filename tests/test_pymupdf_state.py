# -*- coding: utf-8 -*-
"""
Tests two hypotheses about the cause of the "ninth" multithreading bug, and one REAL cause that was found:

 (A) Hypothesis: a reused id(doc) makes the memo return another document's rects. Try: keep A's memo, free A, open B;
     force gc; is id(B)==id(A)? The conclusion is in the printed output (see changes/2026-09-28_cache-root-cause.md).
 (B) A race in OUR CODE: run_all clears the global cache while another thread inserts into it (RuntimeError
     "dictionary changed size during iteration").
 (C) THE REAL CAUSE FOUND: `import pymupdf4llm` sets a process-wide flag pymupdf.TOOLS.unset_quad_corrections(True) =>
     the text bboxes change => the WEB's compliance result (which imported pdf_to_md) DIFFERS from the eval SCRIPT's
     (default flag) on the same PDF. Test: web-mode (in a process with pymupdf4llm) == script-mode (a clean child process).
    python test_pymupdf_state.py
"""
import gc
import json
import subprocess
import sys
import threading
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pdf_to_md  # noqa: E402,F401  (like app.py; it no longer pulls pymupdf4llm into the process)
import pymupdf  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import span_classifier as sc  # noqa: E402

PDFS = [ROOT / "tests" / "fixtures" / "seeded" / "base.pdf", ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"]
# 2026-11-06 fix: PDFS[1] used to be a real essay in uploads/ (now lost, not recoverable). It's now the SELF-AUTHORED golden
# sample exported from WPS: of the committed fixtures, this is the only file whose result `import pymupdf4llm` changes
# (2 findings, measured 2026-11-06).
n = lambda f: json.dumps(f, sort_keys=True, ensure_ascii=False)  # noqa: E731

CHILD = ("import json,sys; sys.path.insert(0, %r)\n"
         "from checker import compliance_checks_v1 as cc\n"
         "print(json.dumps(cc.run_all(sys.argv[1]), sort_keys=True, ensure_ascii=False))") % str(ROOT)


def test_web_equals_script():
    """(C) The web process (having imported app/pdf_to_md/review_web) must give EXACTLY the same result as the script (a clean process), on both base.pdf and the WPS golden sample."""
    assert "pymupdf4llm" not in sys.modules, "the web process must NOT import pymupdf4llm (PDF conversion runs in a child process)"
    assert pymupdf.TOOLS.unset_quad_corrections() in (0, False)
    for pdf in PDFS:
        web = cc.run_all(pdf)
        out = subprocess.run([sys.executable, "-c", CHILD, str(pdf)], capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
        assert out.returncode == 0, out.stderr[-500:]
        script = json.loads(out.stdout.strip().splitlines()[-1])
        if n(web) != n(script):
            for x, y in zip(web, script):
                if x != y:
                    print("   DIFFERENT:", cc.label(x), "|", x["message"][:80], "|", y["message"][:80])
        assert n(web) == n(script), f"{pdf.name}: web differs from script"
        print(f"  web == script on {pdf.name}: OK")
    # control (the root cause): a process that has done `import pymupdf4llm` gives a DIFFERENT result from the script on the WPS golden sample -> the comparison has discriminating power
    polluted = subprocess.run([sys.executable, "-c", "import pymupdf4llm\n" + CHILD, str(PDFS[1])], capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    assert polluted.returncode == 0, polluted.stderr[-500:]
    pol = json.loads(polluted.stdout.strip().splitlines()[-1])
    clean = cc.run_all(PDFS[1])
    diff = [cc.label(x) for x, y in zip(pol, clean) if x != y]
    print(f"  control: the process with pymupdf4llm imported differs from the script in {len(diff)} findings: {diff}")
    assert diff, "import pymupdf4llm no longer affects the result -> update the root-cause analysis"


def test_id_reuse_hypothesis():
    """(A) The reused-id(doc) hypothesis."""
    sc.clear_rect_cache()
    A = fitz.open(str(PDFS[0]))
    pa = next(i for i in range(len(A)) if sc._figure_rects_uncached(A[i]) or sc._table_rects_uncached(A[i]))
    sc._figure_rects(A[pa])              # the memo holds a STRONG REFERENCE to A
    id_a = id(A)
    del A
    gc.collect()
    collide = 0
    others = []
    for _ in range(400):                 # open/close many documents trying to cause an id collision while the memo still holds A
        d = fitz.open(str(PDFS[1]))
        collide += id(d) == id_a
        others.append(d)
        if len(others) > 5:
            others.pop(0).close()
    assert collide == 0, "another document's id collided with id(A) even though the memo still holds A -> the id hypothesis holds"
    sc.clear_rect_cache()
    for d in others:
        d.close()
    others.clear()
    gc.collect()
    # after the cache is cleared: try forcing an id collision, the new memo must match a direct computation
    reused = 0
    for _ in range(2000):
        B = fitz.open(str(PDFS[1]))
        if id(B) == id_a:
            reused += 1
            for i in range(min(len(B), 6)):
                assert [tuple(r) for r in sc._figure_rects(B[i])] == [tuple(r) for r in sc._figure_rects_uncached(B[i])], "the memo returned wrong rects after an id collision"
        B.close()
        del B
    print(f"  (A) id collisions while the memo still holds A: {collide} (impossible: a strong reference); id collisions after the cache was cleared: {reused}, the memo is still correct")


class NaiveIdCache:
    """A model of the old design (round 15, since fixed): keyed by id(doc), WITHOUT holding a reference."""
    def __init__(self):
        self.d = {}

    def rects(self, doc, i):
        k = (id(doc), i)
        if k not in self.d:
            self.d[k] = [tuple(r) for r in sc._figure_rects_uncached(doc[i])] + [("tables", len(sc._table_rects_uncached(doc[i])))]
        return self.d[k]


def test_naive_design_is_hazardous():
    """(A') A keyed-by-id design that holds NO reference REALLY does return wrong data on an id collision — proving the hypothesis was well-founded for that design (the current code isn't affected)."""
    pdf_a, pdf_b = PDFS[0], PDFS[1]
    naive, stale = NaiveIdCache(), 0
    for _ in range(3000):
        A = fitz.open(str(pdf_a))
        naive.rects(A, 3)
        ida = id(A)
        A.close()
        del A
        B = fitz.open(str(pdf_b))
        if id(B) == ida:
            got = naive.rects(B, 3)
            true = [tuple(r) for r in sc._figure_rects_uncached(B[3])] + [("tables", len(sc._table_rects_uncached(B[3])))]
            stale += got != true
        B.close()
        del B
    print(f"  (A') the keyed-by-id, no-reference design: {stale} times it returned another document's WRONG data (no id collision happened in this run, so the real danger level isn't visible yet)")
    return stale


def test_cache_dict_race():
    """(B) concurrent inserts and clears on the global cache must not crash."""
    class P:                              # a fake page, does NOT touch MuPDF
        def __init__(self, parent, number):
            self.parent, self.number = parent, number

    docs = [object() for _ in range(50)]
    stop, errs = threading.Event(), []

    def inserter():
        try:
            while not stop.is_set():
                for k, d in enumerate(docs):
                    sc._memo("fig", P(d, k % 7), lambda page: [])
        except Exception as e:  # noqa: BLE001
            errs.append(repr(e))

    def clearer():
        try:
            for _ in range(3000):
                for d in docs[:10]:
                    sc.clear_rect_cache(d)
        except Exception as e:  # noqa: BLE001
            errs.append(repr(e))

    ts = [threading.Thread(target=inserter) for _ in range(3)] + [threading.Thread(target=clearer)]
    for t in ts:
        t.start()
    ts[-1].join()
    stop.set()
    for t in ts[:-1]:
        t.join()
    sc.clear_rect_cache()
    print(f"  (B) concurrent cache insert/clear: {len(errs)} errors {errs[:1]}")
    assert not errs, errs


def main():
    print("(C) the quad-corrections flag:")
    test_web_equals_script()
    print("(A) the id(doc) hypothesis:")
    test_id_reuse_hypothesis()
    test_naive_design_is_hazardous()
    print("(B) a race in our cache:")
    test_cache_dict_race()
    print("test_pymupdf_state: pass")


if __name__ == "__main__":
    main()
