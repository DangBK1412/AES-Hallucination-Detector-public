"""
A module splitting a .md file (converted from PDF) into structured chunks.

USAGE:
    python parse_sections.py path_to_file.md
    # or import and call the function directly from other code:
    from parse_sections import parse_file
    sections = parse_file("bai_luan.md")

EXPECTED INPUT: a .md file with 2 kinds of anchors:
    1. Standard markdown headings: #, ##, ###, ####, #####
    2. (Optional) page markers of the form: <!-- Trang N --> or <!-- Page N -->
       If your file has no page markers, the code still runs normally,
       page_start/page_end will just be None.

OUTPUT: a list of Sections, each Section has:
    - level: the heading level (1=highest)
    - title: the title
    - section_type: "boilerplate" | "abstract" | "references" | "content"
    - page_start: the starting page (None if there's no marker)
    - text: the plain content (page markers removed from the text)
    - full_text: the content including nested child sections (used for grading, logic checks)
"""

import json
import re
import unicodedata
import sys
from dataclasses import asdict, dataclass


# ---------------------------------------------------------------------------
# Classification config — ADJUST THIS LIST to match the actual language/structure
# of the TDTU rubric (e.g. for a fully Vietnamese file, add "LỜI CẢM ƠN",
# "MỤC LỤC", "DANH MỤC HÌNH ẢNH"... to BOILERPLATE_TITLES)
# ---------------------------------------------------------------------------
BOILERPLATE_TITLES = {
    "ACKNOWLEDGEMENTS", "LỜI CẢM ƠN",
    "DECLARATION OF AUTHORSHIP", "LỜI CAM ĐOAN",
    "TABLE OF CONTENTS", "MỤC LỤC",
    "LIST OF ABBREVIATIONS", "DANH MỤC TỪ VIẾT TẮT",
    "LIST OF FIGURES", "DANH MỤC HÌNH ẢNH",
    "LIST OF TABLES", "DANH MỤC BẢNG BIỂU",
}

PAGE_MARKER_PATTERN = re.compile(r"<!--\s*(?:Trang|Page)\s+(\d+)\s*-->", re.IGNORECASE)
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.*)$")

# Recognizes a real "Chương/Chapter" heading (not the cover page) -- supports both
# Roman numerals (CHAPTER I) and ordinary numbers (CHƯƠNG 1), with/without a double space
CHAPTER_PATTERN = re.compile(
    r"^(CHAPTER|CHƯƠNG)\s+([IVXLCDM]+|\d+)", re.IGNORECASE
)


@dataclass
class Section:
    level: int
    title: str
    section_type: str
    page_start: int | None
    text: str
    full_text: str = ""  # set via attach_full_text(), including child-section content


def clean_title(raw_title: str) -> str:
    """Removes leftover markdown/HTML formatting characters from a title, e.g.:
    '_5.3.1._** **_<mark>Several concurrent users</mark>_' -> '5.3.1. Several concurrent users'
    Cause: some OCR/PDF->md conversion tools insert <mark>, **, _ to
    mark highlighting/bold right inside the heading's text."""
    t = re.sub(r"<mark>|</mark>", "", raw_title)   # remove <mark> tags
    t = re.sub(r"[*_]+", "", t)                     # remove markdown bold/italic characters
    return re.sub(r"\s+", " ", t).strip()


# 3A-7 (v2) fix 3: the reference-list heading in other forms — Vietnamese «Nguồn tham khảo» (and «Danh mục / Danh sách (các)
# tài liệu tham khảo», already caught by «TÀI LIỆU THAM KHẢO»), a title stored with decomposed accents (NFD), and common
# French / German / Spanish / Portuguese headings. «LITERATUR» / «QUELLEN…» only as the WHOLE title (after an optional number).
_REFERENCE_TITLE_PARTS = ("REFERENCE", "TÀI LIỆU THAM KHẢO", "NGUỒN THAM KHẢO", "BIBLIOGRAPH", "WORKS CITED", "RÉFÉRENCES",
                          "REFERENCIAS", "REFERÊNCIAS", "BIBLIOGRAFÍA", "LITERATURVERZEICHNIS", "QUELLENVERZEICHNIS")
_REFERENCE_TITLE_WHOLE = re.compile(r"^(?:(?:\d{1,2}|[IVXLC]{1,6})\s*[.:)]\s*)?LITERATUR$")


def classify_title(title: str) -> str:
    t = unicodedata.normalize("NFC", title).strip().upper().strip("*")
    if t in BOILERPLATE_TITLES:
        return "boilerplate"
    if any(p in t for p in _REFERENCE_TITLE_PARTS) or _REFERENCE_TITLE_WHOLE.match(t):
        return "references"
    if "ABSTRACT" in t or "TÓM TẮT" in t:
        return "abstract"
    return "content"


