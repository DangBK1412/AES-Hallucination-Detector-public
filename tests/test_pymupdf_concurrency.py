# -*- coding: utf-8 -*-
"""
Reproduces the MuPDF multithreading bug: /compliance running while the /report and /scan routes convert PDF->Markdown
(pdf_to_markdown, using pymupdf4llm) on the SAME file.
Asserts: with the shared lock (pymupdf_lock.PYMUPDF_LOCK), the compliance result is STABLE across many runs (exactly
equal to a standalone run).
Control: the same scenario with the lock REMOVED — prints the number of mismatches to show the bug is real (not asserted:
the bug is probabilistic).
Deadlock check: a reentrant lock — a thread already holding the lock that calls pdf_to_markdown (which also locks) must not hang.
    python test_pymupdf_concurrency.py [--rounds N] [--real-report]
--real-report: also runs ONE REAL /report/scan (the AES pipeline + Ollama, with OpenAI calls for the background audit)
concurrently with /compliance.
"""
import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens a measurement/testing page (development mode, 2F-1)
import contextlib
import io
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-06: a temporary, self-cleaning upload folder; never writes to the real uploads/
import app as app_module  # noqa: E402
import compliance_web  # noqa: E402
import pdf_to_md  # noqa: E402
import pymupdf_lock  # noqa: E402
from checker import compliance_checks_v1 as cc  # noqa: E402
from checker import doc_type as dt  # noqa: E402
from checker import stream_profile_loader as spl  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "seeded" / "base.pdf"
client = app_module.app.test_client()
app_module.app.config["TESTING"] = True
ROUNDS = int(sys.argv[sys.argv.index("--rounds") + 1]) if "--rounds" in sys.argv else 6


def norm(findings):
    return json.dumps(findings, sort_keys=True, ensure_ascii=False)


def one_round(tmpdir):
    """One round: 2 pdf_to_markdown threads (like /report/scan and /scan) running in parallel with a /compliance job."""
    stop = threading.Event()

    def convert(k):
        while not stop.is_set():
            pdf_to_md.pdf_to_markdown(str(PDF), str(tmpdir / f"o{k}.md"))

    ths = [threading.Thread(target=convert, args=(k,), daemon=True) for k in range(2)]
    for t in ths:
        t.start()
    time.sleep(0.5)
    r = client.post("/compliance/scan", data={"file": (io.BytesIO(PDF.read_bytes()), "base.pdf")}, content_type="multipart/form-data")
    job = r.headers["Location"].rstrip("/").split("/")[-1]
    t0 = time.time()
    while time.time() - t0 < 300:
        s = client.get(f"/compliance/{job}/status").get_json()
        if s["status"] not in ("queued", "running"):
            break
        time.sleep(0.5)
    stop.set()
    for t in ths:
        t.join(timeout=120)
    assert s["status"] == "done", s
    return client.get(f"/compliance/{job}/result.json").get_json()["findings"]


def main():
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    # round 33b, task 2: /compliance now runs through the stream's rubric_path (no "stream" field chosen -> defaults to
    # the thesis stream, base.pdf doesn't match corpus_doc_type.json)
    base = cc.run_all(PDF, rubric_path=spl.rubric_path_for_stream(dt.STREAM_THESIS))
    # 0. reentrant lock: no deadlock when a thread already holding the lock calls a function that also needs it
    done = []
    with pymupdf_lock.PYMUPDF_LOCK:
        th = threading.Thread(target=lambda: (pdf_to_md.pdf_to_markdown(str(PDF), str(tmp / "r.md")), done.append(1)))
    with pymupdf_lock.PYMUPDF_LOCK:
        pdf_to_md.pdf_to_markdown(str(PDF), str(tmp / "re.md"))   # same thread, already holding the lock -> reentrant
    th.start()
    th.join(timeout=120)
    assert done, "pdf_to_markdown hung after the lock was released"
    print("  reentrant lock, no deadlock: OK")

    # 1. WITH the lock: stable
    bad = 0
    for i in range(ROUNDS):
        if norm(one_round(tmp)) != norm(base):
            bad += 1
    print(f"  WITH lock: {ROUNDS} rounds, {bad} mismatches")
    assert bad == 0, "the compliance result drifted even with the lock"

    # 2. lock REMOVED (control)
    saved = compliance_web._RUN_LOCK
    compliance_web._RUN_LOCK = contextlib.nullcontext()
    try:
        bad2 = 0
        for i in range(ROUNDS):
            try:
                if norm(one_round(tmp)) != norm(base):
                    bad2 += 1
            except Exception:
                bad2 += 1
        print(f"  lock REMOVED (control): {ROUNDS} rounds, {bad2} mismatches/errors")
    finally:
        compliance_web._RUN_LOCK = saved

    if "--real-report" in sys.argv:
        real_report_case(base)
    print("test_pymupdf_concurrency: pass")


def real_report_case(base):
    """One REAL /report/scan concurrently with /compliance on the same file."""
    res = {}

    def report():
        r = client.post("/report/scan", data={"file": (io.BytesIO(PDF.read_bytes()), "base.pdf"), "criterion": "", "section": ""},
                        content_type="multipart/form-data")
        res["report"] = r.status_code

    t = threading.Thread(target=report, daemon=True)
    t.start()
    time.sleep(3)
    got = []
    for _ in range(3):
        import tempfile
        got.append(norm(one_round(Path(tempfile.mkdtemp()))) == norm(base))
    t.join(timeout=900)
    print(f"  real concurrent /report/scan: report={res.get('report')}, compliance stable {sum(got)}/3")
    assert all(got)


if __name__ == "__main__":
    main()
