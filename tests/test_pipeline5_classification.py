"""
Pure unit tests for the whole-document audit classification safety-net in
run_pipeline_5.py -- _reclassify() and _contradiction_flag(). Fast,
deterministic, no LLM / no model load.

Covers:
  * _contradiction_flag()          -- reason text vs claim_type consistency
  * _reclassify() opinion split    -- speaker vs bare quality adjective
  * _reclassify() unverified_statistic guard -- must carry a real quantity
    signal (number, "X times", time-window + trend); qualitative sentences
    ("Polyglot programming is supported.") get rerouted.

USAGE:
    python test_pipeline5_classification.py
"""

import json

from run_pipeline_5 import (_contradiction_flag, _reclassify, _QUANTITY_SIGNAL_RE,
                            _check_factual_errors_in_chunk, _factual_finding_in_scope,
                            _factual_claim_is_comparison, _contra_domain_match_ok,
                            _CONTRA_AIM_FRAMING_RE, _check_contradictions, _contra_load_evidence,
                            _contra_why_number_mismatch, SEVERITY_BY_TYPE, ACTION_BY_TYPE)


def test_contradiction_flag() -> None:
    # reason describes a plain/clear definition but claim_type is a
    # "problem" type -> flagged for manual review.
    for ctype in ("overgeneralization", "opinion_attribution",
                  "self_assessment", "unattributed_quality_claim"):
        assert _contradiction_flag(ctype, "This is a clear definition of the term."), ctype
        assert _contradiction_flag(ctype, "Straightforward factual statement."), ctype

    # consistent -> not flagged
    assert _contradiction_flag("overgeneralization", "Broad claim with no data.") == ""
    assert _contradiction_flag("factual_definition", "This is a clear definition.") == ""
    print("test_contradiction_flag -- passed")


def test_opinion_attribution_split() -> None:
    # opinion labelled by LLM, NO speaker in the sentence, but a quality
    # adjective -> unattributed_quality_claim
    assert _reclassify("It is simple to use and very robust.",
                       "opinion_attribution", "2.1.4 Advantages") == "unattributed_quality_claim"
    # real speaker present -> stays opinion_attribution
    assert _reclassify("Developers say it is the way to go.",
                       "opinion_attribution", "2.1.4 Advantages") == "opinion_attribution"
    print("test_opinion_attribution_split -- passed")


def test_unverified_statistic_needs_a_number() -> None:
    # --- NO quantitative signal -> must NOT stay unverified_statistic ---
    no_number = [
        "Polyglot programming is supported.",
        "Data consistency can therefore be difficult.",
        "Adding features gets increasingly difficult as the code base expands.",
        "Microservices success demands a developed DevOps culture.",
        "This allows for faster progress for those with React.js knowledge.",
    ]
    for claim in no_number:
        assert not _QUANTITY_SIGNAL_RE.search(claim), f"regex wrongly sees a number in: {claim!r}"
        got = _reclassify(claim, "unverified_statistic", "2.2. Microservices")
        assert got != "unverified_statistic", f"{claim!r} -> {got!r}, expected a reroute"

    # --- REAL quantitative signal -> must STAY unverified_statistic ---
    has_number = [
        "AWS operates in 25 regions distributed over six continents.",
        "Up to 10% conversion uplift was observed.",
        "The service is 3 times faster than the previous version.",
        "Quiz app usage increased by 40% over the last year.",
        "It handles 3.2 million users at peak.",
        "Latency dropped to 200 ms after the migration.",
    ]
    for claim in has_number:
        assert _QUANTITY_SIGNAL_RE.search(claim), f"regex missed the number in: {claim!r}"
        got = _reclassify(claim, "unverified_statistic", "2.3. AWS")
        assert got == "unverified_statistic", f"{claim!r} -> {got!r}, expected unverified_statistic kept"

    print("test_unverified_statistic_needs_a_number -- passed")


