# -*- coding: utf-8 -*-
"""3B-3: the unified flow (checker/unified_run.run_unified) + the shared JSON (eval/unified_schema.validate). Only uses a
self-authored fixture (eval/fixtures/golden_thesis_2026-09-24.pdf), a fake rubric interpretation (no LLM, like
eval/test_run_context.py), every online lookup replaced with a fake; all under eval/net_guard (0 outbound connections).
    python eval/test_unified_run.py
  a. no rubric: 0 LLM calls, content.rubric_used = false
  b. lookup off: 0 network, every entry UNVERIFIABLE, the score matches /scan (the real route, "lookup off" ticked)
  c. lookup on but Crossref/arXiv/Scholar/link-checking are fakes: per-entry status, score and S̄ identical to /scan
  d. with a rubric: content.rows correspond 1–1 with run_check, same verdicts
  e. pdf_to_markdown only once, even with a rubric
  f. validate passes in every case (including an early stop for no text layer); ai_comment.items empty, no OpenAI call
"""
import contextlib
import io
import os
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/
os.environ.setdefault("CITATION_LAB", "1")            # /scan is the testing-page route (2F-1) — the test compares against it
import pdf_to_md  # noqa: E402
import verifier  # noqa: E402
from tests import net_guard  # noqa: E402
from checker import ollama_local as ol  # noqa: E402
from checker import one_step_check as osc  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker.run_context import RunContext  # noqa: E402
from tests.test_run_context import _fake_interp  # noqa: E402
from checker.unified_run import run_unified  # noqa: E402
from tests.unified_schema import validate  # noqa: E402

PDF = ROOT / "tests" / "fixtures" / "golden_thesis_2026-09-24.pdf"
DEPT_RUBRIC = ROOT / "uploads" / "0eb81ac14b0a42aa80e6300162875309_rubric.xlsx"   # the department-504091 rubric (not committed)
RUBRIC = DEPT_RUBRIC if DEPT_RUBRIC.is_file() else Path("rubric-gia.xlsx")          # the interpretation is FAKE -> the file isn't read


@contextlib.contextmanager
def _patched(obj, name, new):
    old = getattr(obj, name)
    setattr(obj, name, new)
    try:
        yield
    finally:
        setattr(obj, name, old)


@contextlib.contextmanager
def _llm_spy():
    """Counts every LLM call: checker/ollama_local.call, the ollama client (chat/generate), and OpenAI client creation if the library exists."""
    calls = []
    with contextlib.ExitStack() as st:
        orig_call = ol.call
        st.enter_context(_patched(ol, "call", lambda *a, **k: calls.append("ol.call") or orig_call(*a, **k)))
        for meth in ("chat", "generate"):
            if hasattr(ol._client, meth):
                st.enter_context(_patched(ol._client, meth, lambda *a, _m=meth, **k: calls.append(f"ollama.{_m}")))
        import ollama
        for meth in ("chat", "generate"):
            if hasattr(ollama, meth):
                st.enter_context(_patched(ollama, meth, lambda *a, _m=meth, **k: calls.append(f"ollama.{_m}")))
        try:
            import openai
            for cls in ("OpenAI", "AsyncOpenAI"):
                if hasattr(openai, cls):
                    st.enter_context(_patched(openai, cls, lambda *a, _c=cls, **k: calls.append(f"openai.{_c}")))
        except ImportError:
            pass
        yield calls


@contextlib.contextmanager
def _p2m_spy():
    calls = []
    orig = pdf_to_md.pdf_to_markdown
    with _patched(pdf_to_md, "pdf_to_markdown", lambda *a, **k: calls.append(a) or orig(*a, **k)):
        yield calls


