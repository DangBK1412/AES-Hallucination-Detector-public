# -*- coding: utf-8 -*-
"""
Runs the seeded-error fixture set (eval/build_seeded_fixtures.py) through the 10
findings of checker/compliance_checks_v1.py. Each variant must satisfy TWO things:
  (1) CATCHES the seeded error correctly: every finding in `expect` has the expected status;
  (2) REPORTS NOTHING EXTRA: every other finding KEEPS the same status as on the base.
The base itself must also match BASE_EXPECTED (not just "no errors").

    python eval/test_seeded_fixtures.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.build_seeded_fixtures import build_all, all_variants, OUT_DIR, REFERENCE_FONTS
from checker.compliance_checks_v1 import run_all, label, PASS, UNK, FAIL, NA

# The base's CORRECT statuses. EVERY "fail"/"unverifiable" below is a DELIBERATE EXCEPTION,
# not a bug -- DON'T "fix" it just to turn things green:
#   FMT-MARGIN-01  = "?": the bottom margin can never be proven "pass" from a PDF (see check_margins).
#   CITE-DUTY-01/presence = "?": "has citations" doesn't prove EVERY idea was cited.
#   STRUCT-CONTENT-PAGECOUNT-02 = FAIL: the base is deliberately SHORT (~6 content pages) so the suite runs
#       fast (33+ PDFs). The positive length case is `pages_40` (exactly 40 pages -> pass) and the boundary case is
#       `pages_39` (39 pages -> fail). Do NOT lengthen the base to "fix" this exception.
# Every other finding of the base MUST be "pass".
BASE_EXPECTED = {
    "FMT-FONT-01": PASS,
    "FMT-MARGIN-01": UNK,
    "FMT-PAGENUM-01": PASS,
    "CITE-DUTY-01/presence": UNK,
    "CITE-DUTY-01/xref": PASS,
    "REFLIST-APA-STYLE-01": PASS,
    "SUBSEC-MINCOUNT-01": PASS,
    "ABBR-LIST-01": PASS,
    "ABBR-FIRSTDEF-01": PASS,
    "TABFIG-MENTION-01": PASS,
    "ABBR-XREF-01/missing": PASS,
    "ABBR-XREF-01/unused": PASS,
    "ABBR-SORT-01": PASS,
    "ABBR-USAGE-01": PASS,
    "STRUCT13-THANKS-01": PASS,
    "STRUCT13-DECLARATION-01": PASS,
    "STRUCT13-ABSTRACT-01/vi": PASS,
    "STRUCT13-ABSTRACT-01/en": PASS,
    "STRUCT13-TOC-01": PASS,
    "STRUCT13-FIGLIST-01": PASS,
    "STRUCT13-TABLIST-01": PASS,
    "STRUCT13-REFLIST-01": PASS,
    "STRUCT-01": PASS,
    "TABFIG-NUMBERING-01/figure": PASS,
    "TABFIG-NUMBERING-01/table": PASS,
    "TABFIG-NUMBERING-01/equation": PASS,
    "TABFIG-CAPTION-POS-01": PASS,
    "FMT-LINESPACING-01": PASS,
    "FMT-INDENT-01": PASS,
    "SUBSEC-DEPTH-01": PASS,
    "TABFIG-CITATION-01": PASS,
    "APPENDIX-01": PASS,
    "REFLIST-LANG-01": PASS,
    "REFLIST-SORT-01": PASS,
    "REFLIST-FORMAT-BOOK-01": PASS,
    "REFLIST-FORMAT-JOURNAL-01": PASS,
    "REFLIST-FORMAT-CHAPTER-01": PASS,
    "REFLIST-FORMAT-CONFERENCE-01": PASS,
    "REFLIST-FORMAT-THESIS-01": PASS,
    "REFLIST-FORMAT-ORG-01": PASS,
    "REFLIST-FORMAT-INTERNET-01": PASS,
    # The base is deliberately SHORT (~5 content pages, so the suite runs fast): does NOT reach 40 pages.
    # The positive length case is pages_40; the boundary case is pages_39.
    "STRUCT-CONTENT-PAGECOUNT-02": FAIL,
    # ---- batch 4 (5th feedback round) ----
    "FMT-PAGESIZE-01": PASS,
    "FMT-TABLE-ORIENT-01": NA,      # the base has no landscape table page: no object to check
    "CITE-AUTHOR-COUNT-01": PASS,
    "CITE-INTEXT-FORMAT-01": PASS,
    "CITE-LONGQUOTE-01": NA,        # the base has no long quotation: no object to check
    "REFLIST-STRUCTURE-01": PASS,
    "LEGALDOC-FORMAT-01": PASS,
    "STRUCT13-ABSTRACT-01/length-vi": PASS, "STRUCT13-ABSTRACT-01/length-en": PASS,
    "STRUCT13-COVER-01": PASS,
    "STRUCT13-SUBCOVER-01": PASS,
    "CAP-CONTENT-START": PASS, "CAP-BODY-CLASSIFY": PASS, "CAP-REFLIST-PARSE": PASS,
    "CAP-REFLIST-TYPE": PASS, "CAP-CAPTION-DETECT": PASS,
}


def statuses(pdf):
    return {label(f): f for f in run_all(pdf)}


def _fixtures_status():
    """The git status of eval/fixtures (modified/untracked). Running the test must NOT change it."""
    import subprocess
    r = subprocess.run(["git", "status", "--porcelain", "--", "tests/fixtures"], cwd=str(Path(__file__).resolve().parent.parent), capture_output=True, text=True)
    return r.stdout


def main():
    import tempfile
    before = _fixtures_status()
    if REFERENCE_FONTS:
        out = build_all(Path(tempfile.mkdtemp()))   # generated into a TEMP folder, never overwriting git-tracked PDFs
    else:
        # 1.0.0: a machine without the original fonts (Windows' Times New Roman / Arial, e.g. Docker Linux): rebuilding
        # would embed a different font and FMT-FONT-01 would CORRECTLY report «fail». Checks the committed PDFs instead
        # (byte-identical to a build with the original fonts).
        print("  (no original fonts on this machine: checking the committed fixtures in tests/fixtures/seeded/, not rebuilding)")
        out = OUT_DIR
    report, ok_all = {}, True

    base = statuses(out / "base.pdf")
    no_sev = [k for k, f in base.items() if not k.startswith("CAP-") and f.get("severity") not in ("nặng", "bắt buộc", "khuyến nghị / lệch nhẹ")]
    if no_sev:
        print("[FAIL] findings missing a severity:", no_sev)
        sys.exit(1)
    base_fail = {k: (base[k]["status"], v) for k, v in BASE_EXPECTED.items() if base[k]["status"] != v}
    report["base"] = {"ok": not base_fail, "mismatch": base_fail,
                      "messages": {k: f["message"] for k, f in base.items()}}
    ok_all &= not base_fail
    print(f"[{'PASS' if not base_fail else 'FAIL'}] base" + (f"  {base_fail}" if base_fail else ""))
    for k, f in base.items():
        if k in base_fail:
            print(f"        {k}: {f['message']}")

    for name, v in all_variants().items():
        got = statuses(out / f"{name}.pdf")
        caught = {k: got[k]["status"] for k in v["expect"]}
        missed = {k: (got[k]["status"], want) for k, want in v["expect"].items() if got[k]["status"] != want}
        extra = {k: (base[k]["status"], got[k]["status"]) for k in base
                 if k not in v["expect"] and got[k]["status"] != base[k]["status"]}
        sev_bad = {k: (got[k].get("severity"), want) for k, want in v.get("severity", {}).items() if got[k].get("severity") != want}
        ok = not missed and not extra and not sev_bad
        ok_all &= ok
        report[name] = {"fault": v["fault"], "ok": ok, "caught": caught, "missed": missed, "extra": extra,
                        "messages": {k: got[k]["message"] for k in v["expect"]}}
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {v['fault']}")
        for k in missed:
            print(f"        NOT CAUGHT {k}: got {got[k]['status']}, expected {v['expect'][k]} — {got[k]['message']}")
        for k, (g, want) in sev_bad.items():
            print(f"        WRONG SEVERITY {k}: got {g!r}, expected {want!r}")
        for k, (b, g) in extra.items():
            print(f"        EXTRA REPORT {k}: base={b} → {g} — {got[k]['message']}")

    with open(Path(__file__).resolve().parent / "seeded_fixture_results_2026-09-24.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    after = _fixtures_status()
    if after != before:
        print("[FAIL] running the fixtures changed eval/fixtures:", after)
        sys.exit(1)
    print("  eval/fixtures untouched (git status unchanged): OK")
    print("\nALL PASS" if ok_all else "\nSOME VARIANTS FAILED")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
