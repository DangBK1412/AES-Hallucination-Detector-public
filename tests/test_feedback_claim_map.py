# -*- coding: utf-8 -*-
"""Tests mapping claims -> feedback sentences (feedback_claim_map.py). Data = 1 feedback + REAL claims from one /report run (taken verbatim)."""
from feedback_claim_map import map_claims_to_feedback

FEEDBACK = (
    "1. The excerpt acknowledges concurrency as a first-class design concern, which is a necessary foundation, though it does not specify any concrete "
    "technology—such as a load balancer, message queue, or asynchronous processing framework—that would enable responsiveness under thousands of simultaneous connections.\n"
    "2. The most significant gap is that the excerpt fails to mention how the system handles data consistency or response time during peak traffic, such as during "
    "high-traffic exam result announcements, which are precisely the scenarios where responsiveness under thousands of connections is critical.\n"
    "3. The student should specify how the system uses a technology like a message queue (e.g., Kafka or RabbitMQ) or asynchronous processing to decouple result "
    "delivery from user request handling, ensuring responsiveness during peak loads."
)
CLAIMS = [
    "The excerpt acknowledges concurrency as a first-class design concern",
    "The excerpt covers a load balancer",
    "The excerpt covers a message queue",
    "The excerpt covers an asynchronous processing framework",
    "The excerpt focuses only on schema validation",
    "The excerpt covers data consistency",
    "The excerpt covers response time during peak traffic",
]


def test_mapping():
    mc = [{"claim": c, "supported": True, "confidence": 0.5} for c in CLAIMS]
    v = map_claims_to_feedback(FEEDBACK, mc)
    where = {m["claim"]: i for i, s in enumerate(v["sentences"]) for m in s["claims"]}
    assert len(v["sentences"]) == 3
    assert where["The excerpt acknowledges concurrency as a first-class design concern"] == 0
    assert where["The excerpt covers a load balancer"] == 0
    assert where["The excerpt covers an asynchronous processing framework"] == 0
    assert where["The excerpt covers data consistency"] == 1
    assert where["The excerpt covers response time during peak traffic"] == 1
    # a contrasting claim added by the splitter, NOT present in the comment -> must be left "untraceable", never forced into a match
    assert [m["claim"] for m in v["unmapped"]] == ["The excerpt focuses only on schema validation"]
    # every claim appears exactly once
    assert sum(len(s["claims"]) for s in v["sentences"]) + len(v["unmapped"]) == len(CLAIMS)
    print("test_mapping -- passed")


def test_empty_inputs():
    assert map_claims_to_feedback("", None) == {"sentences": [], "unmapped": []}
    v = map_claims_to_feedback("Only one sentence here.", [{"claim": "zzz qqq"}])
    assert v["unmapped"] and not v["sentences"][0]["claims"]
    print("test_empty_inputs -- passed")


if __name__ == "__main__":
    test_mapping()
    test_empty_inputs()
