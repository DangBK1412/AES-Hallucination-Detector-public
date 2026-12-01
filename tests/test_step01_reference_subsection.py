"""Test: a child section of REFERENCES ("English"/"Vietnamese") must be "references",
not "content" (3rd feedback round). Run: python test_step01_reference_subsection.py"""
from step01_parse_sections import parse_sections

MD = """# CHAPTER 1. INTRODUCTION
Some text.
# CHAPTER 2. METHOD
More text.
### REFERENCES
##### English
Smith, R. (2010). A book.
##### Vietnamese
Tran, V. (2016). Mot cuon sach.
### APPENDIX A
Extra.
"""

def run():
    from citation_extractor import parse_references_from_sections
    from step01_parse_sections import attach_full_text
    secs = parse_sections(MD)
    attach_full_text(secs)
    refs = parse_references_from_sections([{"section_type": s.section_type, "title": s.title, "level": s.level,
                                            "text": s.text, "full_text": s.full_text} for s in secs])
    if len(refs) != 2:  # Smith + Tran; child sections must not be counted twice
        print("FAIL: expected 2 reference entries, got", len(refs)); raise SystemExit(1)
    got = {s.title: s.section_type for s in secs}
    want = {"CHAPTER 1. INTRODUCTION": "content", "CHAPTER 2. METHOD": "content", "REFERENCES": "references",
            "English": "references", "Vietnamese": "references", "APPENDIX A": "content"}
    bad = {k: (got.get(k), v) for k, v in want.items() if got.get(k) != v}
    if bad:
        print("FAIL", bad); raise SystemExit(1)
    print(f"OK: {len(want)}/{len(want)} sections classified correctly")

if __name__ == "__main__":
    run()
