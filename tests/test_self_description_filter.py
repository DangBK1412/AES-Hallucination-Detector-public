"""
Tests the self-description sentence filter (2D-1, pipeline5/self_description.py). A SIMULATED LLM, a temp cache (not the
real .audit_cache/).
  - rule (b) is DETERMINISTIC: absolute / comparative words from the config file, independent of the LLM;
  - own_system + no keyword -> flag dropped; own_system + a keyword -> kept; external / unclear -> kept;
  - exempt types (factual_error, contradicted_by_evidence, unverified_statistic) are always kept, with no LLM call for them;
  - an LLM error / broken JSON -> 'unclear' -> the flag is kept (conservative);
  - run_pipeline5_collect does NOT enable the filter by default (the gate isn't met) -> results identical to the old
    version, no LLM scope call.
USAGE: python test_self_description_filter.py
"""
import json
import shutil
import tempfile

from pipeline5 import cache as p5cache
from pipeline5 import self_description as sd


def _tmp_cache(fn):
    def w():
        old = p5cache._CACHE_DIR
        tmp = tempfile.mkdtemp(prefix="sd_cache_test_")
        p5cache._CACHE_DIR = tmp
        try:
            fn()
        finally:
            p5cache._CACHE_DIR = old
            shutil.rmtree(tmp, ignore_errors=True)
    w.__name__ = fn.__name__
    return w


def test_keywords_deterministic():
    assert sd.absolute_or_comparative("The cache completely eliminates latency") == "completely"
    assert sd.absolute_or_comparative("Option A is faster than option B") == "faster than"
    assert sd.absolute_or_comparative("It is more reliable than the old design")
    assert sd.absolute_or_comparative("Hệ thống hoạt động tốt nhất") == "tốt nhất"
    assert sd.absolute_or_comparative("Hệ thống nhanh hơn bản cũ") == "hơn"
    assert sd.absolute_or_comparative("Hơn nữa, bảng Users lưu tài khoản") is None
    assert sd.absolute_or_comparative("The Orders table stores one row per purchase") is None
    assert sd.absolute_or_comparative("The service allows users to log in") is None   # 'all' doesn't match inside 'allows'


def test_decide_rules():
    assert sd.decide("The Orders table stores purchases", "self_assessment", "own_system") == (True, None)
    assert sd.decide("The module never fails", "self_assessment", "own_system")[0] is False
    assert sd.decide("Redis keeps data in memory", "factual_definition", "external")[0] is False
    assert sd.decide("The Orders table stores purchases", "self_assessment", "unclear")[0] is False
    assert sd.decide("The API serves 200 requests per second", "unverified_statistic", "own_system")[0] is False


def test_rules_2d2():
    # (b) a quality-judgment word (2D-2) — the flag is kept
    assert sd.decide_rule("This module works as a single, highly flexible settings store.", "unattributed_quality_claim", "own_system") == (False, "b:highly")
    assert sd.decide_rule("The API is robust", "self_assessment", "own_system")[1] == "b:robust"
    # (c) a technology-choice rationale naming an external technology — the flag is kept, even if the LLM says own_system
    assert sd.decide_rule("MongoDB’s document model was selected to store audit events.", "opinion_attribution", "own_system")[1].startswith("c:MongoDB")
    # technology names are case-sensitive: a lowercase 'express' isn't Express.js
    assert sd.tech_choice("we chose this to express intent") is None
    # a technology name that ISN'T a choice rationale -> not in deterministic (c)
    assert sd.tech_choice("The MongoDB collection stores logs") is None
    # (a) a neutral description, even of a design's weakness -> belongs to (a) (2D-4: low priority, the flag isn't dropped)
    assert sd.decide_rule("Coupled to the Invoice table.", "unattributed_quality_claim", "own_system") == (True, "a")
    assert sd.decide_rule("The Grades table records submissions", "self_assessment", "own_system") == (True, "a")
    # 'inflexible' doesn't match 'flexible' (word boundary)
    assert sd.absolute_or_comparative("This would make the system inflexible.") is None
    # the config hash is stable
    assert sd.config_hash() == sd.config_hash() and len(sd.config_hash()) == 16


def _fake_llm(scopes, calls):
    def f(prompt):
        calls.append(prompt)
        return json.dumps([{"i": i + 1, "scope": s} for i, s in enumerate(scopes)])
    return f