def test_self_assessment_vs_unattributed_quality_claim() -> None:
    # --- own product (subject = "the system" / own-project section) + a
    #     quality adjective -> self_assessment, NOT design_specification ---
    assert _reclassify(
        "Users can utilize the system with ease because it is kept simple.",
        "design_specification", "6.1. Significance") == "self_assessment"
    assert _reclassify(
        "The system is user-friendly and simple to understand.",
        "unattributed_quality_claim", "6.1. Significance") == "self_assessment"
    # subject named nowhere in the sentence, but the section is about the
    # authors' own project ("Aim and Objective") -> self_assessment
    assert _reclassify(
        "the main objective is to provide a user-friendly environment for all users",
        "unattributed_quality_claim", "1.2. Aim and Objective") == "self_assessment"

    # --- third-party technology + quality adjective -> stays
    #     unattributed_quality_claim even if the LLM guessed self_assessment ---
    assert _reclassify(
        "MongoDB is useful and simple to use for cloud-native apps.",
        "self_assessment", "2.1.7. The reason to choose MERN stack") == "unattributed_quality_claim"
    assert _reclassify(
        "It is simple to configure and aids with customization.",
        "unattributed_quality_claim", "2.1.2. How MERN works") == "unattributed_quality_claim"
    # a third-party name inside an own-project section must NOT flip to
    # self_assessment
    assert _reclassify(
        "Nest.js offers a scalable and simple to maintain architecture.",
        "unattributed_quality_claim", "5.4. Final product") == "unattributed_quality_claim"
    print("test_self_assessment_vs_unattributed_quality_claim -- passed")


def test_contradiction_flag_no_action_needed() -> None:
    # action=no_action_needed but the reason text is critical / evidence-
    # seeking -> flag for review (category may be hiding a real issue)
    assert _contradiction_flag(
        "design_specification",
        "The claim assumes ease of use for all users without specific support.",
        "no_action_needed")
    assert _contradiction_flag(
        "design_specification",
        "a description that lacks supporting evidence",
        "no_action_needed")

    # genuine design spec, neutral reason -> not flagged
    assert _contradiction_flag(
        "design_specification",
        "This is a design decision describing the system's scope.",
        "no_action_needed") == ""
    # critical reason but the action is NOT no_action_needed -> this branch
    # does not fire (handled elsewhere)
    assert _contradiction_flag(
        "factual_definition", "stated without evidence", "add_citation") == ""
    print("test_contradiction_flag_no_action_needed -- passed")


def test_factual_error_shape() -> None:
    """Step 2: _check_factual_errors_in_chunk() turns the LLM's JSON output
    into a dict with the SAME SHAPE as other claims (offline -- mock llm_call_fn)."""
    chunk = {"section_title": "2.1.3. MERN use cases",
             "text": "Express employs a virtual DOM to update the UI efficiently."}

    def _mock_hit(_prompt):
        return json.dumps([{
            "claim": "Express employs a virtual DOM to update the UI efficiently.",
            "attributed_to": "Express", "actually_belongs_to": "React",
            "why": "The virtual DOM is React's mechanism; Express is a server framework.",
            "why_vi": "Virtual DOM là cơ chế của React; Express là framework phía máy chủ.",
            "confidence": 0.95,
        }])

    # use_cache=False on ALL test calls: the same `chunk` (= the same rendered
    # prompt) is fed through SEVERAL different mocks in this test -- with the
    # default cache (True), the 2nd/3rd calls would HIT the 1st call's cache
    # instead of actually calling their own mock, faking the test result.
    out = _check_factual_errors_in_chunk(chunk, _mock_hit, use_cache=False)
    assert len(out) == 1
    r = out[0]
    assert r["claim_type"] == "factual_error"
    assert r["severity"] == SEVERITY_BY_TYPE["factual_error"] == "high"
    assert r["suggested_action"] == ACTION_BY_TYPE["factual_error"] == "fix_content"
    assert r["confidence"] == 0.95
    assert "React" in r["reason"] and "Express" in r["reason"]
    assert r["reason_vi"] and r["claim_vi"]
    assert r["review_flag"] is False

    # no mis-attribution -> [] -> no claim produced
    assert _check_factual_errors_in_chunk(chunk, lambda _p: "[]", use_cache=False) == []
    # junk / unparseable -> [] (doesn't raise)
    assert _check_factual_errors_in_chunk(chunk, lambda _p: "sorry, no JSON here", use_cache=False) == []
    print("test_factual_error_shape -- passed")


