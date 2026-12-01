# -*- coding: utf-8 -*-
"""3A-3 task 1: tests for features that DIDN'T have their own test yet. Self-authored documents/responses, under net_guard (0 outbound connections).
    python eval/test_features_3a3.py
  a. uploading a DOCX rubric and a PDF rubric through the unified UI (POST /run): the job finishes, the «Content
     (rubric)» section is present; the rubric reader extracts the right text from the self-authored DOCX/PDF (the
     rubric interpretation is FAKED so Ollama isn't needed)
  b. searching arXiv by TITLE: verifier.search_arxiv correctly parses a sample Atom response (self-authored) ->
     title, author, year
  c. splitting a reference list BY LINE (one entry per line, unnumbered, APA style) -> the right entry count
"""
import contextlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import docx  # noqa: E402
import fitz  # noqa: E402
import requests  # noqa: E402
from flask import Flask  # noqa: E402

import rubric_web  # noqa: E402
import unified_web  # noqa: E402
import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from tests.test_run_context import _fake_interp  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="test_features_3a3_"))
PDF = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
RUBRIC_LINE = "Criterion 1: The report cites every source it relies on."


def _rubric_docx(p):
    d = docx.Document()
    d.add_paragraph("Self-written rubric for testing")
    d.add_paragraph(RUBRIC_LINE)
    d.save(str(p))
    return p


def _rubric_pdf(p):
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 80), "Self-written rubric for testing", fontsize=12)
    pg.insert_text((72, 110), RUBRIC_LINE, fontsize=12)
    doc.save(str(p))
    doc.close()
    return p


def test_a_rubric_docx_and_pdf_upload():
    from checker.rubric_office_reader import read_docx
    from checker.rubric_pdf_reader import extract_rubric
    dx, pf = _rubric_docx(TMP / "rubric.docx"), _rubric_pdf(TMP / "rubric.pdf")
    got_docx = " ".join(p.get("text", "") for p in read_docx(dx)["pages"])
    got_pdf = " ".join(p.get("text", "") for p in extract_rubric(pf)["pages"])
    assert RUBRIC_LINE in got_docx and RUBRIC_LINE in got_pdf, (got_docx[:200], got_pdf[:200])
    upload = str(TMP / "u")
    app = Flask("t3a3", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
    app.secret_key = "t"
    app.config["TESTING"] = True
    app.context_processor(lambda: {"lab_mode": False})
    rubric_web.register(app, upload)
    unified_web.register(app, upload)
    client = app.test_client()
    orig = ri.get_or_build
    ri.get_or_build = lambda *a, **k: (_fake_interp(), "test (fake interpretation)")
    try:
        for rub in (dx, pf):
            with net_guard.block_external() as att, contextlib.redirect_stdout(io.StringIO()):
                with open(PDF, "rb") as f, open(rub, "rb") as g:
                    r = client.post("/run", data={"pdf": (f, "demo.pdf"), "rubric": (g, rub.name)},
                                    content_type="multipart/form-data")
                job = r.headers["Location"].rstrip("/").split("/r/")[1]
                t0 = time.time()
                while time.time() - t0 < 600:
                    st = client.get(f"/r/{job}/status").get_json()
                    if st["status"] in ("done", "error"):
                        break
                    time.sleep(0.5)
            assert att == [] and st["status"] == "done" and st["steps"]["content"]["state"] == "xong", (rub.name, st)
            data = client.get(f"/r/{job}.json").get_json()
            assert data["content"]["rubric_used"] and data["run"]["files"]["rubric"] == rub.name
            assert "Content (rubric)" in client.get(f"/r/{job}?lang=en").get_data(as_text=True)    # 3C: English mode
            assert "Nội dung theo rubric" in client.get(f"/r/{job}?lang=vi").get_data(as_text=True)
            assert not any(n.startswith("rubric") for n in os.listdir(os.path.join(upload, "unified", job)))  # deleted
    finally:
        ri.get_or_build = orig
    print("a. rubric DOCX + PDF: text read correctly; upload via /run -> job finishes, Content (rubric) section present, rubric file deleted -- pass")


ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2101.00001v2</id>
    <published>2021-01-04T00:00:00Z</published>
    <title>A Self-Written Placeholder Title for Parser Testing</title>
    <summary>Placeholder abstract sentence one. Placeholder abstract sentence two.</summary>
    <author><name>Ada Example</name></author>
    <author><name>Bo Sample</name></author>
  </entry>
</feed>"""


def test_b_arxiv_title_search_parsing():
    class R:
        status_code = 200
        text = ATOM

        def raise_for_status(self):
            pass
    saved = (verifier._request_with_backoff, verifier._get_cache_collection)
    verifier._request_with_backoff = lambda *a, **k: R()
    verifier._get_cache_collection = lambda: None
    try:
        with net_guard.block_external() as att:
            out = verifier.search_arxiv("A Self-Written Placeholder Title for Parser Testing")
    finally:
        verifier._request_with_backoff, verifier._get_cache_collection = saved
    assert att == [] and len(out) == 1, out
    c = out[0]
    assert c["title"] == "A Self-Written Placeholder Title for Parser Testing" and c["source"] == "arXiv"
    assert c.get("year") == 2021 and c.get("authors") and "Example" in " ".join(c["authors"]), c
    print(f"b. searching arXiv by title: parses the Atom response -> «{c['title'][:30]}…», {c['authors']}, {c['year']} -- pass")


def test_c_line_per_entry_split():
    from citation_extractor import parse_references
    md = "\n".join([
        "# REFERENCES", "",
        "Example, A. (2019). First self-written placeholder title. Journal of Tests, 1(1), 1-10.",
        "Sample, B., & Case, C. (2020). Second self-written placeholder title. Journal of Tests, 2(1), 11-20.",
        "Trial, D. (2021). Third self-written placeholder title. In Proceedings of the Test Conference (pp. 1-9).",
        "Probe, E. (2022). Fourth self-written placeholder title (2nd ed.). Test Press.",
    ])
    with net_guard.block_external():
        refs = parse_references(md, repair=True)
    assert len(refs) == 4, [r.get("raw") for r in refs]
    assert [r.get("year") for r in refs] == ["2019", "2020", "2021", "2022"], [r.get("year") for r in refs]
    print("c. split by line: 4 entries, correct years -- pass")


if __name__ == "__main__":
    test_a_rubric_docx_and_pdf_upload()
    test_b_arxiv_title_search_parsing()
    test_c_line_per_entry_split()
    print("ALL PASS")