def parse_sections(md_text: str) -> list[Section]:
    lines = md_text.split("\n")

    # Step 1: collect the anchors (headings + pages) in their order of appearance
    anchors = []  # (line_idx, level, title, page_at_that_point)
    current_page = None
    for i, line in enumerate(lines):
        page_match = PAGE_MARKER_PATTERN.search(line)
        if page_match:
            current_page = int(page_match.group(1))
            continue
        heading_match = HEADING_PATTERN.match(line.strip())
        if heading_match:
            level = len(heading_match.group(1))
            title = clean_title(heading_match.group(2).strip("* ").strip())
            if title:
                anchors.append((i, level, title, current_page))

    if not anchors:
        # No heading found -> return the whole file as 1 single section
        clean = PAGE_MARKER_PATTERN.sub("", md_text).strip()
        return [Section(level=1, title="(không có heading)",
                         section_type="content", page_start=None, text=clean)]

    # Step 2: cut the content between 2 consecutive headings
    sections = []
    for idx, (line_i, level, title, page) in enumerate(anchors):
        start_line = line_i + 1
        end_line = anchors[idx + 1][0] if idx + 1 < len(anchors) else len(lines)
        body = "\n".join(lines[start_line:end_line]).strip()
        clean_body = PAGE_MARKER_PATTERN.sub("", body).strip()
        sections.append(Section(
            level=level,
            title=title,
            section_type=classify_title(title),
            page_start=page,
            text=clean_body,
        ))

    # Step 3 -- IMPORTANT: forces every section BEFORE the first Chapter to be
    # "boilerplate" (cover page, student name, supervisor...), whatever its title.
    # This fixes exactly the "cover page mistaken for content" bug, since
    # university/student names can't all be listed in BOILERPLATE_TITLES.
    first_chapter_idx = next(
        (i for i, s in enumerate(sections) if CHAPTER_PATTERN.match(s.title.strip("* "))),
        None,
    )
    if first_chapter_idx is not None:
        for s in sections[:first_chapter_idx]:
            if s.section_type not in ("abstract", "references"):
                s.section_type = "boilerplate"

    # Step 4 -- FIX (14th feedback round, Task 4): CHILD sections of "references"
    # (e.g. "##### English" / "##### Vietnamese" -- regulation section 2.6.2 requires
    # splitting the references by language) used to be classified "content" because
    # classify_title() only looked at the title itself -- entries in the reference
    # list were counted as body content (seen on baocao2 and bai_B;
    # making citation_presence_check miscount 2 "citations" on bai_B).
    # Every section with a level GREATER THAN the "references" section right before it, until
    # a section with level <= references is met, is also "references".
    ref_level = None
    for s in sections:
        if ref_level is not None and s.level <= ref_level:
            ref_level = None
        if ref_level is not None:
            s.section_type = "references"
        elif s.section_type == "references":
            ref_level = s.level

    return sections


def parse_file(md_path: str) -> list[Section]:
    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    return parse_sections(md_text)


def sections_to_json(sections: list[Section]) -> str:
    return json.dumps([asdict(s) for s in sections], ensure_ascii=False, indent=2)


def get_full_text(sections: list[Section], index: int) -> str:
    """
    Returns the WHOLE text of the section at `index`, including the content of every
    child section nested inside it (a greater level), until the next section
    with level <= the current level is met (i.e. the end of its scope).

    Use this function to get a whole Chapter/Section's content to feed into the Grading
    module or the Reference Verification module -- instead of the raw
    `.text` field (which only holds the text NOT belonging to any child section).
    """
    current = sections[index]
    parts = [current.text] if current.text else []

    for s in sections[index + 1:]:
        if s.level <= current.level:
            break  # left the parent section's scope
        if s.text:
            parts.append(s.text)

    return "\n\n".join(parts).strip()


def attach_full_text(sections: list[Section]) -> None:
    """Attaches a full_text field to each section, editing the list in place."""
    for i, s in enumerate(sections):
        s.full_text = get_full_text(sections, i)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python parse_sections.py path_to_file.md")
        sys.exit(1)

    sections = parse_file(sys.argv[1])
    attach_full_text(sections)

    print(f"Split into {len(sections)} sections:\n")
    for s in sections:
        preview = s.text[:50].replace("\n", " ")
        print(f"[{s.section_type:11s}] H{s.level} p.{s.page_start} | {s.title!r} -> {preview!r}")

    # Writes a JSON file next to the input file, for the following modules (grading,
    # hallucination detection, logic checker) to read directly
    out_path = sys.argv[1].rsplit(".", 1)[0] + "_sections.json"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(sections_to_json(sections))
    print(f"\nSaved: {out_path}")