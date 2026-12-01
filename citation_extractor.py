# -*- coding: utf-8 -*-
"""
citation_extractor.py
----------------------
"Neuro-Symbolic Logic Checker" module - the Symbolic (rule-based) part.
Responsible for:
  1. Finding the "References" / "Tài liệu tham khảo" section in the essay text.
  2. Extracting each individual citation with an advanced set of regex rules
     (supporting the 2 common styles: APA and IEEE).
  3. Returning the list of structured citations: {raw, authors, year, title, doi, url}

CHANGELOG (fixes applied; see the detailed explanation in the chat):
  - Bug fix: returned empty early when there was a fake IEEE marker ([1] inside a sentence)
    but no real IEEE reference list -- now falls back correctly to APA/heuristic.
  - Bug fix: REFERENCES_HEADER_PATTERN didn't match a header with markdown
    artifacts ("### **REFERENCES**") -- now cleans it before matching.
  - Bug fix: titles containing a period (Node.js, React.js, TensorFlow 2.0...)
    were truncated at the first period -- now uses a different heuristic, not a
    plain split on ".".
  - Bug fix: AUTHOR_START_PATTERN (heuristic parser) missed citations whose
    author is a single name with no initial (e.g. "Farenas, "Building a RAG Pipeline,"
    Medium, 2024.") -- that line matched no branch, so it was wrongly appended
    to the PREVIOUS citation instead of starting a new one. Now adds a
    "Surname, "..."" branch (a comma followed immediately by the quote that opens the title).
  - Bug fix E: the "Surname, "..."" branch above didn't match an author that is a
    DOMAIN NAME (e.g. "THCS.TOANMATH.com,") because "." wasn't in the character
    class -- the character class now also allows digits and periods.
  - Bug fix F: 2 citations glued together on EXACTLY 1 PHYSICAL LINE (with neither
    a line break nor a blank line between them -- seen in practice with a domain-name
    author right after the previous citation) were merged into 1 by BOTH fallback
    strategies (_parse_by_paragraph and parse_unknown), since neither had a step that
    splits IN THE MIDDLE of a line/paragraph. Added AUTHOR_START_INLINE_PATTERN +
    _split_glued_citations() to split them. IMPORTANT: this pattern ONLY uses the
    "Surname, "..."" branch (not the 4 initial+surname branches) because the
    academic-style branches wrongly match the NEXT co-author in a list
    (e.g. "Chang, K." in "..., M.-W. Chang, K. Lee, ..."); and even the
    "Surname, "..."" branch needs 1 exclusion (not right after an initial like
    "X.") because the LAST author in a multi-author list looks exactly like a
    "single-name author" (e.g. "...and K. Toutanova, "BERT...").
"""

import contextlib
import contextvars
import functools
import json
import logging
import re
import sys
import unicodedata

logger = logging.getLogger(__name__)

# FIX bug H (a regression from fixes F/G): the character class "[A-ZÀ-Ỹ]" used
# throughout this file (meant as "1 UPPERCASE letter, including Vietnamese/
# European accented ones") does NOT actually restrict to uppercase -- the Unicode range "À-Ỹ"
# (U+00C0 -> U+1EF9) mixes in BOTH lowercase letters (e.g. "ø", "å", "đ") AND many
# unrelated scripts (Cyrillic, Greek, Armenian, Georgian, Cherokee --
# within that codepoint range but never intended). The real-world
# consequence: "Sjøberg" in a real IEEE citation (1706.00933v7.md) had its
# lowercase "ø" mistaken for the start of a NEW author name, wrongly truncating
# the citation in _parse_ieee()'s swallow-detection (added in fix G).
#
# _UPPER_EXT below lists ONLY REAL uppercase letters (filtered with Python's own
# str.isupper() rather than typed by hand -- so nothing is missed or extra), limited
# to the 3 Unicode blocks actually relevant to academic author names (Vietnamese +
# Western/Northern/Central European): Latin-1 Supplement, Latin Extended-A, Latin Extended
# Additional (the block holding Vietnamese tone marks) -- NO LONGER the whole original
# U+00C0->U+1EF9 range (too wide, dragging in unrelated scripts).
_UPPER_EXT = "".join(
    chr(c)
    for lo, hi in ((0xC0, 0xDE), (0x100, 0x17F), (0x1E00, 0x1EFF))
    for c in range(lo, hi + 1)
    if chr(c).isupper()
)
# The "[1 uppercase ASCII or accented letter]" class string, ready to use -- substituted
# directly for the old "[A-ZÀ-Ỹ]" (only where a REAL uppercase letter is REQUIRED, not in
# the character class for the REST of a name -- e.g. "[A-Za-zÀ-Ỹ...]" -- since allowing
# both cases there is intended, not a bug).
_UP = "[A-Z" + _UPPER_EXT + "]"

# ------------------------------------------------------------------
# 1. Regex recognizing the reference-section heading
# ------------------------------------------------------------------

# FIX Bug B: allows leftover markdown/HTML decoration characters around the
# keyword (**, _, #, <mark>...) between/before/after it, instead of requiring
# "references" to sit right at the end of the line.
# 3A-7 (v2) fix 3: more heading forms. Vietnamese: «Danh mục / Danh sách (các) tài liệu tham khảo», «Nguồn tham khảo», also
# when the PDF's text layer stores the accents DECOMPOSED (NFD — the text is normalized to NFC in _clean_markdown_noise) and
# when the heading is numbered («6. Tài liệu tham khảo», «VI. References», «Chương 6. Tài liệu tham khảo»). Common French /
# German / Spanish / Portuguese headings («Références (bibliographiques)», «Bibliographie», «Literatur(verzeichnis)»,
# «Quellenverzeichnis», «Referencias (bibliográficas)», «Bibliografía», «Referências»). Still a WHOLE-LINE match only.
# 3A-7 (v2) fix 3b (performance): the 1.1 pattern above first used \s* (which also matches line breaks) in several ADJACENT
# places; on a text with long whitespace runs the search backtracked for tens of seconds (43 s instead of 0.3 s on a dev2
# paper with a 231-character run), once per entry via find_context_sentence. Now only HORIZONTAL whitespace ([ \t]) is
# allowed around and inside the heading words, the optional pieces never sit next to another free whitespace run, and the
# line may end in \r. Still a WHOLE-LINE match.
REFERENCE_HEADING_WORDS = (
    r"references|reference[ \t]+list|bibliography|works[ \t]+cited"
    r"|(?:(?:danh[ \t]*mục|danh[ \t]*sách)[ \t]*)?(?:các[ \t]*)?tài[ \t]*liệu[ \t]*tham[ \t]*khảo|nguồn[ \t]*tham[ \t]*khảo"
    r"|références(?:[ \t]+bibliographiques)?|bibliographie|literatur(?:verzeichnis)?|quellenverzeichnis"
    r"|referencias(?:[ \t]+bibliográficas)?|bibliografía|referências(?:[ \t]+bibliográficas)?"
)
_HEADING_NUMBER = (r"(?:(?:chương|chapter|kapitel|chapitre|capítulo)[ \t]+\d+[ \t]*[.:\-–]?[ \t]*"
                   r"|(?:\d{1,2}|[ivxlc]{1,6})[ \t]*[.:)][ \t]*)?")
REFERENCES_HEADER_PATTERN = re.compile(
    r"^[# \t]*(?:[\*_<>/mark]+[ \t]*)?" + _HEADING_NUMBER + r"(?:[\*_]+[ \t]*)?"
    r"(" + REFERENCE_HEADING_WORDS + r")"
    r"[ \t\*_<>/mark:\-]*\r?$",
    re.IGNORECASE | re.MULTILINE,
)


@functools.lru_cache(maxsize=8)
def _reference_heading(full_text: str):
    """3A-7 fix 3b: (cleaned text, the first heading match or None), computed ONCE per text — find_context_sentence runs
    for every entry of the same essay; it used to clean the text and search the heading again each time."""
    cleaned = _clean_markdown_noise(full_text)
    return cleaned, REFERENCES_HEADER_PATTERN.search(cleaned)


# FIX bug I: find_reference_section() used to determine ONLY the START of the
# section (the header above) but not its END -- cutting from the header to the
# END OF THE WHOLE TEXT. For papers with an Appendix AFTER the References
# (very common in arXiv papers), all of that was swallowed into the section,
# making the LAST citation "eat" unrelated content. Real
# evidence: 2609.12190v1.md, citation [22] (with no [23] after it) swallowed all of
# Appendix A/B/C, and its title was wrongly parsed as "run_complete" (the name of a
# JSON field in a prompt example in Appendix A, dozens of paragraphs after References).
#
# A SURVEY OF THE REAL DATA (output/*.md) BEFORE FIXING found an important
# TRAP: many theses have sub-headings NESTED INSIDE the References section
# itself (e.g. "##### English" / "##### Vietnamese" -- splitting English/
# Vietnamese citations within the SAME list, see parse_references_from_
# sections()). Such headings DO have real markdown # (usually DEEPER than References,
# e.g. References is "###" and "English" is "#####"), but they are NOT the end
# of the section -- simply "cutting at the first heading found" would LOSE
# every Vietnamese citation after it (a regression worse than the bug
# being fixed). So: NOT the first heading, but a LEVEL COMPARISON --
# it only counts as the end when the NEW heading's level is SHALLOWER THAN OR EQUAL
# to References' own (a smaller or equal level = fewer or equal # marks), NOT
# a child/deeper heading (a larger level = more # marks).
#
# A 2-layer detection mechanism, taking the EARLIEST cut point:
#   1. (Main) A markdown heading (#, ##, ...) at the SAME or a HIGHER level than
#      References -- automatically covers EVERY real heading kind (Appendix,
#      Phụ lục, Acknowledgments, "A Evaluation Protocol"...) WITHOUT having to
#      list keywords, since it's a GENERAL mechanism based on the document's
#      actual markdown structure (see 2609.12190v1.md: "## **A
#      Evaluation Protocol**" at the same level as "## **References**").
#   2. (Fallback) A TEXT line matching a common closing keyword, APPLIED EVEN
#      WITHOUT a markdown "#" (in case pdf_to_md.py doesn't produce a
#      markdown heading for that part). ONLY lists UNAMBIGUOUS keywords
#      (Appendix/Phụ lục/Acknowledgments/Lời cảm ơn) -- does NOT use a lone
#      "1 letter + period" pattern (e.g. "A.", "I.") since it too easily
#      collides with ordinary sentences/item markers inside the reference list itself;
#      the forms "Appendix A"/"Phụ lục A" (with a Roman numeral/letter after the
#      keyword) are already covered by mechanism 1 (markdown heading) in the
#      real data at hand, so NO separate branch is needed for that case.
#
# If NO end point is found (by either mechanism) -> keeps the OLD
# behavior: cut to the end of the text -- guaranteeing the last citation is NOT
# truncated when References is the last part of the document (nothing after it).
_MD_HEADING_PATTERN = re.compile(r"^(#+)\s*.*$", re.MULTILINE)

_SECTION_END_KEYWORD_PATTERN = re.compile(
    r"^[#\s]*[\*_<>/mark]*\s*"
    r"(appendix(?:es)?|phụ\s*lục|acknowledge?ments?|lời\s*cảm\s*ơn)"
    r"[^\n]*$",
    re.IGNORECASE | re.MULTILINE,
)


def _heading_level(line: str) -> int:
    """Number of consecutive '#' at the start of the line (after stripping leading whitespace).
    0 if the line isn't a markdown heading (doesn't start with '#')."""
    stripped = line.lstrip()
    i = 0
    while i < len(stripped) and stripped[i] == "#":
        i += 1
    return i


# ------------------------------------------------------------------
# 2. Citation-extraction regexes
# ------------------------------------------------------------------

# IEEE style: [1] Author, "Title," Journal, year.
IEEE_ITEM_PATTERN = re.compile(
    r"\[(?P<num>\d+)\]\s*(?P<body>.+?)(?=(?:\[\d+\])|\Z)", re.DOTALL
)

# APA style: Author (Year). Title. Source.
#
# FIX bug J: the cut point/swallow-detection below (used as the CUT POINT in
# BOTH places -- _parse_apa()'s .split() AND _parse_ieee()'s swallow-detection,
# both use the SAME APA_ITEM_SPLIT_PATTERN object) used to mistake
# a surname with a LOWERCASE PREFIX in front (Dutch "van"/"von der"/"van
# den", German "von", French "de"/"der"/"du"/"la"/"le", Portuguese "da"/"dos"/
# "das", Arabic "bin"/"ibn"...) for the START of a new APA citation, because the
# first UPPERCASE letter of the surname ITSELF (e.g. "B" in "Buuren") exactly matches the
# shape "Surname, Initial. (Year)".
#
# Real evidence: 1706.00933v7.md, IEEE citation [10] "van Buuren, S.
# (2007). Multiple imputation..." -- the body of item [10] is "van Buuren, S.
# (2007)...", and APA_ITEM_SPLIT_PATTERN.search() matched at position 4 (right at
# "Buuren, S. (2007)", NOT position 0) because the preceding "van " was skipped
# entirely -- swallow-detection in _parse_ieee() mistook it for
# 1 APA citation "swallowed" into the IEEE body, cutting item [10]'s body down to just
# "van", then splitting the remaining "Buuren, S. (2007)..." into 1 separate FAKE
# citation (#P1) -- id/year/title wrong for BOTH broken pieces.
#
# FIX: adds AUXILIARY lookbehinds before the cut point, refusing if right before the
# first UPPERCASE letter there is 1 STANDALONE WORD (with \b before it, telling "Ivan" apart
# from "van") that is LOWERCASE (telling the prefix "van Buuren" apart from "Van Rossum,
# G.", a CAPITALIZED main surname -- Dutch capitalize "Van" at the start of a sentence/
# citation, and some surnames don't really use a prefix, so this case must NOT be
# skipped). The list is NOT EXHAUSTIVE (noted explicitly) -- it only lists the prefixes
# MOST COMMON in academic literature (Dutch/German/French/Portuguese/Arabic);
# split into 2 groups by character LENGTH since a lookbehind needs a FIXED
# width (like the existing (?<!&\s)(?<!and\s) below).
_SURNAME_PREFIX_LOOKBEHIND = (
    r"(?<!\b(?:de|du|la|le|di|al|da|af)\s)"  # 2-character group
    r"(?<!\b(?:van|von|der|den|bin|ibn|dos|das)\s)"  # 3-character group
)