def test_factual_error_scope_option_b() -> None:
    """option (b): BOTH sides must be specific PRODUCT names. If one side is an
    architecture/design-pattern name -> out of scope, NOT flagged."""
    # product vs. product -> in scope
    assert _factual_finding_in_scope("Express", "React") is True
    assert _factual_finding_in_scope("Node.js", "Nginx") is True
    # one side is a pattern/architecture name -> out of scope
    assert _factual_finding_in_scope("event-driven architecture", "event sourcing") is False
    assert _factual_finding_in_scope("React", "CQRS") is False
    assert _factual_finding_in_scope("microservices", "monolithic") is False
    assert _factual_finding_in_scope("MVC", "MVVM") is False
    # empty / '?' / null-ish -> out of scope
    assert _factual_finding_in_scope("", "React") is False
    assert _factual_finding_in_scope("Kafka", "?") is False
    assert _factual_finding_in_scope("Express.js", "None") is False
    assert _factual_finding_in_scope("React", "itself") is False
    # the same technology after normalization (the model contradicting itself) -> out of scope
    assert _factual_finding_in_scope("React", "React.js") is False
    assert _factual_finding_in_scope("Node", "Node.js") is False
    # but MongoDB vs "SQL databases (MySQL, PostgreSQL)" is still in scope
    assert _factual_finding_in_scope("MongoDB", "SQL databases (e.g., MySQL, PostgreSQL)") is True

    # a real borderline case (found in a lecturer-mode run after the merge) --
    # an offline regression gate: the LLM returns a swap between 2 architecture names ->
    # _check_factual_errors_in_chunk must DROP it, returning []
    chunk = {"section_title": "2.5.5. EDA and Microservices",
             "text": ("These events are not thrown away after being read, unlike in plain "
                      "message queues, and remain readable by later subscribers.")}

    def _mock_arch_swap(_prompt):
        return json.dumps([{
            "claim": "These events are not thrown away after being read ...",
            "attributed_to": "event-driven microservices architecture",
            "actually_belongs_to": "event sourcing",
            "why": "Durable event log is an event-sourcing property.",
            "why_vi": "Log sự kiện bền vững là đặc điểm của event sourcing.",
            "confidence": 0.7,
        }])

    assert _check_factual_errors_in_chunk(chunk, _mock_arch_swap, use_cache=False) == []
    print("test_factual_error_scope_option_b -- passed")


def test_factual_error_comparative_option_i() -> None:
    """option (i): a CORRECT COMPARISON sentence ('A has X, B lacks X') is NOT a
    mis-attribution -- a general pattern, not a React/Angular-specific patch."""
    # needs BOTH signals: a 'lacking' phrase + a contrastive connective
    assert _factual_claim_is_comparison(
        "Because Angular uses TypeScript it protects against errors. However, React "
        "falls short in this regard.") is True
    assert _factual_claim_is_comparison(
        "The MEAN stack defends against code flaws, whereas the MERN stack does not "
        "offer that protection.") is True
    assert _factual_claim_is_comparison(
        "Unlike Redis, Memcached lacks native persistence.") is True
    # NOT a comparison: a sentence CREDITING a product with a feature -> must still be caught
    assert _factual_claim_is_comparison(
        "Express employs a virtual DOM to update the UI.") is False
    assert _factual_claim_is_comparison(
        "MongoDB enforces a rigid predefined table schema.") is False
    # only 1 signal (no contrastive word) -> not counted as a comparison
    assert _factual_claim_is_comparison("React lacks a virtual DOM.") is False

    # end-to-end through _check_factual_errors_in_chunk: the LLM returns a React
    # vs Angular finding on a comparison sentence -> must be DROPPED
    chunk = {"section_title": "2.1.5. Disadvantages",
             "text": ("Because Angular uses TypeScript, it protects against common code "
                      "errors. However, React falls short in this regard.")}

    def _mock_compare(_prompt):
        return json.dumps([{
            "claim": "Because Angular uses TypeScript, it protects against common code "
                     "errors. However, React falls short in this regard.",
            "attributed_to": "React", "actually_belongs_to": "Angular",
            "why": "Type safety via TypeScript is an Angular characteristic.",
            "why_vi": "An toàn kiểu nhờ TypeScript là đặc điểm của Angular.",
            "confidence": 0.9,
        }])

    assert _check_factual_errors_in_chunk(chunk, _mock_compare, use_cache=False) == []
    print("test_factual_error_comparative_option_i -- passed")