def _fake_lookup():
    """A fake lookup, deterministic by the query text: 1/3 match the title (with an abstract), 1/3 a mismatched title, 1/3 not found."""
    def crossref(q, rows=8):
        mode = zlib.crc32(q.encode("utf-8")) % 3
        if mode == 0:
            return [{"title": q, "source": "CrossRef", "url": "https://example.invalid/a",
                     "abstract": "Nghiên cứu về doanh nghiệp, quản trị và pháp luật " + q}]
        if mode == 1:
            return [{"title": " ".join(q.split()[: max(1, len(q.split()) // 2)]) + " tổng quan khác",
                     "source": "CrossRef", "url": None, "abstract": ""}]
        return []
    st = contextlib.ExitStack()
    st.enter_context(_patched(verifier, "search_crossref", crossref))
    st.enter_context(_patched(verifier, "search_arxiv", lambda q, max_results=8: []))
    st.enter_context(_patched(verifier, "search_google_scholar", lambda q, num_results=8: []))
    st.enter_context(_patched(verifier, "check_link_alive", lambda url: True))
    # 3A-2: looking up by DOI / arXiv id is also a lookup -> simulated (no record), no network / cache call
    st.enter_context(_patched(verifier, "lookup_crossref_doi", lambda doi: []))
    st.enter_context(_patched(verifier, "lookup_arxiv_id", lambda arxiv_id: []))
    return st


def _default_scan_form():
    """The quality-score weight/on-off fields EXACTLY as in the page's default form (templates/index.html): a checkbox with
    'checked' -> sends 'on', a number field -> sends its value. (A missing checkbox = the user unticked it = the criterion
    is off, so it must be sent the way a browser would.)"""
    import re
    html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    form = {}
    for tag in re.findall(r"<input[^>]*name=\"qs_[^\"]+\"[^>]*>", html):
        name = re.search(r'name="([^"]+)"', tag).group(1)
        if 'type="checkbox"' in tag:
            if re.search(r"\bchecked\b", tag):
                form[name] = "on"
        else:
            form[name] = re.search(r'value="([^"]*)"', tag).group(1)
    assert len(form) == 8, form
    return form


def _scan_route(disable_lookup):
    """Runs the REAL /scan route (app.py) with the fixture and the page's default form; writes to a temp folder; captures
    the variables passed to result.html."""
    import app as app_module
    got = {}
    tmp = tempfile.mkdtemp(prefix="test_unified_scan_")
    with contextlib.ExitStack() as st:
        st.enter_context(_patched(app_module, "OUTPUT_FOLDER", tmp))
        st.enter_context(_patched(app_module, "LOG_FOLDER", tmp))
        st.enter_context(_patched(app_module, "render_template", lambda name, **kw: got.update(kw) or "ok"))
        old_up = app_module.app.config["UPLOAD_FOLDER"]
        app_module.app.config["UPLOAD_FOLDER"] = tmp
        try:
            data = dict(_default_scan_form(), file=(open(PDF, "rb"), PDF.name))
            if disable_lookup:
                data["disable_crossref"] = "1"
            r = app_module.app.test_client().post("/scan", data=data, content_type="multipart/form-data")
            data["file"][0].close()
        finally:
            app_module.app.config["UPLOAD_FOLDER"] = old_up
    assert r.status_code == 200 and "results" in got, (r.status_code, list(got))
    return got


def _same_as_scan(res, scan):
    sr = scan["results"]
    assert [c["raw"] for c in res["citations"]] == [x["raw"] for x in sr]
    assert [c["status"] for c in res["citations"]] == [x["status"] for x in sr]
    assert [c["score"] for c in res["citations"]] == [x["quality_score"] for x in sr]
    assert [c["breakdown"] for c in res["citations"]] == [x["quality_breakdown"] for x in sr]
    assert [c["in_body"] for c in res["citations"]] == [x["in_body_cited"] for x in sr]
    assert res["overview"]["citation_score"] == scan["reflist_summary"]["avg_quality_score"]
    assert res["overview"]["in_body_rate"] == scan["reflist_summary"]["in_body_rate"]
    assert res["overview"]["n_refs"] == scan["reflist_summary"]["n"]


def _quiet():
    return contextlib.redirect_stdout(io.StringIO())


def test_a_no_rubric_no_llm():
    with _llm_spy() as llm, net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, online_lookup=False)
    validate(res)
    assert llm == [], llm
    assert att == [], att
    assert res["content"] == {"rubric_used": False, "rows": []}
    assert res["run"]["models"] == {"content": None, "ai_comment": None}
    print(f"a. no rubric: 0 LLM calls, content.rubric_used=false -- pass ({res['overview']['n_refs']} entries)")
    return res


def test_b_offline_matches_scan():
    events = []
    with net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, online_lookup=False, progress=events.append)
        scan = _scan_route(disable_lookup=True)
    validate(res)
    assert att == [], att
    assert res["citations"] and all(c["status"] == "UNVERIFIABLE" for c in res["citations"])
    assert res["overview"]["status_counts"]["UNVERIFIABLE"] == len(res["citations"])
    _same_as_scan(res, scan)
    n = len(res["citations"])
    assert [e["done"] for e in events if e["step"] == "verify" and e["phase"] == "progress"] == list(range(1, n + 1))
    assert [(e["step"], e["phase"]) for e in events if e["phase"] != "progress"] == \
        [(s, p) for s in ("text_layer", "extract", "references", "verify", "score", "ai_comment", "annotate")
         for p in ("start", "end")]
    assert set(res["run"]["seconds"]) == {"text_layer", "extract", "references", "verify", "score", "annotate", "content",
                                          "ai_comment"}
    assert res["run"]["seconds"]["content"] == 0.0 and res["run"]["seconds"]["extract"] > 0
    print(f"b. lookup off: 0 network, {n}/{n} UNVERIFIABLE, S̄={res['overview']['citation_score']} = /scan -- pass")


def test_c_mocked_lookup_matches_scan():
    with _fake_lookup(), net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, online_lookup=True)
        scan = _scan_route(disable_lookup=False)
    validate(res)
    assert att == [], att
    _same_as_scan(res, scan)
    counts = {k: v for k, v in res["overview"]["status_counts"].items() if v}
    # 3A-2: expected results under the new rules. The 3 entries that used to be HALLUCINATED (no candidate / best
    # candidate < 60) are now NOT_FOUND (rule C.1; existence 0.3, no cap at 10) -> S̄ 47 -> 58. The fake candidates have no
    # author / year, so rules C.3 / C.4 don't apply; no HALLUCINATED remains.
    # 3B-4b task 4: the Smith (2010) entry now HAS a citing sentence ("Smith (2010) …", narrative form) -> semantically
    # compared against the fake lookup's FAKE abstract (one generic sentence, 23% match < 0.55) -> SUSPICIOUS; S̄ 58 -> 54.
    # 3B-8 batch 1: raw no longer has the leading «- » ->
    #   (1) the first author's surname is recognized -> the (fake) Crossref query adds the surname -> the fake lookup
    #       returns a different candidate: Tran (2016) NEEDS_VERIFICATION -> VERIFIED; Smith (2010) SUSPICIOUS -> NOT_FOUND;
    #   (2) the in-body citing sentence is found by author surname -> compared semantically against the FAKE abstract
    #       (a generic sentence): Duddle (2009) NEEDS_VERIFICATION -> SUSPICIOUS; Simon et al. (2009) NOT_FOUND -> SUSPICIOUS;
    #   (3) the «starts with the author» format check no longer wrongly fails. S̄ 54 -> 62.
    # 3B-8 batch 2 (f): a low semantic score no longer lowers to SUSPICIOUS on its own -> Duddle (2009), Simon et al.
    #   (2009): S -> V (only the note «the citing sentence may not closely match the source content»). S̄ 62 -> 68.
    # 3A-7 (v2) fix 5: the fake candidates have NO author and NO year -> a title-matching record with nothing to compare the
    #   entry's author against is no longer «Verified» but «Needs verification»: Duddle (2009), Simon et al. (2009),
    #   Tran (2016) V -> NV. The legal-document entry has no person author of its own -> stays VERIFIED. S̄ 68 -> 63.
    assert counts == {"VERIFIED": 1, "NEEDS_VERIFICATION": 5, "NOT_FOUND": 3}, counts
    assert res["overview"]["citation_score"] == 63, res["overview"]["citation_score"]
    assert all(c["author_year_match"]["author"] is None for c in res["citations"])
    nf = [c for c in res["citations"] if c["status"] == "NOT_FOUND"]
    assert all(c["score"] > 10 for c in nf), [c["score"] for c in nf]
    print(f"c. fake lookups: per-entry status/score and S̄={res['overview']['citation_score']} = /scan -- pass {counts}")


