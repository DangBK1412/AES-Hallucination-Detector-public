# -*- coding: utf-8 -*-
"""1.0.0: the constants reported in the thesis (tag thesis-results-v1) must remain intact in the release.
Reads config/default.json (layer 1, NOT merged with local / environment) and the scoring rules in quality_score.py. A
mismatch -> the test fails: never change a value to make the test pass; changing a value means the results no longer
match the thesis.
    python tests/run_all.py tests/test_thesis_constants.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import quality_score as qs  # noqa: E402
from checker import config  # noqa: E402

THESIS_CONFIG_HASH = "c90492ca9d4a96d3"
# 1.1 (v2, 3A-7): new rules are NEW keys (config.V2_RULE_KEYS); the thesis-era keys keep the thesis hash, and the full hash
# of release 1.1 is pinned separately (decision of 2026-11-19).
RELEASE_1_1_CONFIG_HASH = "b68fb5c614a144c9"


def main():
    d = json.loads((ROOT / "config" / "default.json").read_text(encoding="utf-8"))
    vr, sc = d["verdict_rules"], d["score"]
    # verdict rules
    assert vr["fuzzy_threshold"] == 85, vr            # title-match threshold
    assert vr["needs_verification_threshold"] == 60, vr   # threshold p («Needs verification» from 60 to below 85)
    assert vr["author_fuzzy_min"] == 90, vr           # author-surname similarity threshold
    assert vr["year_tolerance"] == 1, vr              # year tolerance ±1
    # per-source score weights
    w = {k: (v["enabled"], v["weight"]) for k, v in sc["criteria"].items()}
    assert w == {"existence": (True, 0.35), "completeness": (True, 0.20), "format": (True, 0.15), "semantic": (True, 0.30)}, w
    # the «existence» component score by status (the table in quality_score.py, overridden by the config's score.existence_scores)
    cfg = {k: v for k, v in sc.items() if not k.startswith("_")}
    got = {st: qs.existence_score({"status": st}, cfg) for st in
           ("VERIFIED", "NEEDS_VERIFICATION", "SUSPICIOUS", "NOT_FOUND", "HALLUCINATED")}
    assert got == {"VERIFIED": 1.0, "NEEDS_VERIFICATION": 0.6, "SUSPICIOUS": 0.3, "NOT_FOUND": 0.3, "HALLUCINATED": 0.0}, got
    # the score cap of 10 for «Hallucinated», even when the other 3 components are at their maximum
    verify = {"status": "HALLUCINATED", "semantic_score": 1.0}
    cit = {"raw": "Nguyen, A. (2020). Tieu de mau. Tap chi Mau, 1(1), 1-2. https://doi.org/10.1/abc", "title": "Tieu de mau",
           "year": "2020", "doi": "10.1/abc"}
    s_bia = qs.compute_quality_score(cit, verify)["score"]
    s_dxm = qs.compute_quality_score(cit, dict(verify, status="VERIFIED"))["score"]
    assert s_bia is not None and s_bia <= 10 < s_dxm, (s_bia, s_dxm)
    # the scoring config hash: the thesis-era keys are unchanged; the 1.1 rule keys only add to it
    assert config.config_hash(drop=config.V2_RULE_KEYS) == THESIS_CONFIG_HASH, config.config_hash(drop=config.V2_RULE_KEYS)
    assert config.config_hash() == RELEASE_1_1_CONFIG_HASH, config.config_hash()
    print(f"test_thesis_constants: 85 / 60 / 90 / ±1; weights 0.35/0.20/0.15/0.30; existence {got}; Hallucinated {s_bia} ≤ 10 "
          f"(same entry as Verified: {s_dxm}); config_hash {THESIS_CONFIG_HASH} without the 1.1 keys, "
          f"{RELEASE_1_1_CONFIG_HASH} with them -- pass")


if __name__ == "__main__":
    main()
