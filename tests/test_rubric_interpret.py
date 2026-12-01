# -*- coding: utf-8 -*-
"""Stage 2C-1 -- the part of checker/rubric_interpret.py + checker/one_step_check.py that needs NO LLM:
group config, keyword rules, sheet selection, sure/unsure labels, dropping quality-judgment questions, turning a
reviewer's version into groups, saving versions + round-trip checks + an append-only log, editing the
interpretation, evaluating each row.
Writes to a TEMP FOLDER (never touches the real feedback/).
    python eval/test_rubric_interpret.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checker import one_step_check as osc  # noqa: E402
from checker import rubric_criterion_rewrite as rcr  # noqa: E402
from checker import rubric_interpret as ri  # noqa: E402
from checker import rubric_review_log as rrl  # noqa: E402

FIXTURES = ROOT / "eval_scratch" / "rubric_fixtures"
from tests import build_rubric_fixtures as _brf  # noqa: E402
_brf.ensure()   # a clean clone: the fixture folder is gitignored -> build it when missing


def _use_temp_store():
    d = Path(tempfile.mkdtemp())
    ri.INTERP_DIR, ri.INTERP_LOG = d / "interp", d / "interp_log.jsonl"
    return d


def test_config_covers_qd2020():
    cfg = ri.load_config()
    q = json.loads(ri.QD2020_RUBRIC_PATH.read_text(encoding="utf-8"))
    ids = {c["id"] for c in q["criteria"]}
    non_sem = {i for i in ids if not any(i.startswith(p) for p in cfg["excluded_prefixes"])}
    assert set(cfg["id_to_group"]) == non_sem, (non_sem ^ set(cfg["id_to_group"]))
    assert 8 <= len(cfg["groups"]) <= 10, len(cfg["groups"])
    print("test_config_covers_qd2020: pass")


def test_rule_groups():
    assert ri.rule_groups("Template không đúng yêu cầu (cấu trúc trang, mục lục, trình bày tài liệu tham khảo)")[0] == \
        ["cau_truc", "muc_luc", "tai_lieu_tham_khao", "dinh_dang"]
    assert ri.rule_groups("Thiếu trích dẫn nguồn")[0] == ["trich_dan"]
    # whole words: "hình thức" (format) is not "hình ảnh" (image); "capacity" is not "apa"
    assert ri.rule_groups("Điểm hình thức, capacity planning")[0] == []
    assert ri.rule_groups("Lý do chọn đề tài")[0] == []
    print("test_rule_groups: pass")


def test_select_parts():
    p = FIXTURES / "table_rubric_alt_labels.xlsx"
    if not p.is_file():
        from tests import build_rubric_fixtures as brf
        brf.main()
    parts = ri.select_parts(p)
    assert [(x["sheet"], x["role"]) for x in parts] == [("GradingSheet", ri.ROLE_RUBRIC)], parts
    assert "cấu trúc bảng" in parts[0]["reason"]
    assert ri.select_parts(FIXTURES / "table_3col.pdf")[0]["role"] == ri.ROLE_RUBRIC
    print("test_select_parts: pass")


def test_row_labels():
    # rule + LLM agree (same group) -> sure
    e = {"classification": "tat_dinh", "function": None, "linked_criteria": [
        {"rubric_hash": rcr.QD2020_HASH, "id": "CITE-DUTY-01", "sub": None}], "short_sentence": "x"}
    r = ri.row_from_llm("S!A1:B2", "Thiếu trích dẫn nguồn", e)
    assert r["kind"] == ri.KIND_GROUP and r["groups"] == ["trich_dan"] and not r["unsure"], r
    # rule + LLM in different groups -> unsure
    e2 = dict(e, function="check_font", linked_criteria=[])
    r = ri.row_from_llm("S!A1:B2", "Thiếu trích dẫn nguồn", e2)
    assert r["kind"] == ri.KIND_GROUP and r["groups"] == ["trich_dan"] and r["unsure"], r
    assert r["decisions"]["groups"]["label"] == ri.UNSURE and r["decisions"]["kind"]["label"] == ri.SURE
    # 2C-2: no rule -> LLM, with NO signal at all -> SURE (2C-1: every LLM decision was "unsure")
    e_oos = {"classification": "khong_kiem_duoc", "reason": "ngoài phạm vi file báo cáo"}
    r = ri.row_from_llm("S!A3:B4", "Làm việc hàng tuần", e_oos, e2=dict(e_oos))
    assert r["kind"] == ri.KIND_UNSUPPORTED and r["reason"] == "ngoài phạm vi file báo cáo" and not r["unsure"], r["decisions"]
    assert r["decisions"]["kind"]["source"] == "LLM" and r["decisions"]["kind"]["signals"] == []
    # 2 calls reach different conclusions -> unsure
    r = ri.row_from_llm("S!A3:B4", "Làm việc hàng tuần", e_oos, e2={"classification": "khong_kiem_duoc", "reason": "cần vấn đáp"})
    assert r["unsure"] and r["decisions"]["reason"]["signals"] == ["2 lần gọi khác nhau"], r["decisions"]
    # LLM error / truncated (broken JSON) -> unsure
    r = ri.row_from_llm("S!A3:B4", "Làm việc hàng tuần", {"classification": None, "llm_error": "LLM lỗi/không parse được JSON: x"})
    assert r["unsure"] and "LLM lỗi/bị cắt" in r["decisions"]["kind"]["signals"]
    # the rule matches, call 1 agrees but CALL 2 disagrees -> unsure
    r = ri.row_from_llm("S!A1:B2", "Thiếu trích dẫn nguồn", e, e2={"classification": "noi_dung", "questions": ["a?", "b?"]})
    assert r["unsure"] and "quy tắc và LLM bất đồng (loại)" in r["decisions"]["kind"]["signals"]
    # LLM outside the catalogue -> unsure
    r = ri.row_from_llm("S!A5:B6", "Code Quality", {"classification": "khong_kiem_duoc", "reason": "khác", "out_of_catalog": True})
    assert r["unsure"] and "ngoài danh mục" in r["decisions"]["kind"]["signals"]
    # deterministic but the function belongs to no group -> unverifiable, outside the catalogue
    r = ri.row_from_llm("S!A7:B8", "Code Quality", {"classification": "tat_dinh", "function": "code_quality"})
    assert r["kind"] == ri.KIND_UNSUPPORTED and r["llm"]["out_of_catalog"]
    # content: drops questions with a quality-judgment marker, recording them
    r = ri.row_from_llm("S!A9:B10", "Lý do chọn đề tài", {"classification": "noi_dung", "questions": [
        "Có nêu lý do chọn đề tài không?", "Lý do có rõ ràng và thuyết phục không?", "Có mục tiêu không?"]})
    assert r["kind"] == ri.KIND_CONTENT and r["questions"] == ["Có nêu lý do chọn đề tài không?", "Có mục tiêu không?"]
    assert r["dropped_questions"][0]["marker"] == "rõ ràng", r["dropped_questions"]
    # the search spec is generated at the same time, 1 search spec per question
    assert len(r["question_search"]) == 2 and "reason" in r["question_search"][0]["concepts"]   # 2C-5: tags concepts (no more word-splitting fallback)
    print("test_row_labels: pass")


def _fake_review(tmp):
    rub = {"name": "n", "version": "v", "stream": "s", "criteria": [
        {"quote": "Template sai", "location": "trang R!A1:B2", "severity": "bắt buộc", "kind": "không kiểm được",
         "criterion_id": "SRC-R!A1:B2", "id": "SRC-R!A1:B2", "sub": None,
         "linked_criteria": [{"rubric_hash": rcr.QD2020_HASH, "rubric_name": "QĐ", "id": "STRUCT13-TOC-01", "sub": None},
                             {"rubric_hash": rcr.QD2020_HASH, "rubric_name": "QĐ", "id": "REFLIST-SORT-01", "sub": None},
                             {"rubric_hash": "sha256:test", "rubric_name": "rubric test", "id": "STRUCT13-COVER-01", "sub": None}],
         "unsupported_reason": "tham chiếu văn bản khác", "unsupported_reason_detail": "", "questions": ["cũ?"]},
        {"quote": "Font", "location": "trang R!A3:B4", "severity": "bắt buộc", "kind": "tất định", "criterion_id": "SRC-R!A3:B4",
         "id": "FMT-FONT-01", "sub": None, "check": {"function": "check_font", "params": {}}, "linked_criteria": [],
         "unsupported_reason": None, "unsupported_reason_detail": None, "questions": []},
        {"quote": "Lý do", "location": "trang R!A5:B6", "severity": "bắt buộc", "kind": "nội dung", "criterion_id": "SRC-R!A5:B6",
         "id": "SRC-R!A5:B6", "sub": None, "linked_criteria": [], "unsupported_reason": None,
         "unsupported_reason_detail": None, "questions": ["Có lý do?", "Lý do rõ ràng không?"]},
        {"quote": "Vấn đáp", "location": "trang R!A7:B8", "severity": "bắt buộc", "kind": "không kiểm được",
         "criterion_id": "SRC-R!A7:B8", "id": "SRC-R!A7:B8", "sub": None, "linked_criteria": [],
         "unsupported_reason": "cần vấn đáp", "unsupported_reason_detail": None, "questions": []}]}
    p = tmp / "rev.json"
    p.write_text(json.dumps(rub, ensure_ascii=False), encoding="utf-8")
    state = {"extract_result": {"criteria": [{"source": "R!A1:B2", "short_sentence": "Kiểm template"}]},
             "role_detail": {"R": "rubric chấm", "Đề cương": "hướng dẫn/bối cảnh"}, "confirmed_stream": "s"}
    return {"job_id": "abcdef0123", "rubric_hash": "sha256:rev", "rubric_path": str(p), "version": 4, "state": state}


def test_from_reviewed():
    tmp = Path(tempfile.mkdtemp())
    it = ri.interpretation_from_reviewed(_fake_review(tmp), "sha256:file", "f.xlsx")
    rows = {r["row_id"]: r for r in it["rows"]}
    a = rows["SRC-R!A1:B2"]
    assert a["kind"] == ri.KIND_GROUP and a["groups"] == ["muc_luc", "tai_lieu_tham_khao"], a
    assert a["review_trace"]["ignored_links"] == ["rubric test: STRUCT13-COVER-01"] and "BỎ QUA 1" in a["decisions"]["groups"]["note"]
    assert a["short_sentence"] == "Kiểm template" and not a["unsure"]
    assert rows["SRC-R!A3:B4"]["groups"] == ["dinh_dang"]
    assert rows["SRC-R!A5:B6"]["kind"] == ri.KIND_CONTENT and rows["SRC-R!A5:B6"]["questions"] == ["Có lý do?", "Lý do rõ ràng không?"]
    assert rows["SRC-R!A7:B8"]["reason"] == "cần vấn đáp"
    assert it["based_on_review"]["version"] == 4 and "phiên bản 4" in it["origin"]
    assert osc.header_text(it).startswith("Rubric đã được duyệt (phiên bản 4")
    print("test_from_reviewed: pass")
    return it


def test_versions_roundtrip_and_edits():
    _use_temp_store()
    it = test_from_reviewed()
    v1 = ri.save_new_version(it, "job1", "t")
    v2 = ri.save_new_version(it, "job1", "t")
    assert (v1["version"], v2["version"]) == (1, 2) and ri.list_versions("sha256:file") == [1, 2]
    assert ri.latest("sha256:file") == json.loads(json.dumps(v2, ensure_ascii=False))
    # round-trip check: the written file differs in 1 field -> not accepted
    n_log = len(rrl.read_all(ri.INTERP_LOG))
    try:
        ri.save_new_version(it, "job1", "t", _corrupt=lambda d: d["rows"][0]["groups"].pop())
        raise AssertionError("should have reported a mismatch")
    except ri.RoundTripError as e:
        assert any("groups" in x for x in e.args[0]), e.args[0]
    assert ri.list_versions("sha256:file") == [1, 2] and len(rrl.read_all(ri.INTERP_LOG)) == n_log
    assert not list((ri.INTERP_DIR / "file").glob("*.tmp-*"))
    # edits: change group / change reason / drop a question / change kind
    e1 = ri.apply_edit(v2, "SRC-R!A1:B2", "groups", ["trich_dan"])
    assert e1["rows"][0]["groups"] == ["trich_dan"] and e1["rows"][0]["decisions"]["groups"]["source"] == "người sửa trên trang kết quả"
    assert e1["derived_from_version"] == 2 and "sửa trên trang kết quả" in e1["origin"] and len(e1["edits"]) == 1
    e2 = ri.apply_edit(e1, "SRC-R!A5:B6", "drop_question", index=1)
    assert e2["rows"][2]["questions"] == ["Có lý do?"] and e2["rows"][2]["dropped_questions"][-1]["text"] == "Lý do rõ ràng không?"
    e3 = ri.apply_edit(e2, "SRC-R!A3:B4", "reason", "cần mã nguồn", detail="repo")
    assert e3["rows"][1]["kind"] == ri.KIND_UNSUPPORTED and e3["rows"][1]["reason_detail"] == "repo"
    e4 = ri.apply_edit(e3, "SRC-R!A7:B8", "kind", ri.KIND_CONTENT)
    assert e4["rows"][3]["kind"] == ri.KIND_CONTENT
    for bad in (("groups", ["khong_co"]), ("reason", "lý do bịa"), ("kind", "loại bịa")):
        try:
            ri.apply_edit(e4, "SRC-R!A1:B2", *bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    v3 = ri.save_new_version(e4, "job1", "t", action="interp_edit", detail={"row_id": "SRC-R!A7:B8"})
    assert v3["version"] == 3 and v3["derived_from_version"] == 2 and len(v3["edits"]) == 4
    assert json.loads(json.dumps(v2, ensure_ascii=False)) == ri.load_version("sha256:file", 2)
    log = rrl.read_all(ri.INTERP_LOG)
    assert [r["action"] for r in log] == ["interp_save", "interp_save", "interp_edit"] and rrl.verify_chain(ri.INTERP_LOG) == []
    print("test_versions_roundtrip_and_edits: pass")
    return v3


def test_get_or_build_priority():
    _use_temp_store()
    tmp = Path(tempfile.mkdtemp())
    f = tmp / "r.xlsx"
    f.write_bytes(b"not really xlsx")
    fh = ri.file_sha256(f)
    rev = _fake_review(tmp)
    orig_find, orig_machine = ri.find_reviewed_for_file, ri.machine_interpretation
    calls = []
    ri.machine_interpretation = lambda path, file_hash=None, **kw: (calls.append(1), {
        "rubric_file_hash": file_hash, "file_name": "r.xlsx", "origin": "máy tự hiểu", "based_on_review": None,
        "derived_from_version": None, "stream": "s", "sheet_selection": [], "rows": [], "edits": []})[1]
    try:
        ri.find_reviewed_for_file = lambda h: None
        it, how = ri.get_or_build(f)
        assert it["version"] == 1 and calls == [1] and how.startswith("máy tự hiểu")
        it, how = ri.get_or_build(f)            # same file -> reused, the machine isn't called
        assert it["version"] == 1 and calls == [1] and "dùng lại" in how
        ri.find_reviewed_for_file = lambda h: rev   # a reviewer's version exists -> takes priority
        it, how = ri.get_or_build(f)
        assert it["version"] == 2 and it["based_on_review"]["rubric_hash"] == "sha256:rev" and "người duyệt" in how
        it, how = ri.get_or_build(f)            # an interpretation based on exactly that version exists -> reused
        assert it["version"] == 2 and "dùng lại" in how
        it, how = ri.get_or_build(f, ignore_reviewed=True)   # measurement: skips both, saves nothing
        assert calls == [1, 1] and ri.list_versions(fh) == [1, 2] and "đo" in how
    finally:
        ri.find_reviewed_for_file, ri.machine_interpretation = orig_find, orig_machine
    print("test_get_or_build_priority: pass")


def test_evaluate_rows():
    it = test_from_reviewed()
    findings = [
        {"clause_id": "STRUCT13-TOC-01", "status": "đạt", "message": "có mục lục"},
        {"clause_id": "REFLIST-SORT-01", "status": "không đạt", "message": "chưa sắp xếp"},
        {"clause_id": "REFLIST-LANG-01", "status": "không kiểm được", "message": "?"},
        {"clause_id": "CITE-DUTY-01", "sub": "presence", "status": "không đạt", "message": "0 trích dẫn trong thân bài"},
        {"clause_id": "FMT-FONT-01", "status": "đạt", "message": "ok"},
    ]
    cites = {"avg_quality_score": 88, "in_body_rate": 0.0, "n": 6, "n_in_body": 0, "error": None, "use_crossref": False}
    from tests.test_content_evidence import fake_index
    assert osc.evaluate_row(it["rows"][2], findings, cites)["error"] == "chưa dựng chỉ mục báo cáo"
    assert osc.linked_groups(it) == ["muc_luc", "tai_lieu_tham_khao", "dinh_dang"]
    rows = {x["row"]["row_id"]: x["result"] for x in osc.evaluate_all(it, findings, cites, fake_index())}
    c = rows["SRC-R!A5:B6"]
    assert c["unverified"] and sum(c["counts"].values()) == 2 and all(q["result"] in ("có bằng chứng", "không tìm thấy", "không kiểm được") for q in c["questions"])
    a = rows["SRC-R!A1:B2"]
    assert a["counts"] == {"đạt": 1, "không đạt": 1, "không kiểm được": 1, "không áp dụng": 0}, a
    assert [i["clause_id"] for i in a["issues"]] == ["REFLIST-SORT-01"] and "cite_duty" not in a
    assert rows["SRC-R!A7:B8"]["council"] and not rows["SRC-R!A7:B8"]["out_of_scope"]
    assert rows["SRC-R!A5:B6"]["type"] == "content" and rows["SRC-R!A5:B6"]["questions"]
    it2 = ri.apply_edit(it, "SRC-R!A1:B2", "groups", ["trich_dan"])
    r2 = osc.evaluate_row(it2["rows"][0], findings, cites)
    assert r2["cite_duty"][0]["status"] == "không đạt" and r2["citation_numbers"]["n_in_body"] == 0
    assert osc.needs(it) == (True, False) and osc.needs(it2) == (True, True)
    print("test_evaluate_rows: pass")


def main():
    test_config_covers_qd2020()
    test_rule_groups()
    test_select_parts()
    test_row_labels()
    test_from_reviewed()
    test_versions_roundtrip_and_edits()
    test_get_or_build_priority()
    test_evaluate_rows()
    print("test_rubric_interpret: pass")


if __name__ == "__main__":
    main()
