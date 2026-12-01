from sympy import re

from citation_extractor import parse_references
from step05_z3 import load_sections


_SECTIONS = r"C:\Users\anhem\Downloads\citation_checker\output2_sections.json"
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
if not _os.path.isfile(_SECTIONS):   # 2F-2 task 0b
    print(f"test_citation_extract.py: SKIPPED — missing a file outside the repo {_SECTIONS} (old parse_sections output, not in git)")
    _sys.exit(0)
sections = load_sections(_SECTIONS)

content_sections = [s for s in sections if s["section_type"] == "content"]

all_text = " ".join(s.get("full_text", "") or s.get("text", "") for s in content_sections)
# citation_pattern = re.compile(r"\([A-ZÀ-Ỹ][a-zà-ỹ]+.*?,\s*\d{4}\)")
# n_citations = len(citation_pattern.findall(all_text))
n_citations = len(parse_references(all_text))

print(f"n_citations: {n_citations}")