def test_d_e_rubric_rows_match_run_check():
    with _patched(ri, "get_or_build", lambda *a, **k: (_fake_interp(), "test")), _llm_spy() as llm, _p2m_spy() as p2m, \
            net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, RUBRIC, online_lookup=False)
        n_p2m = len(p2m)
        ref = osc.run_check(RUBRIC, PDF, persist=False, use_crossref=False, ctx=RunContext(PDF))
    validate(res)
    assert att == [] and llm == [], (att, llm)
    assert n_p2m == 1, n_p2m                                                   # e.
    c = res["content"]
    assert c["rubric_used"] is True and c["status"] == ref["status"] == "done"
    assert [r["row_id"] for r in c["rows"]] == [it["row"]["row_id"] for it in ref["rows"]]
    assert [r["criterion"] for r in c["rows"]] == [it["row"] for it in ref["rows"]]
    assert [r["evaluation"] for r in c["rows"]] == [it["result"] for it in ref["rows"]]
    assert c["qd2020_findings"] == ref["findings"] and c["header"] == ref["header"]
    assert res["run"]["files"]["rubric"] == RUBRIC.name and res["run"]["models"]["content"] is None
    print(f"d. with a rubric: {len(c['rows'])} rows 1–1 with run_check, same verdicts -- pass")
    print(f"e. pdf_to_markdown {n_p2m} time(s) (with a rubric) -- pass")


