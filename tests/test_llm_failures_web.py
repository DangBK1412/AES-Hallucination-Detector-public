# -*- coding: utf-8 -*-
"""
2C-4 tasks 2 + 3, through the Flask test client, with a SIMULATED Ollama (no real Ollama needed, deterministic; its own
temporary LLM cache):
- task 2: Ollama fails PARTWAY (the model process crashes during the check-assignment / criterion-rewriting step) or
  returns EMPTY -> /rubric and /check report a clear error (which step, how many units left unprocessed), with NO result
  that looks normal, NO interpretation saved, the error NOT cached; after "Rerun the failed part" a normal result appears.
- task 1 (mechanism): the LLM returns "KHONG_CO_PHEP_KIEM" (no matching check) -> the criterion becomes "unverifiable —
  no matching check yet (needs checking: …)".
- task 3: /rubric accepts a file following static/rubric_template.xlsx, split correctly by the template's columns.
    python test_llm_failures_web.py
"""
import io
import json
import re
import shutil
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import check_web as cw  # noqa: E402
import rubric_web as rw  # noqa: E402
from flask import Flask  # noqa: E402
from checker import ollama_local as ol  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker import rubric_llm_extract as rle  # noqa: E402

# 3B-3 task 0: the test NEVER writes to the real uploads/ — a dedicated Flask app, only /rubric and /check registered, a temporary upload folder
# (one folder per run). Previously each run left sample rubrics behind in uploads/, which made other tests pick the wrong file.
TMP_UPLOADS = tempfile.mkdtemp(prefix="test_llm_failures_uploads_")
_app = Flask("test_llm_failures_web", template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))
_app.secret_key = "test-llm-failures"
_app.config["TESTING"] = True
rw.register(_app, TMP_UPLOADS)
cw.register(_app, TMP_UPLOADS)
client = _app.test_client()
FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing
CRASH = "model runner has unexpectedly stopped, this may be due to resource limitations (giả lập)"


class FakeOllama:
    """Replaces ol._client: answers by prompt TYPE; `fail_on` = the set of prompt types that will 'crash'; `empty_on` = returns empty."""

    def __init__(self):
        self.fail_on, self.empty_on, self.calls = set(), set(), []

    @staticmethod
    def kind(prompt):
        if "phân loại ĐỐI TƯỢNG" in prompt:
            return "objects"
        if "phân loại ĐƠN VỊ văn bản rubric" in prompt:
            return "function"
        if "short_sentence" in prompt:      # before "content": the 2A-3 rewrite prompt also contains the phrase "câu hỏi CÓ/KHÔNG"
            return "rewrite"
        if "câu hỏi CÓ/KHÔNG" in prompt:
            return "content"
        if "gắn" in prompt and "hướng dẫn" in prompt.lower() and "JSON array" in prompt:
            return "guidance"
        if "evidence_quote" in prompt:
            return "stream"
        return "other"

    def list(self):
        return {"models": [{"model": ol.OLLAMA_MODEL, "digest": "fakedigest0000000000"}]}

    def chat(self, model, messages, options):
        prompt = messages[0]["content"]
        k = self.kind(prompt)
        self.calls.append(k)
        if k in self.fail_on:
            raise RuntimeError(CRASH)
        if k in self.empty_on:
            return {"message": {"content": ""}}
        nums = [int(n) for n in re.findall(r"^\[(\d+)\]", prompt, flags=re.M)]
        if k == "objects":
            text = json.dumps([{"unit": n, "object": "A"} for n in nums])
        elif k == "function":
            text = json.dumps([{"unit": nums[0], "function": rle.NO_CHECK, "can_kiem": "số trang tối đa"}] if nums else [])
        elif k == "rewrite":
            text = json.dumps({"short_sentence": "Kiểm tiêu chí", "classification": "khong_kiem_duoc", "reason": "khác"})
        elif k == "stream":
            text = json.dumps({"stream": "chưa rõ", "evidence_quote": ""})
        else:
            text = "[]"
        return {"message": {"content": text}}


class fake_llm:
    """A context: swaps in the Ollama client + a temp LLM cache + a temp interpretation store; restores them on exit."""

    def __enter__(self):
        self.fake = FakeOllama()
        self.saved = (ol._client, ol._CACHE_PATH, ol._cache, ol._model_digest_cache, ri.INTERP_DIR, ri.INTERP_LOG)
        self.tmp = Path(tempfile.mkdtemp())
        ol._client, ol._CACHE_PATH, ol._cache, ol._model_digest_cache = self.fake, self.tmp / "cache.json", None, None
        ri.INTERP_DIR, ri.INTERP_LOG = self.tmp / "interp", self.tmp / "interp_log.jsonl"
        return self.fake

    def __exit__(self, *exc):
        ol._client, ol._CACHE_PATH, ol._cache, ol._model_digest_cache, ri.INTERP_DIR, ri.INTERP_LOG = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False