# Negative lookbehind (?<!&\s)(?<!and\s): does NOT split if the match start
# comes right after "& " or "and " -> avoids mistaking a co-author for a new citation
# (e.g. "Tran, V., & Le, H. (2022)" must be 1 citation, not 2)
APA_ITEM_SPLIT_PATTERN = re.compile(
    r"(?<!&\s)(?<!and\s)" + _SURNAME_PREFIX_LOOKBEHIND +
    r"(?=" + _UP + r"[\wÀ-Ỹ'\.\-]+,\s*" + _UP + r"\.\s*(?:" + _UP + r"\.\s*)?\(\d{4}[a-z]?\))"
)

YEAR_PATTERN = re.compile(r"\((\d{4})[a-z]?\)")
YEAR_LOOSE_PATTERN = re.compile(r"\b(19|20)\d{2}\b")
DOI_PATTERN = re.compile(r"\b10\.\d{4,9}/[^\s,;\)\]]+", re.IGNORECASE)
URL_PATTERN = re.compile(r"https?://[^\s,;\)\]]+", re.IGNORECASE)

# FIX Bug C: NO LONGER uses "." as the title cut boundary (it broke Node.js,
# React.js, "et al.", "U.S.", decimal numbers...). Instead: the title ends
# at a period followed by whitespace + an UPPERCASE letter (the start of a new
# sentence/clause, like a journal/publisher name) -- a much better heuristic than
# a plain "." split, though still not 100% perfect in every case.
#
# FIX Bug D: `\(\d{4}[a-z]?\)` required the year parentheses to contain NOTHING but
# 4 digits -- a citation like "(2012, September)." (with a month) didn't match,
# making the function drop straight to the "longest sentence" fallback, which often
# WRONGLY picks the journal/conference name (usually longer) instead of the real title (usually
# shorter). Now an optional ", Month" is allowed inside the year parentheses.
TITLE_AFTER_YEAR_PATTERN = re.compile(
    r"\(\d{4}[a-z]?(?:,\s*[A-Za-zÀ-Ỹ]+)?\)\.\s*(?P<title>.+?)\.(?=\s+" + _UP + r"|\s*$)", re.DOTALL
)
# � (the Unicode "replacement character") is included as a quote mark
# because some PDF fonts encode curly/smart quotes with glyphs that don't
# decode cleanly -- pymupdf4llm then emits literal "�" in their place, which
# still reliably brackets the title even though it isn't a real quote char.
TITLE_QUOTED_PATTERN = re.compile(r'["“�](?P<title>[^"”�]+)["”�]')

# FIX bug O: a citation with NO title in quotes (not matching
# TITLE_QUOTED_PATTERN) AND NO parenthesized "(Year)." (not matching
# TITLE_AFTER_YEAR_PATTERN) -- common in modern IEEE-style citations
# of books/software tools using italic "_Title_" instead of quotes,
# with a bare year ", 2025." instead of "(2025).". Both main patterns
# fail, falling to the "longest sentence between periods" fallback -- which
# easily picks the URL/"Accessed: date" WRONGLY instead of the real title (see
# _FALLBACK_JUNK_PATTERN and the filter branch in _extract_common_fields()).
#
# Real evidence: 2609.12012v1.md citation [5] "K. Beck, _Test Driven
# Development: By Example_ . Addison-Wesley Professional, 2003. [Online].
# Available: https://..." -- the title was parsed as the URL fragment "com/store/test-
# driven-development-by-example-9780321146533" (COMPLETELY wrong).
#
# A WIDE SURVEY (output/*.md, not just 1 case): found that "_Text_" (markdown
# italics) is VERY COMMON (256/288 citations falling into the
# fallback have at least 1 italic span) BUT most are JOURNAL/CONFERENCE
# NAMES (e.g. "A case study. _IEEE Transactions on Software Engineering_"),
# NOT titles -- simply "preferring the first italic span as the
# title" would BREAK many citations currently parsed correctly (by
# luck) via the current fallback. The 2 forms must be told apart:
#   (a) "Author, _Title_. Publisher, Year." -- the italics ARE the real title
#       (a book/tool, with no separate journal) -- right AFTER the COMMA
#       of the author list, near the START of the citation.
#   (b) "Author. Real title text. _Journal Name_ , vol, pages." -- the
#       italics ARE THE JOURNAL NAME, the real title is the PLAIN SENTENCE right BEFORE
#       it (usually ending with a PERIOD, not a comma).
#
# They are told apart SAFELY by the punctuation RIGHT BEFORE the opening "_": form (a) always has
# a COMMA (still inside the author list), form (b) always has a PERIOD
# (ending a separate title sentence). Verified directly on ALL of
# output/*.md: scanning for "comma + italics within the first 60 characters of a citation"
# matched EXACTLY 1 citation in all the real data at hand (the Beck case)
# -- 0 confusion with the remaining 256 citations. The mandatory title length limit
# (the first 60 characters for the author part) avoids wrong matches in the middle/end of long
# citations.
TITLE_ITALIC_AFTER_AUTHOR_PATTERN = re.compile(
    r"^.{0,60}?,\s*_(?P<title>[^_]{4,200}?)_", re.DOTALL
)

# The "single-name/domain-name author + quotes" branch -- kept SEPARATE from the 4
# academic-style (initial+surname) branches below, because it's the ONLY branch that is
# safe to reuse for finding a citation start IN THE MIDDLE of a long string
# (AUTHOR_START_INLINE_PATTERN) -- see the explanation there.
_AUTHOR_START_BARE_NAME_BODY = r"""
    # Farenas, "Building a RAG Pipeline," -- a single-name author, with NO middle
    # name/initial (common for blog/Medium/organization authors). Only matches
    # when the comma is immediately followed by the quote that opens the title, to avoid
    # mistaking an ordinary sentence starting with a capitalized word + comma
    # (e.g. "Also, this study shows...").
    #
    # FIX bug E: the character class now ALSO ALLOWS digits and periods --
    # an organization/website "author" is often a DOMAIN NAME (e.g.
    # "THCS.TOANMATH.com,") rather than a single word. Previously the "." in a domain
    # name wasn't in the character class, so it did NOT match -- the line was
    # wrongly appended to the PREVIOUS citation (seen in practice: 2 citations
    # "Farenas, ..." and "THCS.TOANMATH.com, ..." merged into 1). Safe:
    # it still only matches with a comma + opening quote right after, so
    # ordinary sentences aren't caught.
""" + _UP + r"""[A-Za-zÀ-Ỹ0-9'`.-]+,\s*["“]
"""

# The 4 academic-style branches (initial+surname, used to recognize a new citation AT THE
# START OF A LINE) + the bare-name branch above, combined into AUTHOR_START_PATTERN.
AUTHOR_START_PATTERN = re.compile(
    r"""
    ^
    (?:
        # P. Lewis
    """ + _UP + r"""\.\s+""" + _UP + r"""[A-Za-zÀ-Ỹ'`-]+

        |

        # Lewis, P.
    """ + _UP + r"""[A-Za-zÀ-Ỹ'`-]+,\s*""" + _UP + r"""\.

        |

        # Lewis, P. A.
    """ + _UP + r"""[A-Za-zÀ-Ỹ'`-]+,\s*""" + _UP + r"""\.\s*""" + _UP + r"""?\.

        |

        # Nguyễn, T. T.
    """ + _UP + r"""[A-Za-zÀ-Ỹ'`-]+,\s*""" + _UP + r"""(?:\.\s*""" + _UP + r"""\.)+

        |
    """ + _AUTHOR_START_BARE_NAME_BODY + r"""
    )
    """,
    re.VERBOSE,
)

# FIX bug F: 2 citations can sit ON THE SAME PHYSICAL LINE in the source
# file (with neither a line break NOR a blank line between them) -- seen in practice:
# "Farenas, "..." [Online]. THCS.TOANMATH.com, "..." [Accessed: ...]." glued
# together on exactly 1 line of the .md file. AUTHOR_START_PATTERN (anchored at "^") only
# recognizes a start point when it's AT THE START OF A LINE -- useless for this case.
# The pattern below does a lookahead split (the same technique as
# APA_ITEM_SPLIT_PATTERN) to find a new citation start AT ANY POSITION
# in a long string (1 line or 1 merged "paragraph") -- see
# _split_glued_citations(), which uses it in _parse_by_paragraph() and
# parse_unknown().
#
# IMPORTANT: ONLY uses the _AUTHOR_START_BARE_NAME_BODY branch, NOT the 4
# academic-style (initial+surname) branches of AUTHOR_START_PATTERN. Tried
# all 5 branches and found a real bug: 1 valid co-author list
# ("J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, "BERT: ...") was wrongly split
# RIGHT IN THE MIDDLE of the author list, because "Chang, K." / "Lee, and K." match
# the "Lewis, P." / "P. Lewis" branches exactly -- the academic-style branches CANNOT
# tell "the start of a new citation" from "the next co-author
# in a list", so they're not safe for searching IN THE MIDDLE of a string (only safe
# when hard-anchored at the START OF A LINE, where a co-author list never
# starts).
#
# BUT EVEN the bare-name branch is NOT perfectly safe: the LAST author
# in a multi-author list, right before the cited title, looks
# EXACTLY like a "single-name author" -- in "...and K. Toutanova, "BERT: ..."",
# "Toutanova, "BERT" matches just like "Farenas, "Building..."". This real
# bug was found AFTER the bare-name branch was thought safe -- fixed by
# adding 1 exclusion: NOT treated as a new start if right before the separating
# whitespace there is "1 UPPERCASE LETTER + period" (an initial like "K.") -- that's
# a clear sign of being IN THE MIDDLE of an author list, not a boundary between 2
# citations (a real boundary always ends with 1 longer WORD/phrase + a period,
# e.g. "[Online]." or "2024.", not a single letter).
#
# The REQUIRED boundary BEFORE the cut point: the start of the string, OR right after a period
# (ending 1 sentence/citation) that is NOT an initial like "X." + whitespace.
AUTHOR_START_INLINE_PATTERN = re.compile(
    r"(?:\A|(?<=\.)(?<!" + _UP + r"\.)\s+)(?=" + _AUTHOR_START_BARE_NAME_BODY + ")",
    re.VERBOSE,
)

SKIP_LINES = {
    "",
    "references",
    "reference",
    "bibliography",
    "english",
    "vietnamese",
    "tiếng anh",
    "tiếng việt",
    # sub-headings per regulation 2.6 (15th feedback round): must not be glued to the end of the previous entry
    "tiếng nước ngoài",
    "văn bản quy phạm pháp luật",
    "tài liệu tham khảo",
}

# MOVED FROM verifier.py (bug M) TO HERE (bug P): this function originally served
# 1 single purpose (adding the author name to the CrossRef query in
# verifier.py), but fix P (context_sentence) needs to REUSE this very logic
# to recognize author+year in the ESSAY BODY for APA-style citations (a marker
# in the body may be written more briefly than in References, so it must match by AUTHOR,
# not by comparing the raw string). Moved here (content identical, no change to
# logic/comments) so BOTH citation_extractor.py (find_context_sentence()) AND
# verifier.py (the CrossRef query) use the SAME 1 source, with no duplicated code.
# verifier.py now imports this function back from here.
#
# 3 branches recognizing the FIRST author's surname, tried in order, stopping at
# the FIRST branch that matches (later branches aren't tried once an earlier one matches):
#   1. "Lewis, P." / "Gelman, A., Carlin, ..." -- APA style "Surname, Initial."
#   2. "P. Lewis" / "M. Salazar, P. Elbert, ..." -- IEEE style "Initial. Surname"
#      (allowing at most 2 consecutive initials before the surname, e.g. "P. A. Lewis")
#   3. "Farenas, "Building..."" -- a 1-word surname with NO initial, right before the
#      quote that opens the title (like the bare-name branch above)
# If NO branch matches (e.g. the author is an ORGANIZATION like "OpenAI." -- with no
# clear initial+surname form, or the citation starts with a lowercase surname
# prefix like "van Buuren, S." -- see bug J) -> returns None, NO wild guessing.
_FIRST_AUTHOR_PATTERNS = [
    re.compile(r"^(" + _UP + r"[\wÀ-Ỹ'’\-]+),\s*" + _UP + r"\."),
    re.compile(r"^" + _UP + r"\.\s*(?:" + _UP + r"\.\s*)?(" + _UP + r"[\wÀ-Ỹ'’\-]+)"),
    re.compile(r"^(" + _UP + r"[A-Za-zÀ-Ỹ0-9'`.\-]+),\s*[\"“]"),
]


def _extract_first_author_surname(raw: str):
    """Returns the surname of the FIRST author taken from 1 citation's raw text,
    or None if it can't be recognized with confidence."""
    stripped = raw.strip()
    for pattern in _FIRST_AUTHOR_PATTERNS:
        m = pattern.match(stripped)
        if m:
            return m.group(1)
    return None


_ENTRY_LEAD_MARKER = re.compile(r"^\s*(?:[-*•–]\s+|\[\d{1,4}\]\s*|\d{1,4}\.\s+)")


def first_author_surname(raw: str):
    """3A-2: the first author's surname, to COMPARE with the lookup record. Strips the item marker ("- ", "[3] ", "3. ")
    then ONLY accepts 2 forms of a person author with initials: "Surname, X." (APA) and "X. Surname" (IEEE). An
    organization author ("American Psychological Association.", "Crossref.", "IEEE DataPort.") or a non-abbreviated name
    -> None (not compared). Does NOT use _extract_first_author_surname's "bare name + quotes" branch because that branch
    also accepts organization names ("OpenAI, "...")."""
    s = _ENTRY_LEAD_MARKER.sub("", raw or "", count=1).lstrip("*_ ")
    m = _FIRST_AUTHOR_PATTERNS[0].match(s)
    if m:
        return m.group(1)
    # 3B-8 batch 1 (c): «X. Surname» / «X. Middle-name Surname,» (IEEE, "H. Carter Edwards, …") -> surname = the LAST WORD
    # before the comma / "and" / "&" / period; previously it took the FIRST capitalized word after the initial ("Carter").
    m = _FIRST_AUTHOR_IEEE_FULL.match(s)
    if m:
        return m.group(1).split()[-1]
    return None


_FIRST_AUTHOR_IEEE_FULL = re.compile(
    r"^" + _UP + r"\.\s*(?:" + _UP + r"\.\s*)?((?:" + _UP + r"[\wÀ-Ỹ'’\-]+\s+){0,2}" + _UP + r"[\wÀ-Ỹ'’\-]+)"
    r"(?=\s*(?:,|\band\b|&|\.|$))"
)