def test_e_no_rubric_once():
    with _p2m_spy() as p2m, net_guard.block_external(), _quiet():
        run_unified(PDF, online_lookup=False)
    assert len(p2m) == 1, len(p2m)
    print("e. pdf_to_markdown once (no rubric) -- pass")


def test_f_validate_ai_comment_and_early_stop():
    with _llm_spy() as llm, net_guard.block_external() as att, _quiet():
        res = run_unified(PDF, online_lookup=False, external_ai=True)
        ctx = RunContext(PDF)
        ctx.text_layer = lambda: {"ok": False, "message": "không có lớp chữ (giả lập)"}
        early = run_unified(PDF, online_lookup=False, ctx=ctx)
    for r in (res, early):
        validate(r)
        assert r["ai_comment"]["items"] == [] and r["ai_comment"]["model"] is None
    assert res["ai_comment"]["enabled"] is True and early["ai_comment"]["enabled"] is False
    assert llm == [] and att == [], (llm, att)
    assert early["citations"] == [] and early["errors"][0]["step"] == "text_layer" and "pdf_to_markdown" not in ctx.seconds
    try:                                                                       # validate catches a wrong JSON
        bad = dict(res, run=dict(res["run"], files={"pdf": str(PDF), "rubric": None}))
        validate(bad)
        raise AssertionError("validate must reject an absolute path")
    except ValueError:
        pass
    print("f. validate passes (normal / AI on / early stop), ai_comment.items empty, 0 OpenAI/LLM calls -- pass")


if __name__ == "__main__":
    test_a_no_rubric_no_llm()
    test_b_offline_matches_scan()
    test_c_mocked_lookup_matches_scan()
    test_d_e_rubric_rows_match_run_check()
    test_e_no_rubric_once()
    test_f_validate_ai_comment_and_early_stop()
    print("test_unified_run: all pass")