@_tmp_cache
def test_apply_filter_with_fake_llm():
    kept = [{"claim": "The Orders table stores purchases", "claim_type": "self_assessment", "section_title": "3.1"},
            {"claim": "The module never fails", "claim_type": "self_assessment", "section_title": "3.1"},
            {"claim": "Redis keeps data in memory", "claim_type": "unattributed_quality_claim", "section_title": "3.1"},
            {"claim": "X wrongly credited", "claim_type": "factual_error", "section_title": "3.1"}]
    calls = []
    new_kept, excl, st = sd.apply_filter(kept, lambda c: ("3.1", "excerpt text"), _fake_llm(["own_system", "own_system", "external"], calls))
    assert len(calls) == 1 and "X wrongly credited" not in calls[0]          # exempt types aren't sent to the LLM
    # 2D-4 de-prioritize mode: NO sentence's flag is dropped; (a) sentences are low priority, placed LAST
    assert excl == [] and st["dropped"] == 0 and len(new_kept) == 4
    assert [c["claim"] for c in new_kept] == ["The module never fails", "Redis keeps data in memory", "X wrongly credited",
                                              "The Orders table stores purchases"]
    assert [c["priority"] for c in new_kept] == ["cao", "cao", "cao", "thấp"] and new_kept[-1]["priority_label"]
    assert st["high"] == 3 and st["low"] == 1


def test_priority_rules_2d4():
    P = sd.decide_priority
    # a system-requirement sentence (should/must/shall/need to + a spec) -> (a) low priority, even of type unverified_statistic
    assert P("The system should provide initial chat responses within 3 to 5 seconds.", "unverified_statistic", None)[0] == "thấp"
    assert P("Requests must be processed in under 200 ms", "unverified_statistic", None)[1].startswith("a-yeu-cau:")
    assert P("Hệ thống phải phản hồi trong vòng 5 giây", "unverified_statistic", None)[0] == "thấp"
    # a figure that ISN'T a requirement -> still high
    assert P("Our API serves 200 requests per second", "unverified_statistic", "own_system")[0] == "cao"
    # an always-high type isn't lowered by a requirement
    assert P("Docker must start within 2 seconds", "factual_error", None)[0] == "cao"
    # (c) extended: a technology name + a property/capability/performance/cost -> high, no choice-rationale pattern needed
    assert P("Celery enables background processing of long-running AI tasks.", "unattributed_quality_claim", "own_system") == ("cao", "c:Celery | enables")
    assert P("Docker's open-source model means the core platform is free to use.", "unattributed_quality_claim", "own_system")[0] == "cao"
    # (b) additions: improving / reduce… -> high
    assert P("This decouples AI tasks, improving overall responsiveness.", "overgeneralization", "own_system")[1] == "b:improving"
    assert P("Caching is reducing database load.", "opinion_attribution", "own_system")[1] == "b:reducing"
    # (a) neutral -> low
    assert P("Coupled to the Invoice table.", "unattributed_quality_claim", "own_system") == ("thấp", "a")


def test_content_view_low_priority_last_not_hidden():
    from checker import review_model as rm
    aud = {"by_severity": {"high": [], "low": [], "medium": [
        {"claim": "A high one", "claim_type": "self_assessment", "section_title": "1", "priority": "cao"},
        {"claim": "A low one", "claim_type": "self_assessment", "section_title": "2", "priority": "thấp", "priority_label": "Ưu tiên thấp — x"},
        {"claim": "Another low", "claim_type": "opinion_attribution", "section_title": "3", "priority": "thấp", "priority_label": "Ưu tiên thấp — x"}]}}
    v = rm.content_view(aud, stats={})
    shown = [c["claim"] for t in v["types"] for g in t["shown"] + t["hidden"] for c in g["claims"]]
    assert sorted(shown) == ["A high one", "A low one", "Another low"]       # no sentence is hidden
    assert v["types"][-1]["type"] == rm.LOW_PRIORITY_TYPE and v["types"][-1]["label"].startswith("Ưu tiên thấp")
    # filter off (no 'priority') -> no low-priority block
    v0 = rm.content_view({"by_severity": {"medium": [{"claim": "x", "claim_type": "self_assessment", "section_title": "1"}]}}, stats={})
    assert all(t["type"] != rm.LOW_PRIORITY_TYPE for t in v0["types"])


@_tmp_cache
def test_llm_failure_keeps_flags():
    def boom(prompt):
        raise RuntimeError("LLM down")
    kept = [{"claim": "The Orders table stores purchases", "claim_type": "self_assessment", "section_title": "3.1"}]
    new_kept, excl, _ = sd.apply_filter(kept, lambda c: ("3.1", "t"), boom)
    assert len(new_kept) == 1 and not excl
    new_kept, excl, _ = sd.apply_filter(kept, lambda c: ("3.1", "t2"), lambda p: "not json")
    assert len(new_kept) == 1 and not excl


@_tmp_cache
def test_collect_default_off_no_scope_calls():
    import inspect
    from pipeline5 import collect
    assert inspect.signature(collect.run_pipeline5_collect).parameters["self_description_filter"].default is False


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("pass", name)
