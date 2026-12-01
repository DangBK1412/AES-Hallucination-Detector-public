# -*- coding: utf-8 -*-
"""
Fixtures for the SEMANTIC LAYER (TRK-005): an ENGLISH reference version with every component (Introduction 6, Literature
review 3, Results 2, Conclusion 1, Abstract 4) + 16 variants, each MISSING EXACTLY ONE component (exactly one paragraph
removed). Kept separate from the deterministic fixture set (Vietnamese, 69 variants) because the MiniCheck model is English
and this layer isn't in ALL_CHECKS.
    python eval/build_semantic_fixtures.py  -> eval/fixtures/semantic/*.pdf
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_seeded_fixtures import BASE_LAYOUT, render  # noqa: E402

OUT = Path(__file__).resolve().parent / "fixtures" / "semantic"

# clause -> paragraph (exactly one paragraph per component, with clear sentences)
TEXT = {
    "SEM-INTRO-REASON-01": "We chose this topic because checking the format of a thesis by hand is slow and error-prone, and lecturers repeat the same corrections for every student every year.",
    "SEM-INTRO-PURPOSE-01": "The purpose of this study is to build an automatic tool that checks a thesis against the university formatting regulation and reports every problem to the lecturer.",
    "SEM-INTRO-OBJECT-01": "The object of the study is the PDF file of a bachelor thesis that a student of the Faculty of Information Technology submits for defence.",
    "SEM-INTRO-SCOPE-01": "The scope is limited to the formatting rules of the regulation that can be verified from the PDF file; physical binding, printing and the scientific quality of the thesis are outside the scope.",
    "SEM-INTRO-SIGNIF-SCI-01": "Scientifically, the work shows how deterministic rules and a language model can be combined while keeping every conclusion traceable to a sentence of the regulation.",
    "SEM-INTRO-SIGNIF-PRAC-01": "Practically, lecturers save review time and students receive concrete and checkable feedback before they submit their thesis.",
    "SEM-OVERVIEW-ANALYZE-01": "Smith (2019) evaluated three commercial formatting checkers and found that they cover common citation styles well, and Tran (2020) compared rule-based and learned approaches and reported that rules are more precise.",
    "SEM-OVERVIEW-GAPS-01": "However, the existing tools ignore the rules of individual universities and none of them explains a violation with the quoted clause, which remains an open problem.",
    "SEM-OVERVIEW-FOCUS-01": "This thesis therefore focuses on checking compliance with one specific regulation and on explaining every finding with the exact clause.",
    "SEM-RESULTS-DESCRIBE-01": "We ran the checker on three real theses and on a set of files with seeded faults, and measured which of the faults were detected.",
    "SEM-RESULTS-DISCUSS-01": "The measured results show that all seeded faults were detected, which agrees with Tran (2020), who also reported that rule-based checks are precise.",
    "SEM-CONC-RESULTS-01": "In summary, the checker detects all seeded faults and reports the measured value for every rule, which is the main result of this thesis.",
    "SEM-ABSTRACT-PROBLEM-01": "Checking the formatting of theses by hand is slow and error-prone.",
    "SEM-ABSTRACT-APPROACH-01": "We propose a rule-based approach that reads the layout of the PDF file.",
    "SEM-ABSTRACT-SOLUTION-01": "The tool turns every clause of the regulation into a separate check and explains each violation with that clause.",
    "SEM-ABSTRACT-RESULTS-01": "In experiments the tool detected all seeded faults and produced no false alarm on the compliant file.",
}
FILLER = "This paragraph is neutral text that does not contain any of the required components of the section it belongs to."


def _content(skip=None):
    def p(cid):
        return [("p", TEXT[cid])] if cid != skip else []

    c = [("chapter", "CHAPTER 1. INTRODUCTION"), ("h", "1.1 Background")]
    for cid in ("SEM-INTRO-REASON-01", "SEM-INTRO-PURPOSE-01", "SEM-INTRO-OBJECT-01", "SEM-INTRO-SCOPE-01", "SEM-INTRO-SIGNIF-SCI-01", "SEM-INTRO-SIGNIF-PRAC-01"):
        c += p(cid)
    c += [("p", FILLER)]
    c += [("chapter", "CHAPTER 2. OVERVIEW OF RELATED WORK"), ("h", "2.1 Existing tools")]
    for cid in ("SEM-OVERVIEW-ANALYZE-01", "SEM-OVERVIEW-GAPS-01", "SEM-OVERVIEW-FOCUS-01"):
        c += p(cid)
    c += [("p", FILLER)]
    c += [("chapter", "CHAPTER 3. THEORETICAL BACKGROUND"), ("p", FILLER), ("chapter", "CHAPTER 4. METHOD"), ("p", FILLER)]
    c += [("chapter", "CHAPTER 5. RESULTS AND DISCUSSION"), ("h", "5.1 Experiments")]
    for cid in ("SEM-RESULTS-DESCRIBE-01", "SEM-RESULTS-DISCUSS-01"):
        c += p(cid)
    c += [("p", FILLER)]
    c += [("chapter", "CHAPTER 6. CONCLUSION")] + p("SEM-CONC-RESULTS-01") + [("p", FILLER)]
    out = []
    for it in c:   # each chapter on a new page (find_content_start skips a page containing "CHAPTER 2", so chapters 1 and 2 must not share a page)
        if it[0] == "chapter" and out:
            out.append(("pagebreak",))
        out.append(it)
    return out


def _front(skip=None):
    f = [("title", "ABSTRACT")]
    for cid in ("SEM-ABSTRACT-PROBLEM-01", "SEM-ABSTRACT-APPROACH-01", "SEM-ABSTRACT-SOLUTION-01", "SEM-ABSTRACT-RESULTS-01"):
        if cid != skip:
            f.append(("line", TEXT[cid]))
    f.append(("line", FILLER))
    f.append(("pagebreak",))
    return f


def all_fixtures():
    fx = {"sem_base": (_front(), _content())}
    for cid in TEXT:
        fx[f"sem_missing_{cid[4:-3].lower().replace('-', '_')}"] = (_front(cid), _content(cid)) if not cid.startswith("SEM-ABSTRACT") else (_front(cid), _content())
    return fx


def build_all(out_dir=None):
    """out_dir=None OVERWRITES eval/fixtures/semantic (only when deliberately regenerating). Tests MUST pass a temp folder
    (round 25, task 5)."""
    out = Path(out_dir) if out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    for name, (front, content) in all_fixtures().items():
        render(out / f"{name}.pdf", front, content, BASE_LAYOUT)
    return out


if __name__ == "__main__":
    print("Wrote", build_all())