# 3A-2 task 3: arXiv id — "arxiv.org/abs/2402.03216" / "arxiv.org/pdf/…", "arXiv:2402.03216v2", and the bare form
# "2402.03216(v2)" ONLY when the entry mentions "arXiv" (the bare form easily collides with other number strings).
_ARXIV_URL_ID = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})(v\d+)?", re.IGNORECASE)
_ARXIV_PREFIX_ID = re.compile(r"\barxiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.IGNORECASE)
_ARXIV_BARE_ID = re.compile(r"(?<![\d./])(\d{4}\.\d{4,5})(v\d+)?(?![\d])")


def extract_arxiv_id(raw: str):
    """3A-2 task 3: a new-style arXiv id (YYMM.NNNNN, optionally with vN) in the entry, or None."""
    raw = raw or ""
    for pat in (_ARXIV_URL_ID, _ARXIV_PREFIX_ID):
        m = pat.search(raw)
        if m:
            return m.group(1) + (m.group(2) or "")
    if re.search(r"arxiv", raw, re.IGNORECASE):
        m = _ARXIV_BARE_ID.search(raw)
        if m:
            return m.group(1) + (m.group(2) or "")
    return None


def _clean_markdown_noise(text: str) -> str:
    """FIX Bug B (helper): removes common markdown/HTML decoration characters
    from the WHOLE TEXT before searching for the header -- safer than just
    loosening the regex, since it applies consistently to the whole search pipeline."""
    text = unicodedata.normalize("NFC", text)   # 3A-7 fix 3: decomposed accents (NFD) -> composed, so headings match
    text = re.sub(r"<mark>|</mark>", "", text)
    text = re.sub(r"<!--.*?-->", "", text)  # also removes the page marker <!-- Trang N -->
    return text


def _split_glued_citations(text: str) -> list[str]:
    """FIX bug F (helper): 1 string (1 line, or 1 "paragraph" of merged lines)
    may contain MORE THAN 1 citation glued together, with no separating
    sign at all (no line break, no blank line) -- see
    AUTHOR_START_INLINE_PATTERN. Splits by inserting a (zero-width) cut point
    right BEFORE every position in the text (AFTER position 0) that looks like the start of
    1 new citation, then returns each stripped piece. Position 0 doesn't count as a
    cut point (otherwise it would always create 1 empty leading piece)."""
    parts = AUTHOR_START_INLINE_PATTERN.split(text)
    # AUTHOR_START_INLINE_PATTERN has 1 capturing group -- .split() interleaves
    # the text-between-2-matches / the matched-group content in its result when splitting
    # on a lookahead with a group inside; but since the group sits INSIDE the lookahead (?=...),
    # the matched content is NOT split out separately -- .split() here only cuts at the
    # lookahead positions, and "parts" are the CONTIGUOUS text pieces between cut points.
    return [p.strip() for p in parts if p and p.strip()]


def find_reference_section(full_text: str) -> str:
    """Cuts the text from the 'References' heading line to the END POINT of
    that section -- see FIX bug I. The end point is a markdown heading at the same
    or a higher level than References, or a line matching a common closing keyword
    (Appendix/Phụ lục/Acknowledgments), whichever comes EARLIER. If
    no end point is found (References is the last part of the document),
    cuts to the end of the text as before -- NEVER truncating the last citation."""
    cleaned, match = _reference_heading(full_text)
    if not match:
        return ""

    ref_level = _heading_level(match.group(0))
    rest = cleaned[match.end():]
    end_pos = len(rest)

    if ref_level > 0:
        for hm in _MD_HEADING_PATTERN.finditer(rest):
            if _heading_level(hm.group(0)) <= ref_level:
                end_pos = min(end_pos, hm.start())
                break

    km = _SECTION_END_KEYWORD_PATTERN.search(rest)
    if km:
        end_pos = min(end_pos, km.start())

    return rest[:end_pos]


# FIX bug O (part 2): used in _extract_common_fields()'s "longest sentence"
# fallback -- directly drops pieces that are CLEARLY not a
# title: a full URL (http/https), a URL CUT by a period in the domain
# name (leaving the form "com/...", "org/...") when raw.split(".") wrongly splits
# in the middle of the domain, and the technical phrases "Accessed:"/"[Online]"/
# "Available:" (markers of an access date/link, not a title).
_FALLBACK_JUNK_PATTERN = re.compile(
    r"https?://|^www\.|^(?:com|org|net|edu|gov|io|vn)/|accessed\s*:|\[online\]|available\s*:",
    re.IGNORECASE,
)

# FIX bug R: the "longest sentence" fallback (below) used to WRONGLY pick the journal/
# conference/venue name instead of the real title, because the venue is USUALLY LONGER than the real title
# (real evidence across 4 files, ~63 citations -- e.g. [100] Yap & Sim: the correct title
# "Comparisons of various types of normality tests" (47 characters) was skipped,
# wrongly picking "_Journal of Statistical Computation and Simulation_ ,
# _81_ , 2141-2155" (70 characters, which IS the journal name+vol+pages)).
#
# A CAREFUL SURVEY (15+ cases spread across 4 files, NOT trusting just 1 case) before
# fixing found: the initial hypothesis "a wrong candidate always lies ENTIRELY
# within 1 pair of _..._" (starting AND ending with "_") does NOT HOLD for the
# real data -- a venue candidate USUALLY has a non-italic TAIL attached
# (e.g. " , _81_ , 2141-2155" after the journal name, or an "In " prefix before
# it), so it's never "entirely" inside 1 "_..._" pair in the sense of
# the string's start/end. The REALLY more reliable sign: the candidate STARTS
# (after skipping an "In "/"in " prefix if present) with "_" -- marking
# that the AUTHOR/SOURCE THEMSELVES put the venue name at the START of the piece, even when
# a non-italic tail follows.
#
# 3 separate groups, prioritized in order -- NOT forcing 1 single heuristic to handle
# every case (exactly as required):
#   1. "title_like": NOT venue_like, NOT author_list_like
#      -- PICKED FROM HERE first if any (this IS the real title in most of the
#      63 surveyed cases).
#   2. "venue_like": starts (after "In "/"in " if present) with "_" -- only
#      picked when NO title_like candidate REMAINS -- correctly handles the case of
#      citing a book/book chapter with NO separate title (e.g.
#      2407.04657v1.md #P14 "Steve Easterbrook... _Selecting Empirical
#      Methods for Software Engineering Research_ , pages 285-311" --
#      here the italic book name itself IS the most useful information, BETTER
#      than showing the author names -- blindly dropping every candidate starting with "_"
#      would LOSE this information).
#   3. "author_list_like": a very high ratio of CAPITALIZED words (>=85%, typical of a
#      list of consecutive proper names -- "Steve Easterbrook, Janice
#      Singer, Margaret-Anne Storey, and Daniela Damian") -- only picked
#      when both groups above are empty.
#
# KNOWN LIMITATIONS (not forced into this fix, stated plainly instead of pretending
# they're solved):
#   - Case "#P49" (2407.04657v1.md): the wrong candidate is "Sjøberg, editors,
#     _Guide to Advanced Empirical Software Engineering_ , pages 35-62"
#     -- it does NOT start with "_" (it starts with an author fragment left over from
#     the earlier sentence-split step "Dag I. K. Sjøberg, editors,"), a capitalization
#     ratio of ~67% (below the author_list_like threshold) -- it slips into the title_like group
#     WRONGLY and is still picked. NO safe way to tell it apart was found
#     with the data at hand, so it's left as is.
#   - Case "#P30"/"#P8" (2407.04657v1.md/2609.11303v1.md): the REAL title
#     and the venue name are MERGED INTO 1 single candidate because the title ends
#     with "?" (e.g. "How do software developers... workflows?") instead
#     of "." -- raw.split(".") can't split at that boundary, so the
#     2 always travel in 1 candidate (can't be separated at this classification step).
#     That's a DIFFERENT bug (the sentence-split boundary, not picking-wrong-among-
#     candidates) -- outside the scope of this fix.
_VENUE_LEADIN_PATTERN = re.compile(r"^(?:in\s+)?_", re.IGNORECASE)
# FIX (found while verifying): MUST start with 1 REAL LETTER --
# a plain "[A-Za-zÀ-Ỹ'\-]+" lets a LONE "-" (e.g. from
# "- **2** Author..." with a leftover markdown bullet) match as a separate "word",
# diluting the capitalization ratio (10/12=83% instead of 10/11=91%), making 1 REAL
# author list WRONGLY classified as title_like -- caught on a real
# case (2609.11303v1.md #P2) before the fix.
_WORD_PATTERN = re.compile(r"[A-Za-zÀ-Ỹ][A-Za-zÀ-Ỹ'\-]*")
_AUTHOR_LIST_CAP_RATIO_THRESHOLD = 0.85


def _is_venue_like_candidate(s: str) -> bool:
    return bool(_VENUE_LEADIN_PATTERN.match(s))


def _is_author_list_like_candidate(s: str) -> bool:
    words = _WORD_PATTERN.findall(s)
    if not words:
        return False
    capitalized = sum(1 for w in words if w[0].isupper())
    return (capitalized / len(words)) >= _AUTHOR_LIST_CAP_RATIO_THRESHOLD


def _pick_best_fallback_candidate(candidates: list) -> str:
    """Picks the BEST candidate by the 3 priority groups above, the LONGEST within
    each group (keeping the OLD "longest sentence" spirit but only applied
    WITHIN 1 group, no longer comparing lengths across groups)."""
    title_like, venue_like, author_like = [], [], []
    for s in candidates:
        if _is_venue_like_candidate(s):
            venue_like.append(s)
        elif _is_author_list_like_candidate(s):
            author_like.append(s)
        else:
            title_like.append(s)

    for pool in (title_like, venue_like, author_like):
        if pool:
            return max(pool, key=len).strip()
    return max(candidates, key=len).strip()  # never reached (the 3 groups cover every candidate), kept for safety


def _extract_common_fields(raw: str) -> dict:
    if _REPAIR.get():
        return _extract_common_fields_repair(raw)
    strict_year_m = YEAR_PATTERN.search(raw)
    year = strict_year_m.group(1) if strict_year_m else None
    if not year:
        # FIX bug K: an IEEE citation like "..., vol. X, no. Y, pp. A-B, YEAR."
        # has PAGE NUMBERS (e.g. "pp. 1921-1934") that ALSO fall in the 1900-2099 range --
        # taking the FIRST MATCH (as before) WRONGLY caught the page number as
        # the publication year. Real evidence: "...pp. 1921-1934, 2017." was parsed as
        # year="1921" (WRONG, that's a page number; the real year 2017 sits at the END).
        #
        # FIX: take the LAST match instead of the first -- the publication year in
        # an IEEE citation (with no "(Year)" form caught first by the strict YEAR_PATTERN
        # above) is almost always the LAST 4-digit number, right
        # before the period ending the citation, AFTER every page/volume/
        # issue number (these always come BEFORE the year by IEEE convention). A MINIMAL
        # change: only switches .search() (the first) to taking the LAST element of
        # finditer() -- not touching YEAR_PATTERN at all
        # (strict, tried first, used for APA "(Year)"), so it doesn't
        # affect how years are extracted for the APA style.
        #
        # AN EXCEPTION found while verifying on real data (2609.12190v1.
        # md): a citation like "OpenAI. Openai codex. `url` , 2025. Accessed:
        # 2026-07-09." has an ACCESS DATE ("Accessed: YYYY-MM-DD") AFTER the
        # real publication year -- simply "taking the last match" would WRONGLY catch
        # the access year (2026) instead of the real publication year (2025), CREATING
        # a new regression. So: scan BACKWARDS from the end, skipping any match
        # RIGHT AFTER the keyword "Accessed" (case-insensitive),
        # taking the valid match CLOSEST to the end; if every match is excluded
        # (rare), fall back to the last match as before.
        loose_year_matches = list(YEAR_LOOSE_PATTERN.finditer(raw))
        year = None
        for m in reversed(loose_year_matches):
            preceding = raw[max(0, m.start() - 20):m.start()]
            if re.search(r"accessed\s*:?\s*$", preceding, re.IGNORECASE):
                continue
            year = m.group(0)
            break
        if year is None and loose_year_matches:
            year = loose_year_matches[-1].group(0)
    doi_m = DOI_PATTERN.search(raw)
    url_m = URL_PATTERN.search(raw)

    # Priority: (t2) quoted > (t3, FIX bug O) italics right after the author >
    # (t1) the title after "(Year)." > the junk-filtered fallback.
    #
    # t2 before t1: quotes are a CLEAR boundary marked by the author
    # themselves, while t1 is only a punctuation-based guess -- when a citation
    # has both signs, t1 easily "succeeds" but WRONGLY (guessing too far, swallowing
    # the journal/conference name after it if it doesn't hit the right
    # ". " + uppercase boundary first), while t2 is almost always right when
    # found. t3 sits BETWEEN t2 and t1 since it's also a CLEAR sign (italics
    # set by the author/source themselves) when there are NO quotes --
    # see TITLE_ITALIC_AFTER_AUTHOR_PATTERN above for why it's SAFE
    # (it only matches the exact form "Author, _Title_", not confusing it with the journal name
    # form "Author. Real title. _Journal_", which is much more common in the real
    # data).
    title = None
    t1 = TITLE_AFTER_YEAR_PATTERN.search(raw)
    t2 = TITLE_QUOTED_PATTERN.search(raw)
    t3 = TITLE_ITALIC_AFTER_AUTHOR_PATTERN.match(raw)
    if t2:
        title = t2.group("title").strip()
    elif t3:
        title = t3.group("title").strip()
    elif t1:
        title = t1.group("title").strip()
    if title:
        title = title.strip(" ,.\"”“�")
    else:
        # fallback: take the longest sentence in the citation as a "suspected title"
        # (NOT perfect with titles containing periods, but this is already the last
        # fallback when every main pattern has failed -- lower accuracy is accepted
        # in this branch)
        #
        # FIX bug O (part 2): BEFORE picking the "longest sentence", EXCLUDE pieces that
        # are clearly NOT a title -- a bare URL/a URL cut by a period
        # in the domain name (e.g. "com/store/test-driven-..."), "[Online]",
        # "Available:", "Accessed: date" -- without filtering, these pieces are
        # USUALLY LONGER than the real title (long URLs, dates with "-")
        # so a plain "longest sentence" would WRONGLY pick them. Real evidence:
        # the Anthropic "Claude code" citation was parsed with title = "Accessed:
        # 202607-09" or a URL fragment, instead of "Claude code".
        candidates_15 = [s.strip() for s in raw.split(".") if len(s.strip()) > 15 and not _FALLBACK_JUNK_PATTERN.search(s)]
        if candidates_15:
            title = _pick_best_fallback_candidate(candidates_15)
        else:
            # FIX bug O (part 3): after filtering junk, there may be NO piece
            # left longer than 15 characters (e.g. a real title that's too SHORT -- "Claude
            # code" is only 11 characters -- since "Author." itself is short too, so
            # NO piece of the citation passes the 15 threshold after
            # dropping URL/Accessed). Retry with a LOWER threshold (>=4, still filtering
            # junk) ONLY when the branch above is empty -- avoiding lowering the threshold across
            # the board for EVERY citation (keeping the fallback's "strictness" for the
            # 288 other citations that work reliably with the 15 threshold).
            candidates_short = [s.strip() for s in raw.split(".") if len(s.strip()) >= 4 and not _FALLBACK_JUNK_PATTERN.search(s)]
            title = _pick_best_fallback_candidate(candidates_short) if candidates_short else raw.strip()[:120]

    return {
        "raw": raw.strip(),
        "year": year,
        "title": title,
        "doi": doi_m.group(0).rstrip(".") if doi_m else None,
        "url": url_m.group(0).rstrip(".") if url_m else None,
    }


# 3B-8 batch 1 (repair mode, NOT used for /compliance): cleans the entry before extracting fields.
#   h: pymupdf4llm's item markers «- », «• », «* » are removed from raw;
#   i: HTML tags (<sup>, <sub>, <u>, <i>, <b>…), code marks ` and bold ** are removed BEFORE extracting the title; italic marks
#      _…_ / *…* are KEPT while extracting the title (they're the title | journal-name boundary, see
#      TITLE_ITALIC_AFTER_AUTHOR_PATTERN) and only then removed from the title and the returned raw;
#   b: the «longest sentence» fallback branch doesn't cut a sentence at a person's initial («N.», «A. N.»);
#   g: URL / DOI don't contain ` (repair mode's own patterns; the shared URL_PATTERN / DOI_PATTERN are unchanged).
_REPAIR_BULLET = re.compile(r"^\s*[-•*]\s+")
_REPAIR_HTML_TAG = re.compile(r"</?(?:sup|sub|u|i|b|em|strong|span)\b[^>]*>", re.IGNORECASE)
_REPAIR_ITALIC = re.compile(r"(?<![\w*_])([_*])(?=\S)(.+?)(?<=\S)\1(?![\w*_])")
URL_PATTERN_REPAIR = re.compile(r"https?://[^\s,;\)\]`]+", re.IGNORECASE)
DOI_PATTERN_REPAIR = re.compile(r"\b10\.\d{4,9}/[^\s,;\)\]`]+", re.IGNORECASE)
_LINK_SPAN = re.compile(r"https?://\S+|\b10\.\d{4,9}/\S+|\bwww\.\S+", re.IGNORECASE)
# a title after "(Year)" with NO period (economics style "Surname I. (2000) Title, _Journal_ , 115, …")
_TITLE_AFTER_YEAR_NODOT = re.compile(
    r"\((?:19|20)\d{2}[a-z]?\)\s+(?P<title>[^_*()]{8,}?)(?=\s*,\s*[_*]|\.\s+(?:" + _UP + r"|[_*])|\.\s*$)"
)
# an ITALIC title right after "(Year)" or "(Year)." (books: "Newman M. (2010) _Networks: An Introduction_ , OUP.")
_TITLE_ITALIC_AFTER_YEAR = re.compile(r"\((?:19|20)\d{2}[a-z]?\)\.?\s*([_*])(?P<title>[^_*]{4,200}?)\1")
_TITLE_YEAR_PREFIX = re.compile(r"^\(\s*(?:(?:19|20)\d{2}[a-z]?|n\.\s?d\.)\s*\)\.?\s*", re.IGNORECASE)
_ITALIC_VENUE_START = re.compile(r"\s[_*](?=\S)")


def _outside_links(text: str, fn) -> str:
    """Applies fn to the text OUTSIDE URLs / DOIs (an _ in a URL isn't italics)."""
    out, last = [], 0
    for m in _LINK_SPAN.finditer(text):
        out.append(fn(text[last:m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(fn(text[last:]))
    return "".join(out)


def _strip_hard_markup(raw: str) -> str:
    """h + i (part 1): removes item markers, HTML tags, code marks `, bold **; collapses whitespace."""
    t = _REPAIR_BULLET.sub("", raw or "", count=1)
    t = _REPAIR_HTML_TAG.sub("", t).replace("`", "")
    t = _outside_links(t, lambda x: x.replace("**", ""))
    return re.sub(r"\s+", " ", t).strip()


def _strip_italic(text: str) -> str:
    """i (part 2): removes italic marks _…_ / *…* (outside URLs / DOIs), keeping the text inside; cleans up the resulting « ,» / « .»."""
    t = _outside_links(text or "", lambda x: _REPAIR_ITALIC.sub(r"\2", x))
    t = re.sub(r"\s+([,.;:])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def _split_keep_initials(text: str) -> list:
    """b: splits on «.» as before, BUT doesn't split after a person's initial («N.», «A. N.», «J.-P.») WHEN what follows
    continues the name: another initial, or 1–3 capitalized words then «,» / «and» / «&» / «.» / end of string
    («Aidan N. Gomez,»). After an initial followed by a new sentence («Cleland, T. A. A physicochemical model…») it still splits."""
    parts, last = [], 0
    for m in re.finditer(r"\.", text):
        before = re.search(r"(\S+)$", text[last:m.start()])
        tok = before.group(1) if before else ""
        if re.fullmatch(r"(?:[A-ZÀ-Ỹ]\.-?)*[A-ZÀ-Ỹ]", tok) and _NAME_CONTINUES.match(text[m.end():]):
            continue
        parts.append(text[last:m.start()])
        last = m.end()
    parts.append(text[last:])
    return parts


_NAME_CONTINUES = re.compile(
    r"\s*(?:[A-ZÀ-Ỹ]\.|[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+(?:\s+(?:[a-z]{1,3}\s+)?[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+){0,2}\s*(?:,|\band\b|&|\.|$))"
)
# IEEE «A. B, C. D and E. F, Title, _Journal_…»: the title follows the author list after a COMMA -> drop the author part
_AUTHOR_LIST_COMMA_PREFIX = re.compile(
    r"^.*?(?:\band\b|&)\s+(?:[A-ZÀ-Ỹ]\.\s*-?)+(?:[a-z]{1,3}\s+)?[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+(?:\s+[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+)?,\s+(?=\S)"
)


def _strip_author_list_prefix(cand: str) -> str:
    m = _AUTHOR_LIST_COMMA_PREFIX.match(cand)
    rest = cand[m.end():] if m else ""
    return rest if len(rest) >= 15 else cand


def _cut_italic_venue(cand: str) -> str:
    """A «Title? _arXiv_» / «Title _Journal_» piece: cuts before the italic span that comes AFTER the title's plain text."""
    m = _ITALIC_VENUE_START.search(cand)
    return cand[:m.start()] if m and m.start() >= 10 else cand


# 3A-7 (v2) fix 1: entries with NO title (physics / chemistry / astrophysics style: authors, then straight to journal, volume,
# page). In v1 the fallback branch took an author chunk or the journal name as the title, so the lookup searched for it and
# concluded «Không tìm thấy». Recognized only when the text before the journal is NOTHING BUT an author list written with
# initials («J. Doe», «Doe, J.»), so an entry with a title between the authors and the journal is never caught here.
# Forms («A. Doe, B. Roe, …» stands for the author list):
#   (a) «…, Phys. Rev. B 2017, 96 214418»   «…, J. Example Phys. 2017, 24, 1 354»   (journal year, volume[, issue] page)
#   (b) «…, Phys. Rev. Lett. 120, 123456 (2018)»                                        (journal volume, page (year))
#   (c) «…, Nucl. Phys. B 360 (1991) 145»                                               (journal volume (year) page)
#   (d) «Doe, J., Roe, K. 2004, A&A, 414, 545»                                          (year, journal, volume[, page])
#   (e) «…, In Example Encyclopedia of Things, 1–16. Publisher, 2014»                   (a book chapter with no chapter title)
_LETTERS = "A-Za-z" + "".join(chr(c) for lo, hi in ((0xC0, 0x24F), (0x1E00, 0x1EFF)) for c in range(lo, hi + 1)
                              if chr(c).isalpha())
# spacing accents pymupdf leaves next to the letter («Krempask´y», «Smejkal,ˇ»): removed before matching names
_SPACING_ACCENTS = re.compile("[´ˇ¨˚˝˘ˆ˜˙`̀-ͯ]")
_NAME_WORD = "[A-Z" + _UPPER_EXT + "][" + _LETTERS + "'’\\-�]+"         # �: a letter pymupdf could not decode
_INITIALS = "(?:" + _UP + "[a-z]?\\.(?:\\s*-?\\s*" + _UP + "[a-z]?\\.)*)"
_PARTICLE = "(?:(?:van|von|der|den|de|da|di|du|le|la|dal|del|dos|das|al|bin|ibn)\\s+)"
_NAME_INITIALS_FIRST = _INITIALS + "\\s*" + _PARTICLE + "*" + _NAME_WORD + "(?:\\s+" + _NAME_WORD + "){0,2}"
_NAME_SURNAME_FIRST = _PARTICLE + "?" + _NAME_WORD + "(?:\\s+" + _NAME_WORD + ")?,\\s*" + _INITIALS
_NAME = "(?:" + _NAME_SURNAME_FIRST + "|" + _NAME_INITIALS_FIRST + ")"
_NAME_SEP = "(?:\\s*,\\s*(?:\\.\\.\\.\\s*|…\\s*)?(?:and\\s+|&\\s*)?|\\s+and\\s+|\\s*&\\s*)"
_INITIALS_AUTHOR_LIST = re.compile("^(?:" + _NAME + ")(?:" + _NAME_SEP + _NAME + ")*(?:\\s*,?\\s*et\\s+al\\.?)?")
_JOURNAL = "(?P<journal>" + _UP + "[^\\d,;()\"“”_*]{1,80}?)"
_PAGE = "(?P<page>[A-Za-z]?\\d+[A-Za-z]?)(?:\\([A-Z]\\))?(?:\\s*[-–]\\s*[A-Za-z]?\\d+)?"
_YEAR4 = "(?P<year>(?:19|20)\\d{2})[a-z]?"
_NO_TITLE_TAILS = (
    re.compile("^" + _JOURNAL + "\\.?\\s*,?\\s+" + _YEAR4 + "\\s*,\\s*(?P<volume>\\d+)(?:\\s*,\\s*(?P<issue>\\d+))?"
               "(?:\\s*,\\s*|\\s+)" + _PAGE + "$"),
    re.compile("^" + _JOURNAL + "\\.?\\s+(?:Vol\\.\\s*)?(?P<volume>\\d+)\\s*,\\s*" + _PAGE + "\\s*\\(" + _YEAR4 + "\\)$"),
    re.compile("^" + _JOURNAL + "\\.?\\s+(?P<volume>\\d+)\\s*\\(" + _YEAR4 + "\\)\\s*,?\\s*" + _PAGE + "$"),
    re.compile("^" + _YEAR4 + "\\s*,\\s+" + _JOURNAL + "\\s*,\\s*(?:Vol\\.\\s*)?(?P<volume>[A-Z]?\\d+[A-Za-z]?)"
               "(?:\\s*,\\s*" + _PAGE + ")?$"),
)
_NO_TITLE_CHAPTER = re.compile(r"^In\s+(?:[^.]|(?<=\b[A-Z])\.){3,200}?,\s*(?:pp?\.\s*)?\d+\s*[-–]\s*\d+\b")
_TRAILING_LINKS = re.compile(r"(?:[,.;]?\s*(?:URL\s+|doi:\s*|https?://\S+|\b10\.\d{4,9}/\S+|arXiv:\s*\S+))+\s*[.,;]?\s*$",
                             re.IGNORECASE)


def _author_surnames(author_part: str) -> list:
    """The surnames of an author list matched by _INITIALS_AUTHOR_LIST, in order («Doe, J.» and «J. Doe» -> «Doe»)."""
    out = []
    for m in re.finditer(_NAME, author_part):
        name = m.group(0)
        if "," in name:
            out.append(re.sub(_PARTICLE, "", name.split(",")[0]).strip().split()[-1])
        else:
            out.append(re.sub("^" + _INITIALS + "\\s*", "", name).split()[-1])
    return out


_LOWER_WORD = re.compile(r"(?<![\w.])[a-z][a-z'’\-]{3,}\b(?!\.)")


def _journal_like(journal: str) -> bool:
    """A journal name, not «Title. Journal» (Nature style «Doe, J. Features of similarity. Psychol Rev 84, 327 (1977)»): every
    «. »-separated piece except the last is a short abbreviation (at most 2 words, no lowercase word of 4+ letters:
    «Proc. Natl. Acad. Sci.», «J. Synchrotron Rad.»). A Title Case title («The Consolidation of Memory. Neuron») is rejected
    by the word count; the cost is a few real journals («… of London. Series A») staying on the ordinary path, as in v1."""
    pieces = re.split(r"\.\s+", journal.strip())
    return not any(_LOWER_WORD.search(p) or len(p.split()) > 2 for p in pieces[:-1])


def no_title_fields(raw: str):
    """3A-7 fix 1: an entry with NO title -> {authors, first_author, journal, volume, issue, first_page, year, kind}; any
    other entry -> None. `kind` = "journal" (forms a–d) or "chapter" (form e)."""
    s = _SPACING_ACCENTS.sub("", _strip_italic(_strip_hard_markup(raw or "")))
    s = re.sub(r"^\[\d{1,4}\]\s*|\s*-\s*$", "", s).strip()
    if re.search(r"[\"“”]", s):
        return None                                  # a quoted title: an ordinary entry
    m = _INITIALS_AUTHOR_LIST.match(s)
    if not m:
        return None
    # the author list may have swallowed the start of an abbreviated journal («…, T. Greber, J. Synchrotron Rad. 2017, …»
    # reads «J. Synchrotron Rad» as a name) -> also try ending the list one or two names earlier
    ends = [n.end() for n in re.finditer(_NAME, s[:m.end()])]
    for end in [m.end()] + ends[-2:-4:-1]:
        authors = _author_surnames(s[:end])
        rest = s[end:].lstrip(" ,.")
        if _NO_TITLE_CHAPTER.match(rest):
            return {"kind": "chapter", "authors": authors, "first_author": authors[0] if authors else None,
                    "journal": None, "volume": None, "issue": None, "first_page": None, "year": _year_repair(rest)}
        rest = _TRAILING_LINKS.sub("", rest).rstrip(" .,;")
        for pat in _NO_TITLE_TAILS:
            t = pat.match(rest)
            if t and _journal_like(t.group("journal")):
                g = t.groupdict()
                return {"kind": "journal", "authors": authors, "first_author": authors[0] if authors else None,
                        "journal": g["journal"].strip(" .,"), "volume": g.get("volume"), "issue": g.get("issue"),
                        "first_page": g.get("page"), "year": g["year"]}
    return None


# 3A-7 (v2) fix 2: three title positions v1 missed (it took the author list, the journal or a note as the title):
#   (a) an ITALIC title right after an initials author list, with no year between («Doe, J., Roe, K. _Example title._
#       Example J. 43(5), 573 (2003)», «Doe, W. O., and Roe, A. G. _Example title_ (1927). Proceedings …») — the italics come
#       before any year, so they are the title, not the journal (an italic after the title still is the journal, as before);
#   (b) ACM style with a bare year after the authors' full names («Ann Doe and Bo Roe. 2026. Example Title. arXiv:…» /
#       «… In Proceedings …»): the title is the sentence after «YYYY.»; the first author's surname is taken from the full name;
#   (c) IEEE style without quotes («A. Doe and B. Roe, Example title of a paper, _Example Journal_ , vol. 4, 1972»): the
#       first comma-separated chunk after an initials author list, when it reads as a title (3+ words, a lowercase word).
def _italic_title_after_authors(work: str):
    s = _SPACING_ACCENTS.sub("", work)
    m = _INITIALS_AUTHOR_LIST.match(re.sub(r"^\[\d{1,4}\]\s*", "", s))
    if not m:
        return None
    off = len(s) - len(re.sub(r"^\[\d{1,4}\]\s*", "", s))
    it = re.match(r"\s*[.,:]?\s*([_*])(?P<title>[^_*]{8,300}?)\1", s[off + m.end():])
    if not it or len(it.group("title").split()) < 2:
        return None
    return it.group("title").strip(" .,")


_ACM_AUTHOR = "(?:[^.\\d]|(?<=\\b[A-Z])\\.)+?"
_ACM_ENTRY = re.compile(r"^(?:\[\d{1,4}\]\s*)?(?P<auth>" + _ACM_AUTHOR + r"(?:et\s+al)?)\.\s+(?P<year>(?:19|20)\d{2}[a-z]?)\.\s+"
                        r"(?P<title>\S.{3,})$", re.DOTALL)
_ACM_TITLE_END = re.compile(r"(?<!\b[A-Z])\.(?=\s|$)|\s+(?:In\s+(?=[A-Z_*])|(?i:arxiv[:\s]|doi:|https?://))")


def _acm_title(rest: str) -> str:
    m = _ACM_TITLE_END.search(rest)
    return (rest[:m.start()] if m else rest).strip()


def _acm_first_author(auth: str):
    """«Ann Doe, Bo Roe, and Cy Poe» -> «Doe»; None unless there are 2+ authors and the first chunk is 2–4 capitalized words
    (a person's full name) — a lone «Example Energy Agency. 2025.» is an organization, not a surname to compare."""
    parts = re.split(r",|\s+and\s+|\s*&\s*", auth.strip(), maxsplit=1)
    if len(parts) < 2:
        return None
    first = parts[0].strip()
    words = first.split()
    if 2 <= len(words) <= 4 and all(re.match(_UP, w) for w in words) and not re.search(r"\d", first):
        return words[-1].strip(".")
    return None


_IEEE_TITLE_CHUNK = re.compile(r"\s*,\s*(?P<title>[^,_*\"“”]{10,300}?)(?=\s*,\s*(?:[_*]|(?:19|20)\d{2}\b|vol\.|no\.|pp\b|In\s|URL\b))",
                               re.IGNORECASE)


def _ieee_comma_title(work: str):
    s = _SPACING_ACCENTS.sub("", re.sub(r"^\[\d{1,4}\]\s*", "", work))
    m = _INITIALS_AUTHOR_LIST.match(s)
    if not m:
        return None
    t = _IEEE_TITLE_CHUNK.match(s[m.end():])
    if not t:
        return None
    title = t.group("title").strip()
    if len(title.split()) < 3 or not _LOWER_WORD.search(title):
        return None
    return title


def _extract_common_fields_repair(raw: str) -> dict:
    """3A-1b Task 3 (repair mode): like _extract_common_fields, differing only in the cases listed — year "n.d." / no year
    taken from "Retrieved…" or a URL; a title after "(Year|n.d.)." can stop before a URL and before ". In " / " In Proceedings" /
    " In Findings" / ". Retrieved"; the "longest sentence" fallback branch doesn't take URL/DOI pieces; undetermined -> None.
    3B-8 batch 1: cleans item markers / markup before extracting (h, i), doesn't cut a sentence at an initial (b), URLs don't
    contain ` (g); the returned raw is the cleaned version."""
    work = _strip_hard_markup(raw)
    strict_year_m = YEAR_PATTERN.search(work)
    year = strict_year_m.group(1) if strict_year_m else _year_repair(work)
    doi_m = DOI_PATTERN_REPAIR.search(work)
    url_m = URL_PATTERN_REPAIR.search(work)
    nt = no_title_fields(work)
    if nt is not None:                       # 3A-7 fix 1: no title -> title None, the journal / volume / page fields kept
        clean = _strip_italic(work)
        return {"raw": clean, "year": nt["year"] or year, "title": None,
                "doi": doi_m.group(0).rstrip(".") if doi_m else None, "url": url_m.group(0).rstrip(".") if url_m else None,
                "first_author": nt["first_author"], "no_title": nt}
    title = None
    acm_author = None
    t2 = TITLE_QUOTED_PATTERN.search(work)
    t3 = TITLE_ITALIC_AFTER_AUTHOR_PATTERN.match(work)
    t1 = _TITLE_AFTER_YEAR_REPAIR.search(work)
    t1b = _TITLE_AFTER_YEAR_NODOT.search(work)
    t1c = _TITLE_ITALIC_AFTER_YEAR.search(work)
    ty = t1 or t1b or t1c
    if t3 and ty and ty.start() < t3.start("title"):
        t3 = None              # "(Year)" comes BEFORE the italic span -> the italics are the journal name, not the title
    t_it = None if t2 else _italic_title_after_authors(work)
    t_ieee = None if (t2 or t_it) else _ieee_comma_title(work)
    if t_ieee:
        t3 = None              # «A. Doe, Title, _Journal_ , vol.»: the italics after the title chunk are the journal
    acm = None if (t2 or t_it or t_ieee or t3 or ty) else _ACM_ENTRY.match(work)
    if t2:
        title = t2.group("title").strip()
    elif t_it:
        title = t_it
    elif t_ieee:
        title = t_ieee
    elif t3:
        title = t3.group("title").strip()
    elif acm:
        title, year, acm_author = _acm_title(acm.group("title")), acm.group("year")[:4], _acm_first_author(acm.group("auth"))
    elif ty:
        title = _cut_title(ty.group("title")).strip()
    if title:
        title = _strip_italic(title).strip(" ,.\"”“�")
    if not title:
        no_links = _WWW_PATTERN.sub(" ", URL_PATTERN_REPAIR.sub(" ", DOI_PATTERN_REPAIR.sub(" ", work)))
        no_links = _cut_title(no_links)
        pieces = [_strip_author_list_prefix(_cut_italic_venue(x.strip())) for x in _split_keep_initials(no_links)]
        for min_len, op in ((15, int.__gt__), (4, int.__ge__)):
            cands = [x.strip() for x in pieces
                     if op(len(x.strip()), min_len) and not _FALLBACK_JUNK_PATTERN.search(x)]
            if cands:
                title = _strip_italic(_pick_best_fallback_candidate(cands)).strip(" ,.\"”“�") or None
                break
    if title:
        title = _TITLE_YEAR_PREFIX.sub("", title).strip(" ,.\"”“�") or None
    clean = _strip_italic(work)
    return {
        "raw": clean,
        "year": year,
        "title": title or None,
        "doi": doi_m.group(0).rstrip(".") if doi_m else None,
        "url": url_m.group(0).rstrip(".") if url_m else None,
        "first_author": first_author_surname(clean) or acm_author,   # 3A-2: organization / unrecognized -> None
    }


def repair_link_hyphens(citations: list, pdf_text: str) -> list:
    """3A-1b Task 2: pymupdf4llm drops a "-" at the end of a line (sensible for plain words, WRONG for a DOI/URL: "s10462-\\n023"
    -> "s10462023"). The fitz text layer (`pdf_text`) still keeps "-\\n". When joining that text layer's lines: a DOI token
    (10.xxxx/…) / URL (http…, www…) containing a "-" + line break KEEPS the "-". For each entry: a DOI/URL from the Markdown
    that EXACTLY equals the fitz version with those line-break "-" removed -> replaced with the fitz version (also in raw), and
    the doi_repaired / url_repaired flag set to True. Other plain text is untouched. Edits in place and returns `citations`."""
    if not pdf_text or not citations:
        return citations
    joined = re.sub(r"-[ \t]*\r?\n[ \t]*", "-\x01", pdf_text)
    fixes = {}
    for pat in (DOI_PATTERN, URL_PATTERN, _WWW_PATTERN):
        for m in pat.finditer(joined):
            tok = m.group(0)
            if "\x01" in tok:
                fixes.setdefault(tok.replace("-\x01", "").rstrip("."), tok.replace("\x01", "").rstrip("."))
    for c in citations:
        for field, flag in (("doi", "doi_repaired"), ("url", "url_repaired")):
            v = c.get(field)
            good = fixes.get(v) if v else None
            if good and good != v:
                c["raw"] = (c.get("raw") or "").replace(v, good)
                c[field] = good
                c[flag] = True
    # 3B-8 batch 1 (h): a URL / DOI broken across lines WITHOUT a "-" ("…Guidelines.\npdf", "…/10.1007/\ns1146…"): Markdown
    # joins it with a space ("Guidelines. pdf"). Following the fitz text layer: the previous line ends mid-link (after
    # . / % _ - = ? & #) and the next line is ONLY the link's continuation (one lowercase / digit token, end of line) -> joined
    # back, no space.
    # 3B-8 batch 2: a link can break in SEVERAL places ("https://ieee-" newline "dataport.org/…/Guidelines." newline "pdf")
    # — the "-" + line-break breaks are joined first (keeping the "-"; this version is only used to find links), and only then
    # are breaks without a "-" looked for.
    link_text = re.sub(r"-[ \t]*\r?\n[ \t]*(?=[A-Za-z0-9])", "-", pdf_text)
    for m in _LINK_LINEBREAK.finditer(link_text):
        head, tail = m.group("head"), m.group("tail")
        broken, good = head + " " + tail, head + tail
        for c in citations:
            r = c.get("raw") or ""
            if broken in r:
                c["raw"] = r.replace(broken, good)
                for field, pat, flag in (("doi", DOI_PATTERN_REPAIR, "doi_repaired"),
                                         ("url", URL_PATTERN_REPAIR, "url_repaired")):
                    mm = pat.search(c["raw"])
                    if mm and mm.group(0).rstrip(".") != c.get(field):
                        c[field] = mm.group(0).rstrip(".")
                        c[flag] = True
    return citations


_LINK_LINEBREAK = re.compile(
    r"(?P<head>(?:https?://|\b10\.\d{4,9}/)[^\s`]*[./%_\-=?&#])[ \t]*\r?\n[ \t]*"
    r"(?P<tail>[a-z0-9][A-Za-z0-9/%._\-=?&#~]*)(?=[ \t]*(?:\r?\n|$))",
    re.IGNORECASE,
)


def _parse_ieee(section: str) -> list:
    """FIX bug G (mixed APA+IEEE in 1 list): IEEE_ITEM_PATTERN
    uses 1 NEXT "[n+1]" marker (or the end of string \\Z) as the end boundary
    of "[n]"'s body. When a list MIXES IEEE and APA styles (e.g. only
    "[1] ..." is numbered, followed by unnumbered APA entries), the LAST/ONLY
    IEEE item has no "[n+1]" to bound it -> its body extends to
    \\Z, SWALLOWING all the following APA citations into ONE, with 2
    consequences: (a) those APA citations vanish from the result, (b) the IEEE
    item's year/title fields may be WRONGLY taken by TITLE_AFTER_YEAR_PATTERN/
    TITLE_QUOTED_PATTERN/YEAR_PATTERN from 1 of the swallowed APA citations
    (not its own) -- WRONG DATA, not just missing data.

    Detection + self-recovery: if the body contains an "Author, X.
    (Year)" start point (APA_ITEM_SPLIT_PATTERN) AT A POSITION OTHER THAN 0 (not right at the
    start of the body -- since this IEEE citation itself may well START with "Author (Year)",
    which is normal, not a sign of wrong swallowing), the body is cut
    right at that point (keeping only the part BELONGING to this IEEE item), and the
    remainder (leftover) is run through the normal 3-strategy cascade
    (_parse_by_paragraph / _parse_apa / parse_unknown, AS _parse_section
    does with the non-IEEE part) to recover the swallowed APA citations.

    Known limitation: if 1 GENUINE IEEE citation (that swallowed nothing) happens
    to contain a "Name, X. (Year)" text fragment in the MIDDLE of its body
    (e.g. re-citing another author/year in its own content), it will be
    mistaken for a swallow point and the body cut wrongly -- a rare case, acceptable
    because the benefit (fixing a more common data-corruption bug) outweighs the
    risk (rare, and the result is still partly right instead of completely wrong
    as before)."""
    results = []
    for m in IEEE_ITEM_PATTERN.finditer(section):
        body = m.group("body").strip()
        if len(body) < 10:
            continue

        swallow_m = APA_ITEM_SPLIT_PATTERN.search(body)
        leftover = ""
        if swallow_m and swallow_m.start() > 0:
            leftover = body[swallow_m.start():]
            body = body[:swallow_m.start()].strip()

        item = _extract_common_fields(body)
        item["id"] = f"[{m.group('num')}]"
        item["style"] = "IEEE"
        results.append(item)

        if leftover:
            recovered = [
                r for r in (_parse_by_paragraph(leftover), _parse_apa(leftover), parse_unknown(leftover))
                if r
            ]
            if recovered:
                results.extend(max(recovered, key=len))
    return results


def _parse_apa(section: str) -> list:
    chunks = APA_ITEM_SPLIT_PATTERN.split(section)
    results = []
    for i, chunk in enumerate(chunks):
        chunk = chunk.strip()
        if len(chunk) < 15:
            continue
        if not (YEAR_PATTERN.search(chunk) or YEAR_LOOSE_PATTERN.search(chunk)):
            continue
        item = _extract_common_fields(chunk)
        item["id"] = f"#{i}"
        item["style"] = "APA"
        results.append(item)
    return results


def _parse_by_paragraph(section: str) -> list:
    """Best-effort split on blank-line-separated paragraphs -- many PDF-to-
    Markdown conversions (pymupdf4llm included) put exactly one reference
    per paragraph. This is far more robust than trying to regex-detect
    where one APA citation ends and the next begins, which breaks on
    several common real-world cases that APA_ITEM_SPLIT_PATTERN can't
    handle: multiple authors joined by "and" instead of "&" before the
    year, a month/day inside the year parenthetical (e.g. "(2012,
    September)"), or an author list with no initials at all (e.g. "Jyoti
    Shetty, Deepika Dash, ... (2020)"). Only trusted when it finds more
    than one entry -- otherwise the section probably isn't one-per-paragraph
    and callers should fall back to the regex-based splitter instead."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", section) if p.strip()]
    if _REPAIR.get():
        paragraphs = _join_orphan_paragraphs(paragraphs)
    results = []
    n = 0
    for para in paragraphs:
        # A paragraph is still ONE citation even if pymupdf4llm wrapped it
        # across a couple of soft-wrapped lines -- collapse those first.
        para = re.sub(r"\s*\n\s*", " ", para).strip()
        if para.lower() in SKIP_LINES or len(para) < 20:
            continue
        # FIX bug F: 1 "paragraph" (separated by blank lines) can still
        # contain SEVERAL citations glued together on exactly 1 physical line,
        # with nothing separating them (seen in practice: 2 citations "Farenas, ..." and
        # "THCS.TOANMATH.com, ..." on the same line, merged into 1 "paragraph"
        # in this function's sense) -- split once more with
        # AUTHOR_START_INLINE_PATTERN before treating the whole paragraph as 1 citation.
        pieces = _split_glued_citations(para)
        if _REPAIR.get():
            pieces = [q for piece in pieces for q in _split_glued_apa(piece)]
        for piece in pieces:
            if piece.lower() in SKIP_LINES or len(piece) < 20:
                continue
            if not (YEAR_LOOSE_PATTERN.search(piece) or (_REPAIR.get() and _ND_PATTERN.search(piece))):
                continue
            item = _extract_common_fields(piece)
            n += 1
            item["id"] = f"#P{n}"
            item["style"] = "APA"
            results.append(item)
    return results


# 3A-1b Task 0b: the token RIGHT BEFORE an APA entry start in the middle of a paragraph must be the end of the previous
# entry — a period or a link/DOI (an entry ending in a URL often has no final period: "…/RDP2009-04.html Smith, R. (2010).").
_GLUE_PREV_TOKEN = re.compile(r"(?:\.|https?://\S+|\b10\.\d{4,9}/\S+)$")


_AUTHOR_HEAD = re.compile(r"(?<=\s)" + _UP + r"[\wÀ-Ỹ'’\-]+,\s*" + _UP + r"\.")


def _split_glued_apa(text: str) -> list:
    """3A-1b Task 0b: 2 APA entries glued in 1 paragraph (pymupdf4llm merges lines) -> split at an entry start in the MIDDLE
    of the paragraph: the start of an author list "Surname, X." followed within 200 characters by a "(Year)" marker, with no
    sentence ending before the marker (one or more authors: "Smith, R. (2010)." / "Zhang, L., & Hanks, P. (2018)."). ONLY
    splits when what comes right before that point ends the previous entry (_GLUE_PREV_TOKEN: a period or a link/DOI) — a
    co-author after "&"/"and"/"," or a surname prefix "van"/"de" never comes after a sentence-ending period — and the part
    before is >= 20 characters long. Otherwise keeps 1 piece."""
    out, last = [], 0
    for m in _AUTHOR_HEAD.finditer(text):
        c = m.start()
        if c <= last:
            continue
        before = text[last:c].rstrip()
        if len(before) < 20 or not _GLUE_PREV_TOKEN.search(before):
            continue
        window = text[c:c + 200]
        hm = _YEAR_HEADER_PATTERN.search(window)
        if hm and not _has_sentence_break(re.sub(r"[.,]\s*$", "", window[:hm.start()]) + " "):
            out.append(before)
            last = c
    out.append(text[last:].strip())
    return [p for p in out if p]


# An orphan paragraph that is CLEARLY the continuation of the previous entry: a link/DOI, lowercase, a digit, "(", or a connective common mid-entry.
_CONTINUATION_START = re.compile(
    r"^(?:https?://|www\.|doi\s*:|10\.\d{4,9}/|\(|[a-zà-ỹ0-9]|(?:Retrieved|Available|Accessed|In|ISBN|ISSN|Vol\.|pp\.)\b)"
)


def _join_orphan_paragraphs(paragraphs: list) -> list:
    """3A-1b Task 1: a paragraph WITHOUT a new-entry sign (_starts_new_entry) -> APPENDED to the paragraph before it (the
    rest of an entry broken by a page break, a DOI line pushed into its own paragraph…), even when it has a year — WHEN the
    previous paragraph hasn't ended its sentence (doesn't end in . ! ?) OR the orphan is clearly a continuation
    (_CONTINUATION_START). A capitalized orphan that isn't a continuation, after an entry that has ended its sentence
    (appendix text / a table caption slipping into the end of the list, a body sentence when scanning the whole essay)
    keeps the old behavior and isn't appended. Paragraphs that are only a page number are dropped. Markdown headings ("#…")
    and SKIP_LINES rows ("English", "Tài liệu tham khảo"…) are kept as is, neither appended nor accepting appends. An orphan
    BEFORE every entry (nothing to append to) is kept as before."""
    out, can_join = [], False
    for p in paragraphs:
        flat = re.sub(r"\s*\n\s*", " ", p).strip()
        if _PAGE_NUMBER_LINE.match(flat):
            continue
        bare = re.sub(r"^[#*_\s]+|[*_\s]+$", "", flat).lower()
        if flat.startswith("#") or bare in SKIP_LINES:
            out.append(p)
            can_join = False
            continue
        if _starts_new_entry(flat):
            out.append(p)
            can_join = True
            continue
        body = _ENTRY_BULLET_START.sub("", flat, count=1)       # 3B-4: pymupdf4llm's fake bullet isn't carried into the join
        prev_open = can_join and not re.search(r"[.!?]\s*$", re.sub(r"\s*\n\s*", " ", out[-1]).strip())
        if can_join and (prev_open or _CONTINUATION_START.match(body)):
            out[-1] = out[-1] + " " + body
            continue
        out.append(p)
        can_join = False
    return out


# FIX (14th feedback round, TASK 3): the "MARKER" of 1 APA entry = "(Year)." /
# "(Year, Month)." / "(Month Year)." -- 1 valid entry has EXACTLY 1 marker. Used to
# split when other strategies merged wrongly (full author names with no initials,
# a year with a month, the first line broken between the author name and the year...).
_YEAR_HEADER_PATTERN = re.compile(
    r"\((?:[A-Za-zÀ-ỹ]+\.?\s+)?(?:19|20)\d{2}[a-z]?(?:,\s*[^()]{1,20})?\)\s*[.,]?"
)
_ENTRY_START_LINE = re.compile(r"^[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]*[\s,]")
# Legal documents (section 2.6.1) have NO "(Year)." -- recognized by their number "68/2014/QH13", "23/2015/NĐ-CP".
_LEGAL_NUMBER_PATTERN = re.compile(r"(?<![\w/])\d{1,4}/\d{4}/[A-ZĐ]{2,6}\d{0,3}(?:-[A-ZĐ]{2,6})?(?![\w/])")


_INITIALS_TOKEN = re.compile(r"(?:[A-ZÀ-Ỹ]\.?)+")


# ------------------------------------------------------------------
# 3A-1b: the citation branch's REPAIR MODE (/scan, /check, the unified flow) — enabled with repair=True in
# parse_references() / parse_references_from_sections(). OFF BY DEFAULT: checker/compliance_checks_v1.py calls
# parse_references() without repair -> /compliance keeps the old behavior (byte gate). Includes:
#   Task 1: drops page markers / page numbers / repeated header-footers; a paragraph WITHOUT a new-entry sign is APPENDED
#           to the previous entry (not dropped, not split into its own entry, even with a year); the strategy choice can't
#           be won through orphan entries.
#   Task 3: year = "n.d." for "(n.d.)" entries, no year taken from "Retrieved …" or from a URL/DOI; the APA title keeps
#           "(7th ed.)", stops before ". In " / " In Proceedings" / " In Findings" / ". Retrieved", not taken from a URL.
# The patterns shared with quality_score.py (YEAR_PATTERN, TITLE_AFTER_YEAR_PATTERN) are NOT changed — the format score keeps
# the old rules. A ContextVar (not a global) -> each Flask thread/request has its own value.
_REPAIR = contextvars.ContextVar("citation_extractor_repair_3a1b", default=False)


@contextlib.contextmanager
def _repair_mode(on):
    token = _REPAIR.set(bool(on))
    try:
        yield
    finally:
        _REPAIR.reset(token)


_PAGE_MARKER_LINE = re.compile(r"^\s*<!--\s*Trang\s+\d+\s*-->\s*$")
_PAGE_NUMBER_LINE = re.compile(r"^\s*(?:\d{1,4}|[ivxlcdm]{1,7})\s*$", re.IGNORECASE)
_FURNITURE_MAX_LEN = 100


def _is_page_anchor(line: str) -> bool:
    return bool(_PAGE_MARKER_LINE.match(line) or _PAGE_NUMBER_LINE.match(line))


def _furniture_norm(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().lower())


def _near_page_breaks(lines: list) -> set:
    """Indexes of the text lines within 2 text lines right before/after a page-break anchor: pdf_to_md's <!-- Trang N -->
    marker OR a line holding only a page number (step01_parse_sections removes page markers from full_text, leaving only the
    page number)."""
    near = set()
    for m in (i for i, line in enumerate(lines) if _is_page_anchor(line)):
        for step in (-1, 1):
            j, seen = m + step, 0
            while 0 <= j < len(lines) and seen < 2 and not _is_page_anchor(lines[j]):
                if lines[j].strip():
                    near.add(j)
                    seen += 1
                j += step
    return near


def _page_furniture(doc_text: str) -> set:
    """The whole essay's REPEATED header/footer: short lines around page breaks, identical after replacing digits, occurring
    on >= 2 DIFFERENT lines. Entry-start lines ("[12]" on its own…) never count, even if they repeat after replacing digits."""
    lines = doc_text.split("\n")
    seen = {}
    for j in _near_page_breaks(lines):
        line = lines[j]
        if (len(line.strip()) <= _FURNITURE_MAX_LEN and not _PAGE_NUMBER_LINE.match(line)
                and not _starts_new_entry(line)):
            seen.setdefault(_furniture_norm(line), set()).add(j)
    return {t for t, js in seen.items() if len(js) >= 2}


def _strip_page_furniture(text: str, doc_text: str = None) -> str:
    """Task 1: removes «page furniture» at page breaks in `text`: lone page numbers and repeated header/footers — detected
    on `doc_text` (the whole essay; default = `text`) because the reference section may have only 1 page break. Only removes
    lines RIGHT around a page break. The page markers themselves are left for _clean_markdown_noise to remove as before."""
    lines = text.split("\n")
    furniture = _page_furniture(text if doc_text is None else doc_text)
    near = _near_page_breaks(lines)
    drop = {i for i, line in enumerate(lines) if _PAGE_NUMBER_LINE.match(line)}
    drop |= {j for j in near if _furniture_norm(lines[j]) in furniture}
    return "\n".join(line for i, line in enumerate(lines) if i not in drop)


_ENTRY_NUMBER_START = re.compile(r"^(?:\[\d{1,4}\]|\d{1,4}\.\s)")
_ENTRY_BULLET_START = re.compile(r"^[-*•–]\s+")
# An ORGANIZATION author: "Organization name. (year|n.d.)." — e.g. "International DOI Foundation. (2017)." / "Crossref. (n.d.)."
_ORG_AUTHOR_START = re.compile(
    r"^" + _UP + r"[^()\n]{0,150}?\.\s*\((?:(?:19|20)\d{2}[a-z]?(?:,[^()]{0,20})?|n\.\s?d\.)\)"
)
_ND_PATTERN = re.compile(r"\(\s*n\.\s?d\.\s*\)", re.IGNORECASE)
# 3B-4d task 2: organization names starting with a LOWERCASE letter ("arXiv. (n.d.).", "eBay. (2020).", "iRobot. (2019).")
# — stricter than the capitalized version: a short name (<= 60 characters), NO period inside, and ". (year)" / ". (n.d.)"
# REQUIRED right after the name — so the lowercase continuation of a normal entry ("retrieval. Proceedings …") isn't
# mistaken for a new entry.
_ORG_AUTHOR_START_LOWER = re.compile(
    r"^[a-zà-ỹ][^()\n.]{0,60}\.\s*\((?:(?:19|20)\d{2}[a-z]?(?:,[^()]{0,20})?|n\.\s?d\.)\)"
)
# Legal documents when the PDF text layer GLUES WORDS ("Nghịđịnh số23/2015/NĐ-CP"): _LEGAL_NUMBER_PATTERN requires a
# non-letter before the number, so it can't catch them — adds the document type at the start of the paragraph and a number
# with no boundary required before it.
_LEGAL_DOC_START = re.compile(
    r"^(?:Luật|Bộ\s*luật|Hiến\s*pháp|Pháp\s*lệnh|Nghị\s*định|Nghị\s*quyết|Thông\s*tư|Quyết\s*định|Chỉ\s*thị|Công\s*văn)\b",
    re.IGNORECASE,
)
_LEGAL_NUMBER_LOOSE = re.compile(r"\d{1,4}/\d{4}/[A-ZĐ]{2,6}")


def _starts_new_entry(text: str) -> bool:
    """Task 1: a «new-entry sign» at the start of 1 paragraph: an ordinal [n] / "n."; an APA author pattern (the existing
    AUTHOR_START_PATTERN); an organization author "Name. (year|n.d.)."; a legal document number (the existing
    _LEGAL_NUMBER_PATTERN, or a document type "Luật/Nghị định/…" at the start of the paragraph, or a number "23/2015/NĐ" when
    the text layer glues words — within the first 150 characters); a full-name author with no initials ("Nguyễn Văn A
    (2020)") — a "(Year)" marker within the first 150 characters with no sentence ending before it (like
    _parse_by_year_header).
    3B-4: a lone BULLET is NO LONGER a new-entry sign — pymupdf4llm turns the list's hanging-indent lines into "- …",
    including an entry's FOLLOWING lines ("- retrieval. Proceedings…", "- https://doi.org/…"). The bullet is stripped and
    the remaining signs are checked on what follows."""
    t = text.lstrip()
    if _ENTRY_NUMBER_START.match(t):
        return True
    t = _ENTRY_BULLET_START.sub("", t, count=1)
    t = re.sub(r"^[*_]+", "", t)
    if AUTHOR_START_PATTERN.match(t) or _ORG_AUTHOR_START.match(t) or _ORG_AUTHOR_START_LOWER.match(t):
        return True
    if (_LEGAL_NUMBER_PATTERN.search(t[:150]) or _LEGAL_DOC_START.match(t)
            or _LEGAL_NUMBER_LOOSE.search(t[:150])):
        return True
    hm = _YEAR_HEADER_PATTERN.search(t[:150])
    return bool(hm and re.match(_UP, t)
                and not _has_sentence_break(re.sub(r"[.,]\s*$", "", t[:hm.start()]) + " "))


# Task 3: the title after "(Year)." / "(n.d.)." — like TITLE_AFTER_YEAR_PATTERN but accepting "(n.d.)" and letting the title
# stop before a URL ("…(7th ed.). https://…" -> keeps "(7th ed.)"). A SEPARATE pattern; the one shared with quality_score.py is unchanged.
_TITLE_AFTER_YEAR_REPAIR = re.compile(
    # 3B-8 batch 1 (i): also stops at ". _Journal_" / ". *Journal*" (an italic journal name right after the title)
    r"\((?:\d{4}[a-z]?(?:,\s*[A-Za-zÀ-Ỹ]+)?|n\.\s?d\.)\)\.\s*(?P<title>.+?)\.(?=\s+" + _UP + r"|\s+https?://|\s+[_*]\S|\s*$)",
    re.DOTALL,
)
_TITLE_STOP = re.compile(r"\.\s+In\s|\s+In\s+(?:Proceedings|Findings)\b|\.\s+Retrieved\b")
_RETRIEVED_SPAN = re.compile(r"\bRetrieved\b[^()]*?(?:\bfrom\b|(?=https?://)|$)", re.IGNORECASE)
_WWW_PATTERN = re.compile(r"\bwww\.[^\s,;\)\]]+", re.IGNORECASE)


def _cut_title(title):
    m = _TITLE_STOP.search(title or "")
    return title[:m.start()] if m else title


def _year_repair(raw: str):
    """Task 3: the year when there's NO "(YYYY)": "(n.d.)" -> "n.d."; the loose year skips years inside a URL/DOI and inside
    "Retrieved … from"; otherwise as before (takes the year closest to the end, skipping a year right after "Accessed")."""
    if _ND_PATTERN.search(raw):
        return "n.d."
    blocked = [m.span() for p in (URL_PATTERN, DOI_PATTERN, _WWW_PATTERN, _RETRIEVED_SPAN) for m in p.finditer(raw)]
    for m in reversed(list(YEAR_LOOSE_PATTERN.finditer(raw))):
        if any(a <= m.start() < b for a, b in blocked):
            continue
        if re.search(r"accessed\s*:?\s*$", raw[max(0, m.start() - 20):m.start()], re.IGNORECASE):
            continue
        return m.group(0)
    return None


def _has_sentence_break(prefix: str) -> bool:
    """Has sentence-ending punctuation (. : ? !) followed by whitespace, EXCEPT when the token right
    before it is only a name initial ("L.", "B.S.", "J.K.")."""
    for m in re.finditer(r"(\S+?)[.:?!]\)?\s", prefix):
        if not _INITIALS_TOKEN.fullmatch(m.group(1)):
            return True
    return False


def _parse_by_year_header(section: str) -> list:
    """Splits by LINE: 1 line opens a new entry when (a) the entry being collected ALREADY has a
    "(Year)" marker AND (b) this line + at most the next 2 lines contain 1 new marker within the
    first ~150 characters AND (c) the line starts with an uppercase letter (an author name). Doesn't split
    when the entry being collected has no marker yet (this line is just the continuation of a long
    title/author name)."""
    lines = [l.strip() for l in section.splitlines()]
    lines = [l for l in lines if l and l.lower() not in SKIP_LINES]
    entries, cur, cur_has_header = [], [], False
    for i, line in enumerate(lines):
        window = " ".join(lines[i:i + 3])[:150]
        # the EARLIEST marker in the window: "(Year)." OR a legal-document number
        _cands = [m for m in (_YEAR_HEADER_PATTERN.search(window), _LEGAL_NUMBER_PATTERN.search(window)) if m]
        hm = min(_cands, key=lambda m: m.start()) if _cands else None
        # The part BEFORE the marker must be a pure author block (no sentence ending
        # with a period/colon) -- if there is one, this line is just the tail of the entry
        # being collected ("Proceedings At: Trondheim, Norway." right before the next entry).
        starts_new = bool(
            cur and cur_has_header and _ENTRY_START_LINE.match(line) and hm
            # an ORGANIZATION author ending with a period right before the marker ("Department of Finance and
            # Administration. (2006).") -- that final period isn't the end of the previous entry's sentence
            and not _has_sentence_break(re.sub(r"[.,]\s*$", "", window[:hm.start()]) + " ")
        )
        if starts_new:
            entries.append(" ".join(cur))
            cur, cur_has_header = [], False
        cur.append(line)
        if _YEAR_HEADER_PATTERN.search(line) or _LEGAL_NUMBER_PATTERN.search(line):
            cur_has_header = True
    if cur:
        entries.append(" ".join(cur))
    results = []
    for n, raw in enumerate(entries, 1):
        raw = raw.strip()
        if len(raw) < 20 or not YEAR_LOOSE_PATTERN.search(raw):
            continue
        item = _extract_common_fields(raw)
        item["id"] = f"#Y{n}"
        item["style"] = "APA"
        results.append(item)
    return results


def parse_unknown(section: str) -> list:
    raw_lines = [line.strip() for line in section.splitlines() if line.strip()]
    # FIX bug F: 1 physical line can contain SEVERAL citations glued together,
    # with nothing separating them (see _split_glued_citations) -- split before
    # grouping lines by AUTHOR_START_PATTERN below; otherwise the whole glued line
    # would be treated as 1 single text block of the citation being collected, and the 2nd
    # one onward inside it would never be recognized as a new citation.
    lines = []
    for line in raw_lines:
        lines.extend(_split_glued_citations(line))

    citations = []
    current = ""
    started = False  # FIX (small): only starts collecting text AFTER the first citation is seen

    for line in lines:
        lower = line.lower()
        if lower in SKIP_LINES:
            continue

        if AUTHOR_START_PATTERN.match(line):
            if current:
                citations.append(current.strip())
            current = line
            started = True
            continue

        if started:  # skips text BEFORE the first citation, so it doesn't leak into the first entry
            current += " " + line

    if current:
        citations.append(current.strip())

    results = []
    for i, raw in enumerate(citations):
        if len(raw) < 20:
            continue
        item = _extract_common_fields(raw)
        item["id"] = f"#H{i+1}"
        item["style"] = "heuristic"
        results.append(item)
    return results


def _parse_section(section: str) -> list:
    """Runs the citation-splitting cascade on 1 text block ALREADY IDENTIFIED as
    the References section (no longer searching for the header itself -- see parse_references() and
    parse_references_from_sections() for the 2 ways this section is identified).

    Automatically tries the IEEE style first ([1], [2] ...) and returns right away if it yields results
    (an [n] marker is unambiguous, no need to compare with other strategies).

    For the rest (APA / unknown style), RUNS ALL THREE splitting strategies and
    TAKES THE RESULT WITH THE MOST ENTRIES, instead of trying them in turn and stopping at the
    first "non-empty" strategy:
      - _parse_by_paragraph : splits by paragraphs separated by blank lines
        (the common convention in PDF->Markdown, 1 citation per paragraph).
      - _parse_apa           : splits with the regex "Author, X. (Year)" -- ONLY
        reliable when exactly 1 author (or author block) sits right before the
        year; several co-authors joined by "and"/"&", or a year with a
        month/day (e.g. "(2012, September)"), make this regex FAIL to
        split at the next citation's start -- it still "succeeds"
        but wrongly merges 2+ citations into one, so it can't be trusted even
        when it returns a non-empty result.
      - parse_unknown        : splits by line, using AUTHOR_START_PATTERN to
        recognize the start of a new citation -- good with 1-line
        citations, but misses authors with no initials (e.g. "Jyoti
        Shetty, Deepika Dash...").
    "Splitting out MORE entries" is the most reliable signal for "splitting more
    correctly", since the common error of every strategy here is WRONG MERGING (under-split)
    and rarely over-splitting in a real reference section.

    FIX Bug A: previously, if ieee_matches was NOT empty (even though the whole body was then
    filtered out as too short), the function returned [] immediately, without trying APA/
    heuristic. Now it only returns early when _parse_ieee() actually produces RESULTS,
    not merely based on whether there was an initial raw match.
    """
    ieee_results = _parse_ieee(section)
    if ieee_results:
        return ieee_results

    candidates = [
        r for r in (_parse_by_paragraph(section), _parse_apa(section), parse_unknown(section),
                    _parse_by_year_header(section))
        if r
    ]
    if candidates and _REPAIR.get():
        # 3A-1b Task 1: entries WITHOUT a new-entry sign (fragments of other entries) don't count — picks the strategy with
        # the most entries THAT HAVE a new-entry sign; on a tie, fewer orphan entries; still tied, the old order.
        def _rank(r):
            orphans = sum(1 for it in r if not _starts_new_entry(it.get("raw") or ""))
            return (len(r) - orphans, -orphans)
        return max(candidates, key=_rank)
    if candidates:
        return max(candidates, key=len)

    return []


def parse_references(full_text: str, repair: bool = False) -> list:
    """
    Extracts every citation from the WHOLE TEXT (a raw string, not yet parsed into
    sections) -- finds the References/Tài liệu tham khảo header itself with a regex, then
    cuts the text from there to the end of the document.

    If the text has ALREADY been split into list[Section] by parse_sections.py
    (the app.py case -- which parses sections to archive .md/.json for every
    uploaded PDF), use parse_references_from_sections() instead of this function --
    reusing the existing section_type == "references" result, instead of
    rescanning the whole text with REFERENCES_HEADER_PATTERN a 2nd time.
    """
    if repair:
        with _repair_mode(True):
            return parse_references(_strip_page_furniture(full_text))
    section = find_reference_section(full_text)

    used_fallback_scan = False
    if not section and _REPAIR.get():
        # 3A-1b Task 0b: the citation branch does NOT scan the whole essay when there's no reference section — previously
        # body sentences with a year were taken as "entries". The caller reports the reason via reference_section_found().
        logger.info("[CitationExtractor] No reference section found -- 0 entries (repair mode, not scanning the whole essay)")
        return []
    if not section:
        logger.warning(
            "No 'References/Tài liệu tham khảo' header found -- "
            "scanning the whole text. The result may include in-sentence citations "
            "(e.g. '...as [1] showed...') if the text uses the IEEE style."
        )
        section = full_text
        used_fallback_scan = True

    results = _parse_section(section)
    if results:
        return results

    if used_fallback_scan:
        logger.warning(
            "Could not parse as either IEEE or APA after scanning the whole text -- "
            "the heuristic result below has LOW reliability, check it by hand."
        )
    else:
        logger.info("[CitationExtractor] Using the fallback heuristic parser")

    return []


def _section_field(section, key: str, default=None):
    """Reads 1 field from a section, accepting both a dict (read from *_sections.json)
    and a Section dataclass (the direct result of parse_sections(), before a
    round-trip through JSON) -- both forms occur in the codebase."""
    if isinstance(section, dict):
        return section.get(key, default)
    return getattr(section, key, default)


def parse_references_from_sections(sections: list, repair: bool = False) -> list:
    """Like parse_references(), but takes as input the list[dict] of sections already
    split + classified (section_type) by step01_parse_sections.py, instead
    of the raw full text -- used when the caller (app.py) ALREADY HAS this section list
    (every uploaded PDF is parsed to archive .md/.json), so there's no need for
    _clean_markdown_noise() + REFERENCES_HEADER_PATTERN.search() to rescan the
    WHOLE document (cover, table of contents, every chapter...) a 2nd time just to find
    the very position parse_sections.py had already determined.

    Uses the "references" section's full_text (not text): if the
    References part has nested sub-headings (e.g. "##### English" /
    "##### Vietnamese" -- see output/2026-08-20_27_bai_B_....md), the real
    citation content lives in those child sections, and full_text already merges the
    content of every child section into the parent (attach_full_text()).

    If no section is classified as "references" (the header doesn't
    match parse_sections.py's BOILERPLATE_TITLES/keyword list, or the
    file has no headings), falls back to parse_references() rescanning the full
    text joined from every section -- keeping the same reliability as before, only losing the
    "no double scan" optimization in this rare branch.
    3A-1b: repair=True = the citation branch's repair mode (see _REPAIR); off by default as before.
    """
    if repair:
        with _repair_mode(True):
            return parse_references_from_sections(sections)
    # FIX (14th feedback round): step01_parse_sections.py now marks the REFERENCES child
    # sections ("English"/"Vietnamese") as "references" TOO; the parent section's full_text ALREADY
    # merges the children's content, so only the TOP-LEVEL "references" section is taken (the smallest level
    # in 1 consecutive run) -- otherwise every entry would be counted twice (test_z3_citation_count
    # caught it: 7 entries -> 14).
    ref_sections, keep_level = [], None
    for s in sections:
        lvl = _section_field(s, "level")
        if keep_level is not None and isinstance(lvl, int) and lvl <= keep_level:
            keep_level = None
        if _section_field(s, "section_type") == "references":
            if keep_level is None:
                ref_sections.append(s)
                keep_level = lvl if isinstance(lvl, int) else None
    # 3A-1b: repeated header/footers are detected across the WHOLE ESSAY — joining `text` (not full_text: the parent
    # section's full_text already merges its children, so joining it would duplicate lines and make 1 line appear "twice")
    doc_text = "\n\n".join(_section_field(s, "text") or "" for s in sections) if _REPAIR.get() else None
    if not ref_sections:
        full_text = "\n\n".join(
            _section_field(s, "full_text") or _section_field(s, "text") or "" for s in sections
        )
        if _REPAIR.get():
            full_text = _strip_page_furniture(full_text, doc_text)
        return parse_references(full_text)

    combined = "\n\n".join(
        _section_field(s, "full_text") or _section_field(s, "text") or "" for s in ref_sections
    )
    if _REPAIR.get():
        combined = _strip_page_furniture(combined, doc_text)
    combined = _clean_markdown_noise(combined)
    return _parse_section(combined)


def reference_section_found(sections: list) -> bool:
    """3A-1b Task 0b: whether the report has a reference section — a section classified as "references", OR a heading
    matching REFERENCES_HEADER_PATTERN (like find_reference_section). Used to record the reason when the list is empty:
    "không tìm thấy mục tài liệu tham khảo" (no reference section) differs from "không tách được mục nào" (a section exists
    but no entries could be split)."""
    if any(_section_field(s, "section_type") == "references" for s in sections):
        return True
    text = "\n\n".join(
        f"{'#' * (_section_field(s, 'level') or 1)} {_section_field(s, 'title') or ''}\n{_section_field(s, 'text') or ''}"
        for s in sections
    )
    return bool(find_reference_section(text))


# ------------------------------------------------------------------
# FIX bug P: traces the REAL sentence in the ESSAY BODY (not in the
# References themselves) containing the citation marker of 1 specific citation, attached to
# context_sentence -- verify_citation() (verifier.py) reads this field to do a real
# SEMANTIC match (citing sentence vs abstract), instead of silently using the title
# as a fake "citing sentence" (the OLD behavior before this fix -- see the detailed explanation
# in verifier.py::verify_citation()).
#
# A SURVEY of the real data (output/*.md) to learn what markers in the BODY look
# like (DIFFERENT from the markers in the References themselves):
#   - IEEE style (the most common in the data at hand, e.g. 1706.00933v7.md,
#     arXiv papers): "...Dybå et al. [21] showed..." or just "...[10]."
#     -- ONLY the number in square brackets. Also seen: SEVERAL ids MERGED
#     in 1 bracket (e.g. "[90, 71, 37, 35]") -- the id must be recognized ANYWHERE
#     IN that list, not only an exact lone "[n]".
#   - APA style: a wider survey of 21 files found ONLY 1 file
#     (edit_proposal_<student-id>.md -- which has NO real References, being a
#     "meta" file about proposed essay edits, not a standard example) with real APA
#     markers like "(Mehra et al., 2021)"/"(Söbke, 2015)". EVERY file with
#     REAL References in the current corpus (theses, arXiv papers) uses
#     the IEEE style in the body, EVEN when the References are cited in
#     APA style (e.g. the statistics paper 1706.00933v7.md numbers [1]-[102]
#     in the body while each citation in its References is written in
#     APA form "Author, X. (Year)."). So: the body's marker style is recognized
#     BASED ON citation["id"] (whether it has "[" or not), NOT on
#     citation["style"] (the style reflects how it's WRITTEN in the References, which
#     CAN differ from how it's CITED in the body).
#   - An APA marker in the body may be written MORE BRIEFLY than in the References (e.g.
#     just "(Smith, 2020)" instead of the full author line) -- the raw string isn't
#     compared; it's matched by the FIRST AUTHOR'S SURNAME + YEAR (reusing
#     _extract_first_author_surname() above), ACCEPTING both English connectives
#     ("et al.", "and", "&") AND Vietnamese ones ("và", "cộng sự") --
#     found in the survey: "(Zhang và Hanks, 2018)", "(Tran và cộng sự,
#     2019)".
_SENTENCE_BOUNDARY_PATTERN = re.compile(r"\.(?=\s+[A-ZÀ-Ỹ])")

_APA_ET_AL_CONNECTOR = r"(?:et\s+al\.?|và\s+cộng\s+sự|cộng\s+sự|and|&|và)"


def _ieee_marker_pattern(num: str) -> re.Pattern:
    """A regex matching "[num]" with EXACTLY that number, even when num sits in a list of
    several ids merged in 1 square bracket (e.g. "[90, 71, 37, 35]") -- uses
    \\b to avoid confusing "[12]" with "[120]"/"[1]"."""
    return re.compile(
        r"\[(?:\d+\s*[,;]\s*)*" + re.escape(num) + r"\b(?:\s*[,;]\s*\d+)*\]"
    )


def _apa_marker_pattern_v2(surname: str, year: str):
    """3B-4b task 4: APA citation markers in the body, additionally accepting:
      - in parentheses, a surname NOT at the start of the parentheses because several sources are separated by ";":
        "(Tran & Le, 2021; Nguyen, 2020)";
      - the narrative form: "Surname et al. (year)", "Surname và cộng sự (year)", "Surname & Surname (year)",
        "Surname and Surname (year)", "Surname (year)".
    The parenthetical form keeps exactly the old condition for the "Surname … year" part of ONE source (not crossing ";")."""
    s, y = re.escape(surname), re.escape(year)
    other = r"[A-ZÀ-Ỹ][\wÀ-ỹ'’\-]+"
    paren = (r"\((?:[^()]*?;\s*)?" + s + r"(?:[^();]{0,80}?" + _APA_ET_AL_CONNECTOR + r")?[^();]{0,20}?" + y +
             r"[a-z]?\s*(?:;[^()]*)?\)")
    narrative = (r"\b" + s + r"(?:\s+(?:et\s+al\.?|và\s+cộng\s+sự|(?:&|and|và)\s+" + other + r"))?,?\s*\(\s*" + y +
                 r"[a-z]?\s*\)")
    return re.compile(paren + "|" + narrative)


def _apa_marker_pattern(surname: str, year: str):
    """A regex matching "(Surname ... Year)" in the body -- does NOT require it to be
    verbatim like the References (it may have fewer authors, use other connectives),
    only that the FIRST AUTHOR'S SURNAME + YEAR appear together in 1 pair of parentheses."""
    return re.compile(
        r"\(\s*" + re.escape(surname) + r"(?:[^()]{0,80}?" + _APA_ET_AL_CONNECTOR + r")?"
        r"[^()]{0,20}?" + re.escape(year) + r"[a-z]?\s*\)"
    )


def _extract_sentence_around(text: str, start: int, end: int, max_len: int = 400) -> str:
    """Cuts out 1 SENTENCE (or a short passage if no clear sentence boundary is
    found) SURROUNDING position [start:end] -- uses the sentence-boundary PATTERN "." +
    whitespace + an UPPERCASE letter (the same technique used in TITLE_AFTER_YEAR_
    PATTERN) to avoid wrongly cutting at "et al."/"Node.js"/decimal numbers..."""
    left_window = text[max(0, start - max_len):start]
    left_matches = list(_SENTENCE_BOUNDARY_PATTERN.finditer(left_window))
    sent_start = (max(0, start - max_len) + left_matches[-1].end()) if left_matches else max(0, start - max_len)
    # do NOT cross a paragraph boundary (blank line) going backwards
    para_break = text.rfind("\n\n", sent_start, start)
    if para_break != -1:
        sent_start = para_break + 2

    right_window = text[end:end + max_len]
    right_match = _SENTENCE_BOUNDARY_PATTERN.search(right_window)
    sent_end = end + (right_match.end() if right_match else len(right_window))
    para_break_fwd = text.find("\n\n", end, sent_end)
    if para_break_fwd != -1:
        sent_end = para_break_fwd

    sentence = re.sub(r"\s+", " ", text[sent_start:sent_end]).strip()
    return sentence


_LEADING_NUMBER_PATTERN = re.compile(r"^[\s\-\*_#>]*(\d{1,4})[.\s\*_:)]")


def _guess_reference_number(citation: dict):
    """Guesses the IEEE ordinal of 1 citation, NOT relying only on an id of the form
    "[n]" -- found for real in 2609.11303v1.md: the body uses clear markers
    "[1]", "[5]", "[10]"... (IEEE), but the References section itself
    is formatted "- **1** Author..." (with no real square brackets), making
    citation_extractor.py fall to the fallback and assign the id "#P1" (not starting
    with "[") -- relying only on the id to choose the strategy would MISS
    this whole group of citations (12/12 cases found nothing, verified
    directly). So: if the id is NOT of the form "[n]", try guessing the
    ordinal from the FIRST CHARACTERS of raw (which still keeps the "1" even though the
    real square brackets were lost during parsing)."""
    cid = citation.get("id") or ""
    if cid.startswith("["):
        num = cid.strip("[]")
        return num if num.isdigit() else None
    raw = citation.get("raw") or ""
    m = _LEADING_NUMBER_PATTERN.match(raw)
    return m.group(1) if m else None


def find_context_sentence(full_text: str, citation: dict):
    """Finds the REAL sentence in the ESSAY BODY (before the References) containing
    this citation's citation marker, returning None if NO marker is found (e.g. the
    student cited in a wrong format, or the citation isn't actually cited
    in the body) -- the title must NOT be used as an implicit substitute
    (see the explanation at the top of this file).

    If 1 citation is cited SEVERAL TIMES, takes the FIRST marker appearing
    in the body (the simplest approach -- can be extended later, e.g. merging
    several sentences or choosing the "most context-rich" sentence).

    Tries BOTH strategies (NOT relying solely on the id) in priority
    order: the IEEE ordinal first (far more common in the real data at
    hand, see _guess_reference_number()), then the APA author-year -- if the first
    strategy can't guess a valid number OR finds nothing in the
    body, the other strategy is tried before concluding None."""
    cleaned, ref_match = _reference_heading(full_text)
    body_end = ref_match.start() if ref_match else len(cleaned)

    def _first_in_body(pattern):
        # finditer() returns in POSITION ORDER -- the FIRST match is
        # the EARLIEST one; if even this match lies FROM body_end
        # onward (in/after the References), there are NO other matches in
        # the body (every later match is at a LATER position).
        m = next(pattern.finditer(cleaned), None)
        if m is None or m.start() >= body_end:
            return None
        return _extract_sentence_around(cleaned, m.start(), m.end())

    num = _guess_reference_number(citation)
    if num is not None:
        result = _first_in_body(_ieee_marker_pattern(num))
        if result is not None:
            return result

    # 3B-4b task 4: strips the item marker ("- ", "[3] ", "3. ") before recognizing the surname — previously bulleted entries
    # (which pymupdf4llm adds for hanging-indent lists) never had a citing sentence; markers also accept et al. / narrative /
    # several ";"-separated sources.
    raw = _ENTRY_LEAD_MARKER.sub("", citation.get("raw") or "", count=1)
    surname = _extract_first_author_surname(raw)
    year = citation.get("year")
    if surname and year:
        result = _first_in_body(_apa_marker_pattern_v2(surname, year))
        if result is not None:
            return result

    return None


def _run_cli(path: str) -> None:
    """A simple CLI: reads 1 real file (a plain .md/.txt, or a *_sections.json
    already split by step01_parse_sections.py -- see sections_to_json() in
    app.py) then prints the list of parsed citations, instead of always running 5
    fixed self-tests as before (previously `python citation_extractor.py
    <file>` SILENTLY IGNORED argv and still ran the same 5 self-tests unchanged
    -- producing confusing "foreign" output unrelated to the file passed in)."""
    with open(path, encoding="utf-8") as f:
        raw = f.read()

    if path.endswith("_sections.json"):
        sections = json.loads(raw)
        citations = parse_references_from_sections(sections)
    else:
        citations = parse_references(raw)

    print(f"=== parse_references() on {path} ({len(citations)} citations) ===")
    for c in citations:
        print(c)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    if len(sys.argv) > 1:
        _run_cli(sys.argv[1])
        sys.exit(0)

    sample = """
    Nội dung tiểu luận...

    ### **REFERENCES**

    [1] J. Smith, "Deep Learning for Text Classification," IEEE Trans. NLP, 2020.
    [2] A. Nguyen and B. Tran, "A Completely Fabricated Study on Quantum NLP," Journal of Nonexistent Science, 2023.
    """
    print("=== Test 1: IEEE style with a markdown header ===")
    for c in parse_references(sample):
        print(c)

    print("\n=== Test 2: APA style, title containing a period (Node.js) ===")
    sample2 = """
    References

    Smith, J. (2020). Building scalable apps with Node.js and React.js frameworks. Journal of Web Dev.
    Tran, V., & Le, H. (2022). A study on microservices. Tech Journal.
    """
    for c in parse_references(sample2):
        print(c)

    print("\n=== Test 3: bug A -- a fake IEEE marker in a sentence, NO reference list ===")
    sample3 = """
    Kết quả này dựa trên [1] và không có phần References thật.

    References

    Smith, J. (2020). A real APA paper here without dot in title. Some Journal.
    """
    for c in parse_references(sample3):
        print(c)

    print("\n=== Test 4: bug F -- 2 citations glued together on EXACTLY 1 LINE "
          "(the second author is a domain name) must be split into 2 ===")
    sample4 = """
    References

    Farenas, "Building a RAG Pipeline," Medium, Feb. 10, 2024. [Online]. THCS.TOANMATH.com, "Tai lieu va de thi Toan THCS mien phi," [Online]. Available: https://thcs.toanmath.com. [Accessed: May, 2026].
    """
    result4 = parse_references(sample4)
    assert len(result4) == 2, f"Test 4 FAILED: expected 2 citations, got {len(result4)}"
    for c in result4:
        print(c)
    print("Test 4 PASSED (2 citations).")

    print("\n=== Test 5: bug F guard -- must NOT wrongly split inside a list "
          "of several co-authors (the last author + title look like a new citation) ===")
    sample5 = """
    References

    J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, "BERT: Pre-training of Deep Bidirectional Transformers," in Proc. NAACL-HLT, 2019.
    """
    result5 = parse_references(sample5)
    assert len(result5) == 1, f"Test 5 FAILED: expected 1 citation, got {len(result5)}: {result5}"
    for c in result5:
        print(c)
    print("Test 5 PASSED (1 citation, not split at 'Toutanova,').")