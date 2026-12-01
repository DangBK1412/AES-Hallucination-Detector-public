# -*- coding: utf-8 -*-
"""
test_ollama_mock_fallback.py
=============================
Gap-7 check: AES web grading (/report/scan) must NOT silently show mock results to
the instructor when Ollama can't be reached.

1. test_report_scan_blocks_when_ollama_unreachable
   -- A regression for commit 95be04a. Before the fix: report_scan() still ran the
   whole pipeline with mock_generate_feedback/mock_llm_call and rendered
   report_result.html with one small, easy-to-miss line "mock (Ollama unavailable)".
   After the fix: the route must HARD-block at pre-flight (no run_pipeline_collect()
   call, no report created, a redirect + a clear error flash). This is the FIRST
   automated test for this behavior (previously only "Verified" by hand per the
   commit message, with no test).

2. test_run_pipeline_collect_raises_on_toctou_race_internal_check /
   test_run_pipeline_collect_raises_on_explicit_unreachable_flag /
   test_run_pipeline_collect_runs_normally_when_reachable_flag_true
   -- TOCTOU (time-of-check-to-time-of-use): app.py only checks
   ollama_is_reachable() ONCE at pre-flight (the start of report_scan()), and between
   then and the run_pipeline_collect() call there's still: saving the file,
   converting PDF->Markdown, parsing sections... If Ollama drops off the network in
   that window and run_pipeline_collect() independently re-checks
   ollama_is_reachable() a 2ND time, it could silently use
   mock_generate_feedback/mock_llm_call WITHOUT raising anything -- reproducing
   exactly the original bug 95be04a set out to fix, just in a narrower time slot
   instead of the whole request. FIX: app.py passes the already-known
   ollama_is_reachable() result down via the ollama_reachable parameter instead of
   letting the function check a 2nd time; if unreachable, the function raises
   RuntimeError IMMEDIATELY in BOTH cases (the passed-in parameter, or its own check
   when called directly, not via app.py).

3. test_background_audit_tracks_failed_chunks
   -- gap-7 issue #2 (different from the 2 tests above, it belongs to the
   BACKGROUND audit flow through pipeline5/collect.py, not the synchronous
   /report/scan flow): _process_one() used to swallow exceptions per chunk (a
   temporary LLM rate limit/timeout), only printing "[warn]" to the console and
   carrying on with items=[] for that chunk -- the audit still finished "done" but
   could be MISSING claims without anyone knowing ("an incomplete audit looks
   identical to a complete one" -- silence = false safety). FIX: counts the failed
   chunks (failed_chunks) and returns it in run_pipeline5_collect()'s result, app.py
   puts it into AUDIT_JOBS, and report_result.html shows a clear warning when > 0
   (without changing the status to "error" -- the audit still has value, it's just
   incomplete).

USAGE:
    python test_ollama_mock_fallback.py
"""

import os as _os_lab
_os_lab.environ.setdefault("CITATION_LAB", "1")   # 2F-2 task 0c: this test opens a measurement/testing page (development mode, 2F-1)
import io
import json
import os
import tempfile
from tests.tmp_uploads import use_tmp_uploads  # noqa: E402
UPLOADS = use_tmp_uploads()   # 2026-11-07: a temporary, self-cleaning upload folder; never writes to the real uploads/


def _with_patched_attr(obj, name, value):
    """A hand-written context manager: patches obj.name = value, restoring it afterwards
    (even if the body raises) -- the same style as _with_temp_cache_dir() in
    test_pipeline5_cache.py, not using unittest.mock/pytest to stay consistent with
    the repo's other test_*.py files (there was no pytest in the citation-checker
    conda env when this test was written)."""
    class _Ctx:
        def __enter__(self):
            self.old = getattr(obj, name)
            setattr(obj, name, value)
            return self

        def __exit__(self, *exc):
            setattr(obj, name, self.old)
            return False

    return _Ctx()