def test_contradiction_domain_match() -> None:
    """Step 3 (a): a metric can only contradict a claim in the SAME domain."""
    sec = "Account security, learner data stays confidential; we never keep sensitive personal details."
    rel = "the scan lists a total of 6 bugs under Reliability, which earned a D grade"
    smell = "For Maintainability, the report shows 214 code smells"
    hotspot = "For Security Reviews, the report shows 41 security hotspots"
    # security claim <- security metric  or reliability metric
    assert _contra_domain_match_ok(sec, rel) is True
    assert _contra_domain_match_ok(sec, hotspot) is True
    # usability claim <- there's NO usability metric -> never flagged
    assert _contra_domain_match_ok("provide a user-friendly environment for all users", smell) is False
    assert _contra_domain_match_ok("The system is user-friendly and simple to understand.", rel) is False
    # a claim with no clear technical domain -> not flagged
    assert _contra_domain_match_ok("Quiz applications for leisure are quite popular.", rel) is False
    # maintainability claim <- code smell metric
    assert _contra_domain_match_ok("The codebase is clean and highly maintainable.", smell) is True
    # (b) a goal-type sentence
    assert bool(_CONTRA_AIM_FRAMING_RE.search("The main objective is to provide a user-friendly environment"))
    print("test_contradiction_domain_match -- passed")


def test_check_contradictions_offline() -> None:
    """Step 3 end-to-end with a mock llm_call_fn + fake sections."""
    sections = [
        {"section_type": "content", "title": "5.2.1. Code quality analysis and security testing",
         "full_text": "Overall, the scan lists a total of 6 bugs under Reliability, which earned a "
                       "D grade. For Security Reviews, the report shows 41 security hotspots."},
        {"section_type": "content", "title": "6.1. Significance", "full_text": "..."},
    ]
    assert len(_contra_load_evidence(sections)) >= 1  # a numeric sentence was extracted

    kept = [
        {"claim": "Account security, learner data stays confidential; we never keep sensitive personal details.",
         "claim_type": "unattributed_quality_claim", "section_title": "6.1. Significance",
         "claim_vi": "Bảo mật dữ liệu..."},
        {"claim": "The system is user-friendly and simple to understand.",
         "claim_type": "self_assessment", "section_title": "6.1. Significance", "claim_vi": "..."},
        {"claim": "The main objective is to provide a friendly environment for all users.",
         "claim_type": "overgeneralization", "section_title": "1.2. Aim and Objective", "claim_vi": "..."},
    ]

    def _mock(prompt):
        # the model says 'contradicted' for the security claim, 'unrelated' for the rest
        if "confidential" in prompt:
            return json.dumps({
                "verdict": "contradicted",
                "evidence_quote": "For Security Reviews, the report shows 41 security hotspots.",
                "why": "41 security hotspots is a materially high count, inconsistent with "
                       "the claim that learner data stays confidential.",
                "why_vi": "41 điểm rủi ro bảo mật là con số cao, mâu thuẫn với khẳng định bảo mật.",
                "confidence": 0.85})
        return json.dumps({"verdict": "unrelated", "evidence_quote": "", "why": "", "confidence": 0.5})

    out = _check_contradictions(kept, sections, _mock, max_workers=1, use_cache=False)
    # only flags the security claim; user-friendly -> unrelated; aim -> already removed by (b)
    assert len(out) == 1
    f = out[0]
    assert f["claim_type"] == "contradicted_by_evidence"
    assert f["severity"] == "high" and f["suggested_action"] == "fix_content"
    assert "confidential" in f["claim"]
    assert f["reason_vi"].startswith("Mâu thuẫn với số liệu")
    print("test_check_contradictions_offline -- passed")