def _wait(load, job_id, busy, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = load(TMP_UPLOADS, job_id)
        if s and s.get("status") not in busy:
            return s
        time.sleep(0.5)
    raise AssertionError(f"{job_id} not finished")


RUBRIC_BUSY = ("queued", "classifying", "extracting")


def test_empty_response_is_error_not_cached():
    with fake_llm() as f:
        f.empty_on.add("other")
        prompt = f"prompt thử {uuid.uuid4().hex}"
        try:
            ol.call(prompt)
            raise AssertionError("an empty response must be an error")
        except ol.OllamaUnavailable as e:
            assert "rỗng" in str(e)
        assert not (ol._CACHE_PATH.is_file() and json.loads(ol._CACHE_PATH.read_text(encoding="utf-8")))
        f.fail_on.add("other")
        try:
            ol.call(prompt + " 2")
            raise AssertionError("a crash must be an error")
        except ol.OllamaUnavailable as e:
            assert "unexpectedly stopped" in str(e)
        assert not (ol._CACHE_PATH.is_file() and json.loads(ol._CACHE_PATH.read_text(encoding="utf-8")))
    print("test_empty_response_is_error_not_cached -- passed")


def test_extract_v2_failure_midway():
    ex = {"pages": [{"page": 1, "tables": [], "text": "The report must not exceed 12 pages.\n\nEvery source shall be cited in the text."}]}
    # Each case gets a NEW cache (a new fake_llm): if shared, a step that succeeded in an earlier case would already be cached and no longer "crash"
    with fake_llm() as f:
        f.fail_on.add("function")
        r = rle.extract_criteria_v2(ex)
        assert r["incomplete"] and r["criteria"] == [] and r["n_unprocessed_units"] == 2, r
        assert [x["step"] for x in r["llm_failures"]] == ["gán phép kiểm"] and "unexpectedly stopped" in r["llm_failures"][0]["error"]
        # errors are NOT cached: rerunning once the error is gone -> the check-assignment step really is called again
        f.fail_on.clear()
        n_before = f.calls.count("function")
        r = rle.extract_criteria_v2(ex)
        assert not r["incomplete"] and f.calls.count("function") == n_before + 1, f.calls
    with fake_llm() as f:
        f.fail_on.add("objects")
        r = rle.extract_criteria_v2(ex)
        assert r["incomplete"] and r["llm_failures"][0]["step"] == "phân loại đối tượng" and r["criteria"] == [], r
        assert "function" not in f.calls, "an unclassified unit must not be sent on to the check-assignment step"
    with fake_llm() as f:
        f.fail_on.add("content")
        r = rle.extract_criteria_v2(ex)
        assert r["incomplete"] and [x["step"] for x in r["llm_failures"]] == ["sinh câu hỏi nội dung"], r
    with fake_llm() as f:
        r = rle.extract_criteria_v2(ex)    # normal case: KHONG_CO_PHEP_KIEM -> not supported + a description
        assert not r["incomplete"] and r["llm_failures"] == []
        c = r["criteria"][0]
        assert c["function"] is None and c["unsupported_need"] == "số trang tối đa", c
        assert rw._criterion_status(c)[1] == "không kiểm được — chưa có phép kiểm phù hợp (cần kiểm: số trang tối đa)"
    print("test_extract_v2_failure_midway -- passed")


def test_rubric_web_llm_error_and_retry():
    from tests.test_rubric_objects import build_fixture
    with fake_llm() as f:
        f.fail_on.add("function")
        data = build_fixture().read_bytes()
        resp = client.post("/rubric/scan", data={"file": (io.BytesIO(data), "rubric.pdf")}, content_type="multipart/form-data")
        job = resp.headers["Location"].rstrip("/").split("/")[-1]
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "role_assignment", s.get("status")
        client.post(f"/rubric/{job}/confirm_roles", data={"reviewer": "t", "range_start": "1", "range_end": "1", "rest_role": "bỏ qua"})
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "stream_pending", s.get("status")
        client.post(f"/rubric/{job}/confirm_stream", data={"stream": "khóa luận/đồ án tốt nghiệp (QĐ 2020)", "reviewer": "t"})
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "llm_error", s.get("status")
        assert not s.get("extract_result"), "there must be no extraction result when the LLM fails"
        page = client.get(f"/rubric/{job}").get_data(as_text=True)
        assert "Lỗi LLM/Ollama" in page and "gán phép kiểm" in page and "Chạy lại phần lỗi" in page
        assert "KHÔNG phải kết quả" in page and "Duyệt tiêu chí máy trích được" not in page
        assert re.search(r"Chưa xử lý: <strong>\d+</strong>", page)
        f.fail_on.clear()
        client.post(f"/rubric/{job}/retry_extract")
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "review_pending", s.get("status")
        crits = s["extract_result"]["criteria"]
        assert crits and any("chưa có phép kiểm phù hợp (cần kiểm: số trang tối đa)" in c["status_label"] for c in crits), crits
        assert "Duyệt tiêu chí máy trích được" in client.get(f"/rubric/{job}").get_data(as_text=True)
    print("test_rubric_web_llm_error_and_retry -- passed")


def test_check_llm_error_and_retry():
    import openpyxl
    src = FIXTURES / "table_rubric_alt_labels.xlsx"
    tmp = Path(tempfile.mkdtemp()) / "r.xlsx"
    shutil.copy(src, tmp)
    wb = openpyxl.load_workbook(tmp)
    wb["GradingSheet"]["H1"] = f"test {uuid.uuid4().hex}"
    wb.save(tmp)
    data = tmp.read_bytes()
    fh = ri.file_sha256(tmp)
    with fake_llm() as f:
        f.fail_on.add("rewrite")
        resp = client.post("/check/run", data={"rubric": (io.BytesIO(data), "r.xlsx"),
                                               "report": (io.BytesIO((FIXTURES / "table_3col.pdf").read_bytes()), "b.pdf"),
                                               "disable_crossref": "on"}, content_type="multipart/form-data")
        job = resp.headers["Location"].rstrip("/").split("/")[-1]
        s = _wait(cw._load, job, ("queued", "running"))
        assert s["status"] == "llm_error", (s.get("status"), s.get("detail"))
        assert ri.list_versions(fh) == [], "no interpretation may be saved when the LLM fails"
        page = client.get(f"/check/{job}").get_data(as_text=True)
        assert "Lỗi LLM/Ollama" in page and "viết gọn + phân loại tiêu chí" in page and "Chạy lại phần lỗi" in page
        assert 'class="check-row"' not in page and "Rubric do máy tự hiểu" not in page
        assert "Chưa xử lý: <strong>2</strong> / 2" in page
        f.fail_on.clear()
        client.post(f"/check/{job}/retry")
        s = _wait(cw._load, job, ("queued", "running"))
        assert s["status"] == "done", (s.get("status"), s.get("detail"))
        assert ri.list_versions(fh) == [1]
        assert client.get(f"/check/{job}").get_data(as_text=True).count('class="check-row"') == 2
    print("test_check_llm_error_and_retry -- passed")


def test_rubric_accepts_template_xlsx():
    import openpyxl
    from tests import build_rubric_template as brt
    p = Path(tempfile.mkdtemp()) / "mau.xlsx"
    brt.build(p)
    wb = openpyxl.load_workbook(p)
    rows = [["Trích dẫn nguồn tài liệu tham khảo", "Mọi nguồn trong danh mục đều được trích", "Đủ", "Thiếu 1-2", "Thiếu nhiều", None, "GV1"],
            ["Số trang nội dung", "Từ 40 đến 80 trang", None, None, None, None, None],
            [f"Tiêu chí giả {uuid.uuid4().hex[:6]}", None, "A", "B", "C", "D", None]]
    for r in rows:
        wb["Rubric"].append(r)
    wb.save(p)
    with fake_llm():
        resp = client.post("/rubric/scan", data={"file": (io.BytesIO(p.read_bytes()), "mau_rubric.xlsx")}, content_type="multipart/form-data")
        job = resp.headers["Location"].rstrip("/").split("/")[-1]
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "role_assignment", s.get("status")
        sug = {x["key"]: x["suggested"] for x in s["role_preview"]["sheets"]}
        assert sug["Rubric"] == "rubric chấm", sug
        client.post(f"/rubric/{job}/confirm_roles", data={"reviewer": "t", "role__Rubric": "rubric chấm", "role__Hướng dẫn": "bỏ qua"})
        s = _wait(rw._load, job, RUBRIC_BUSY)
        client.post(f"/rubric/{job}/confirm_stream", data={"stream": s["stream_result"]["stream"], "reviewer": "t"})
        s = _wait(rw._load, job, RUBRIC_BUSY)
        assert s["status"] == "review_pending", s.get("status")
        crits = s["extract_result"]["criteria"]
        assert [c["quote"] for c in crits] == ["Trích dẫn nguồn tài liệu tham khảo: Mọi nguồn trong danh mục đều được trích",
                                               "Số trang nội dung: Từ 40 đến 80 trang", rows[2][0]], [c["quote"] for c in crits]
        assert [c["source"] for c in crits] == ["Rubric!A2:G2", "Rubric!A3:G3", "Rubric!A4:G4"]
        assert crits[0]["levels"] == {"C": {"value": None, "desc": "Đủ"}, "D": {"value": None, "desc": "Thiếu 1-2"},
                                      "E": {"value": None, "desc": "Thiếu nhiều"}} and crits[0]["admin_note"] == "GV1"
        assert client.get(f"/rubric/{job}").status_code == 200
    print("test_rubric_accepts_template_xlsx -- passed")


if __name__ == "__main__":
    test_empty_response_is_error_not_cached()
    test_extract_v2_failure_midway()
    test_rubric_web_llm_error_and_retry()
    test_check_llm_error_and_retry()
    test_rubric_accepts_template_xlsx()
    print("\nAll test_llm_failures_web.py tests passed.")