def test_report_scan_blocks_when_ollama_unreachable():
    import app as app_module

    app_module.app.config["TESTING"] = True
    client = app_module.app.test_client()

    before = set(os.listdir(app_module.UPLOAD_FOLDER)) if os.path.isdir(app_module.UPLOAD_FOLDER) else set()

    with _with_patched_attr(app_module, "ollama_is_reachable", lambda: False):
        resp = client.post(
            "/report/scan",
            data={
                "file": (io.BytesIO(b"# Some Essay\n\nSome content here."), "essay.txt"),
                "criterion": "",
                "section": "",
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )

    assert resp.status_code == 302, f"Expected a redirect (no report rendered), got {resp.status_code}"
    assert "/report" in resp.headers["Location"]

    with client.session_transaction() as sess:
        flashes = sess.get("_flashes", [])
    assert any("Ollama" in msg for _, msg in flashes), (
        "Expected a clear flashed error mentioning Ollama when the LLM backend "
        "is unreachable, not a silent redirect."
    )

    after = set(os.listdir(app_module.UPLOAD_FOLDER)) if os.path.isdir(app_module.UPLOAD_FOLDER) else set()
    new_files = after - before
    assert not any(f.endswith("_sections.json") for f in new_files), (
        "No report artifacts (sections.json) should be created when the "
        "pre-flight Ollama check fails -- pipeline must not have run at all."
    )
    print("test_report_scan_blocks_when_ollama_unreachable -- passed")


def _make_toctou_sections_file():
    sections = [
        {
            "section_type": "content",
            "title": "Introduction",
            "page_start": 1,
            "full_text": "This system uses a distributed cache to reduce latency under load.",
            "text": "This system uses a distributed cache to reduce latency under load.",
        }
    ]
    tmp_dir = tempfile.mkdtemp(prefix="toctou_test_")
    json_path = os.path.join(tmp_dir, "toctou_sections.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(sections, f)
    return json_path


def test_run_pipeline_collect_raises_on_toctou_race_internal_check():
    """FIXED (was a characterization test for an open gap): ollama_reachable not
    passed (None) -- the function calls ollama_is_reachable() itself as before (e.g.
    a CLI/test call path not going through app.py). If Ollama is unreachable, it MUST
    raise RuntimeError IMMEDIATELY, no longer falling into
    mock_generate_feedback/mock_llm_call as before the fix."""
    import run_pipeline_3

    json_path = _make_toctou_sections_file()

    with _with_patched_attr(run_pipeline_3, "ollama_is_reachable", lambda: False):
        try:
            run_pipeline_3.run_pipeline_collect(
                json_path, criterion="Does it scale?", target_section_keyword=""
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError(
                "run_pipeline_collect() should raise RuntimeError when Ollama is "
                "unreachable, not silently fall back to mock."
            )
    print("test_run_pipeline_collect_raises_on_toctou_race_internal_check -- passed")


def test_run_pipeline_collect_raises_on_explicit_unreachable_flag():
    """FIXED: app.py now passes ollama_reachable=<the value already known from the
    pre-flight check> down, instead of letting run_pipeline_collect() do its own
    independent 2nd check -- removing the TOCTOU gap. Confirms: if app.py passes False
    (e.g. it already detected Ollama was down beforehand), the function raises
    IMMEDIATELY with NO need to call ollama_is_reachable() again (patched to a function
    that raises if called, to prove the function actually uses the passed-in value
    instead of re-checking)."""
    import run_pipeline_3

    json_path = _make_toctou_sections_file()

    def _must_not_be_called():
        raise AssertionError(
            "ollama_is_reachable() should NOT be called again when "
            "ollama_reachable is explicitly passed in -- that reintroduces "
            "the TOCTOU gap between app.py's check and this function's own."
        )

    with _with_patched_attr(run_pipeline_3, "ollama_is_reachable", _must_not_be_called):
        try:
            run_pipeline_3.run_pipeline_collect(
                json_path, criterion="Does it scale?", target_section_keyword="",
                ollama_reachable=False,
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError(
                "run_pipeline_collect() should raise RuntimeError when the "
                "caller-supplied ollama_reachable is False."
            )
    print("test_run_pipeline_collect_raises_on_explicit_unreachable_flag -- passed")


def test_run_pipeline_collect_runs_normally_when_reachable_flag_true():
    """Sanity check: passing ollama_reachable=True does NOT make the function call
    ollama_is_reachable() again (keeping the 'trust the passed-in value' behavior),
    and the pipeline still carries on normally (no raise)."""
    import run_pipeline_3

    json_path = _make_toctou_sections_file()

    def _must_not_be_called():
        raise AssertionError("ollama_is_reachable() should not be called when ollama_reachable is given.")

    stub_stage_4_to_6 = {
        "retrieval": [], "minicheck": [], "minicheck_available": False,
        "minicheck_error": None, "facts": [], "z3_checks": {},
        "summary": {}, "stage_times": {},
    }

    with _with_patched_attr(run_pipeline_3, "ollama_is_reachable", _must_not_be_called), \
         _with_patched_attr(run_pipeline_3, "generate_feedback",
                             lambda criterion, essay_excerpt, knowledge_base=None: "real feedback"), \
         _with_patched_attr(run_pipeline_3, "decompose_claims", lambda feedback, llm_call_fn=None: []), \
         _with_patched_attr(run_pipeline_3, "_run_stage4_to_6", lambda *a, **k: dict(stub_stage_4_to_6)):
        result = run_pipeline_3.run_pipeline_collect(
            json_path, criterion="Does it scale?", target_section_keyword="",
            ollama_reachable=True,
        )

    assert result["use_ollama"] is True
    assert result["feedback"] == "real feedback"
    print("test_run_pipeline_collect_runs_normally_when_reachable_flag_true -- passed")


def test_background_audit_tracks_failed_chunks():
    """Issue 2 -- pipeline5/collect.py::_process_one() swallowed exceptions per
    chunk. Confirms: if some (not all) audit chunks fail, run_pipeline5_collect()
    still completes (no raise, no "error"), BUT returns failed_chunks > 0 counting
    exactly the failed chunks -- instead of silently losing data with no one knowing."""
    import pipeline5.collect as collect_mod

    chunks = [
        {"section_title": "Sec A", "text": "chunk A text", "chunk_id": "a"},
        {"section_title": "Sec B", "text": "chunk B text", "chunk_id": "b"},
        {"section_title": "Sec C", "text": "chunk C text", "chunk_id": "c"},
    ]

    def _flaky_audit_fn(chunk, llm_call_fn, use_cache=True, stats=None):
        if chunk["chunk_id"] == "b":
            raise ConnectionError("simulated transient API failure")
        return []

    tmp_dir = tempfile.mkdtemp(prefix="failed_chunks_test_")
    json_path = os.path.join(tmp_dir, "sections.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump([], f)

    with _with_patched_attr(collect_mod, "_load_claim_chunks", lambda *a, **k: chunks), \
         _with_patched_attr(collect_mod, "_find_unsupported_in_chunk", _flaky_audit_fn), \
         _with_patched_attr(collect_mod, "_resolve_llm_backend",
                             lambda backend: (lambda prompt: "{}", "stub-backend")):
        result = collect_mod.run_pipeline5_collect(
            json_path, unsupported_only=True, backend="openai",
            max_workers=1, check_factual_errors=False, check_contradictions=False,
        )

    assert "failed_chunks" in result, "run_pipeline5_collect() result must expose a failed_chunks count."
    assert result["failed_chunks"] == 1, f"Expected exactly 1 failed chunk, got {result['failed_chunks']}"
    print("test_background_audit_tracks_failed_chunks -- passed")


if __name__ == "__main__":
    test_report_scan_blocks_when_ollama_unreachable()
    test_run_pipeline_collect_raises_on_toctou_race_internal_check()
    test_run_pipeline_collect_raises_on_explicit_unreachable_flag()
    test_run_pipeline_collect_runs_normally_when_reachable_flag_true()
    test_background_audit_tracks_failed_chunks()
    print("\nAll ollama-mock-fallback tests passed.")