def test_check_contradictions_domain_scan_source() -> None:
    """Candidate source #2: the classifier MISSES the flagship claim -> the
    domain scan still adds it to the pool from the §6.1 text."""
    sections = [
        {"section_type": "content", "title": "5.2.1. Code quality analysis and security testing",
         "full_text": "For Security Reviews, the report shows 41 security hotspots that need review."},
        {"section_type": "content", "title": "6.1. Significance",
         "full_text": "The system is user-friendly and simple. Account security, learner data "
                      "stays confidential; sensitive personal details are never kept. The design is nice."},
    ]
    kept = []   # the classifier produced no candidates

    def _mock(prompt):
        if "confidential" in prompt:
            return json.dumps({
                "verdict": "overreach",
                "evidence_quote": "For Security Reviews, the report shows 41 security hotspots that need review.",
                "why": "41 security hotspots is a high count that undermines a blanket "
                       "confidentiality guarantee.",
                "why_vi": "41 điểm rủi ro là con số cao, mâu thuẫn với cam kết bảo mật tuyệt đối.",
                "confidence": 0.8})
        return json.dumps({"verdict": "unrelated", "evidence_quote": "", "why": "", "confidence": 0.4})

    out = _check_contradictions(kept, sections, _mock, max_workers=1, use_cache=False)
    assert len(out) == 1
    assert "confidential" in out[0]["claim"]
    assert out[0]["claim_type"] == "contradicted_by_evidence"
    # "The system is user-friendly and simple." -> usability domain, there's no
    # usability metric -> _one() returns None (not flagged)
    print("test_check_contradictions_domain_scan_source -- passed")


def test_contra_why_number_mismatch() -> None:
    """An extra guardrail: the numbers in `why` must match evidence_quote."""
    ev = "For Security Reviews, the report shows 41 security hotspots."
    # matches -> ''
    assert _contra_why_number_mismatch("41 security hotspots is a high count.", ev) == ""
    # the model made up '23' (run 3) -> a mismatch description
    m = _contra_why_number_mismatch("23 security hotspots indicate serious flaws.", ev)
    assert m and "23" in m
    # years + small counts are ignored
    assert _contra_why_number_mismatch("since 2020 there is at least 1 major issue", ev) == ""
    # a % mismatch -> mismatch
    ev2 = "the code shows 9% duplications"
    assert _contra_why_number_mismatch("a 40% duplication rate is very high", ev2)
    assert _contra_why_number_mismatch("9% duplication is above threshold", ev2) == ""

    # end-to-end: a finding with a number mismatch -> review_flag=True (still a finding)
    sections = [
        {"section_type": "content", "title": "5.2.1. Testing",
         "full_text": "For Security Reviews, the report shows 41 security hotspots that need review."},
        {"section_type": "content", "title": "6.1. Significance", "full_text": "..."},
    ]
    kept = [{"claim": "Account security, learner data stays confidential; sensitive details not kept.",
             "claim_type": "unattributed_quality_claim", "section_title": "6.1. Significance",
             "claim_vi": "..."}]

    def _mock_wrongnum(_p):
        return json.dumps({
            "verdict": "contradicted",
            "evidence_quote": "For Security Reviews, the report shows 41 security hotspots that need review.",
            "why": "23 security hotspots is a materially high count that breaks the confidentiality claim.",
            "why_vi": "23 điểm rủi ro là con số cao, phá vỡ cam kết bảo mật.",
            "confidence": 0.8})

    out = _check_contradictions(kept, sections, _mock_wrongnum, max_workers=1, use_cache=False)
    assert len(out) == 1
    assert out[0]["review_flag"] is True and "23" in out[0]["review_reason"]
    print("test_contra_why_number_mismatch -- passed")


if __name__ == "__main__":
    test_contradiction_flag()
    test_opinion_attribution_split()
    test_unverified_statistic_needs_a_number()
    test_self_assessment_vs_unattributed_quality_claim()
    test_contradiction_flag_no_action_needed()
    test_factual_error_shape()
    test_factual_error_scope_option_b()
    test_factual_error_comparative_option_i()
    test_contradiction_domain_match()
    test_check_contradictions_offline()
    test_check_contradictions_domain_scan_source()
    test_contra_why_number_mismatch()
    print("\nAll pipeline-5 classification unit tests passed.")
