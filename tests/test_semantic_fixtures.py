# -*- coding: utf-8 -*-
"""
Semantic-layer fixtures (TRK-005). THIS IS A MEASUREMENT, NOT A GUARANTEE: the model (MiniCheck roberta-large) can't
separate every component because the components overlap in meaning. The ONLY HARD invariant: the reference version
(with every component) has NO "fail" finding (no false report on compliant text).
The rest locks in the MEASURED BEHAVIOR (at the calibrated threshold) so any change to the threshold/model/excerpting
has to be updated deliberately:
  - EXPECT_BASE: each clause's status on the reference version;
  - EXPECT_DETECT: the variants where the target clause MUST drop below the reference version's level (6/16 are
    separated; 10/16 aren't — this number is reported, not hidden).
    python eval/test_semantic_fixtures.py     (slow: scores ~17 files × 16 claims with MiniCheck on CPU)
"""
import sys
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_semantic_fixtures import OUT, all_fixtures, build_all  # noqa: E402
from checker.semantic_checks import check_semantic  # noqa: E402

RANK = {"không đạt": 0, "không kiểm được": 1, "đạt": 2}
EXPECT_BASE_PASS = {"SEM-INTRO-PURPOSE-01", "SEM-OVERVIEW-FOCUS-01", "SEM-RESULTS-DESCRIBE-01", "SEM-ABSTRACT-PROBLEM-01", "SEM-ABSTRACT-APPROACH-01",
                    "SEM-ABSTRACT-SOLUTION-01"}
EXPECT_DETECT = {"SEM-OVERVIEW-ANALYZE-01": "không đạt", "SEM-CONC-RESULTS-01": "không đạt", "SEM-OVERVIEW-FOCUS-01": "không kiểm được",
                 "SEM-RESULTS-DESCRIBE-01": "không kiểm được", "SEM-ABSTRACT-PROBLEM-01": "không kiểm được", "SEM-ABSTRACT-APPROACH-01": "không kiểm được"}


_DIR = [OUT]


def run(name):
    doc = fitz.open(str(_DIR[0] / f"{name}.pdf"))
    return {f["clause_id"]: f["status"] for f in check_semantic(doc)}


def main():
    import subprocess
    import tempfile
    st = lambda: subprocess.run(["git", "status", "--porcelain", "--", "tests/fixtures"], cwd=str(Path(__file__).resolve().parent.parent), capture_output=True, text=True).stdout  # noqa: E731
    before = st()
    _DIR[0] = build_all(Path(tempfile.mkdtemp()))   # a TEMP folder: never overwrites git-tracked PDFs (round 25, task 5)
    base = run("sem_base")
    bad = []
    if any(s == "không đạt" for s in base.values()):
        bad.append(f"base có ✗: {[k for k, s in base.items() if s == 'không đạt']}")
    passes = {k for k, s in base.items() if s == "đạt"}
    if passes != EXPECT_BASE_PASS:
        bad.append(f"base ✓ khác kỳ vọng: {sorted(passes ^ EXPECT_BASE_PASS)}")
    detected = 0
    for name in all_fixtures():
        if name == "sem_base":
            continue
        cid = "SEM-" + name[len("sem_missing_"):].upper().replace("_", "-") + "-01"
        got = run(name)[cid]
        lower = RANK[got] < RANK[base[cid]]
        detected += lower
        want = EXPECT_DETECT.get(cid)
        ok = (got == want) if want else (not lower)
        print(f"[{'PASS' if ok else 'FAIL'}] {cid}: base {base[cid]} -> missing component: {got} ({'separated' if lower else 'not separated'})")
        if not ok:
            bad.append(f"{cid}: {got} (mong {want or 'không thấp hơn base'})")
    print(f"\nseparated {detected}/16 variants; ✗ on the reference version: {sum(s == 'không đạt' for s in base.values())}")
    if st() != before:
        bad.append("chạy fixture đã làm đổi eval/fixtures")
    print("PASS" if not bad else "FAIL: " + "; ".join(bad))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    from tests.model_cache import skip_without_minicheck
    skip_without_minicheck("test_semantic_fixtures")
    main()
