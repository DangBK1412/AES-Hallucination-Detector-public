# -*- coding: utf-8 -*-
"""3F round 1: ONE recognizer for in-text citations and ONE matcher from each citation to the reference list.

Before 3F there were two mappings (docs/changes/IN_TEXT_CITATION_inventory.md, C2): the citing sentence of an entry
(citation_extractor.find_context_sentence: the PRINTED number, or the first-author surname + year) and the cited flag /
CITE-DUTY-01 (citation_inbody_check, compliance_checks_v1: the number as a LIST POSITION, or the key (surname, year)). The
two could disagree. Every caller now goes through `analyze()`:
  - the cited flag of entry i   = at least one in-text citation is `matched` to entry i;
  - the citing sentence of i    = the sentence of the FIRST such citation (in reading order);
  - the `in_text` JSON block    = every in-text citation, classified matched / mismatch / missing_in_list, + `uncited`;
  - CITE-DUTY-01's cross-check  = the same matcher on the PDF-span text (compliance_checks_v1).

Matching rules (the 4 fixes of 3F round 1, task A):
  1. Surnames are compared after accent folding + casefold: «Trần» = «Tran», «Müller» = «Muller», «Đặng» = «Dang».
  2. The year letter is kept: 2020a and 2020b are different entries. A citation without a letter matches a lettered
     entry only when that entry is the ONLY one with that surname and year (and the other way round).
  3. Numeric ranges count every number: [3-5] = 3, 4, 5; [3, 5-7] = 3, 5, 6, 7.
  4. A number goes to the entry with that PRINTED number ("[3]", "3."); only when no entry carries a printed number
     (an unnumbered list cited by number) does it fall back to the list position.

Classification of one in-text citation:
  matched          exactly one entry (rules above);
  mismatch         no exact match but a near entry: same surname with another year, a near surname (small edit distance)
                   with the same year, a citation without a letter that fits several lettered entries, or a number with
                   no entry (beyond the list, or a gap in the numbering);
  missing_in_list  nothing near.
An entry is `uncited` when no citation points to it at all; an entry that is only the near entry of a mismatch is not
uncited (it is reported once, on the mismatch) but its cited flag is False (only an exact match counts as cited).
No network, no LLM. Pure text."""
import re
import unicodedata

# ----------------------------------------------------------------------------------------------------------------------
# normalization
# ----------------------------------------------------------------------------------------------------------------------
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'"})
# 1f: a diacritic the PDF text layer writes as a separate character («Krajnovi´c», «Pr¨uss-Ust¨un»): part of the name,
# dropped when folding (so «Krajnovi´c» = «Krajnović» = «Krajnovic»)
_SPACING_DIACRITICS = "´¨`˜ˆˇ˘¸˙˚"
_DROP_DIACRITICS = str.maketrans("", "", _SPACING_DIACRITICS)


def fold(s):
    """Accent-folded, casefolded: «Trần» -> «tran», «Müller» -> «muller», «Đặng» -> «dang»."""
    s = unicodedata.normalize("NFKD", (s or "").translate(_APOSTROPHES).translate(_DROP_DIACRITICS))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.replace("đ", "d").replace("Đ", "D").casefold()


def _edit_distance(a, b, cap=3):
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _near_surname(a, b):
    """Folded surnames a != b that are probably the same name misspelled: distance 1 for 4-6 letters, 2 from 7 letters.
    Names under 4 letters are never «near» (Le / Lee / Li are different people)."""
    n = min(len(a), len(b))
    if n < 4 or a == b:
        return False
    return _edit_distance(a, b) <= (1 if n <= 6 else 2)


# ----------------------------------------------------------------------------------------------------------------------
# recognizing in-text citations
# ----------------------------------------------------------------------------------------------------------------------
# the UPPERCASE letters up to Vietnamese (U+1EF9), taken one by one: the ranges «Ā-ſ» / «Ạ-Ỹ» alternate upper and lower
# case, so a range would also accept «ới» as a name start (found on the D essays, 2026-11-24: «… mới (2021)»)
_UP = "".join(ch for ch in map(chr, range(0x41, 0x1EFA)) if ch.isalpha() and ch.isupper())
# a name starts with an uppercase letter that does not continue another word («mới» never yields «ới»)
_NAME = r"(?<![^\W\d_])[" + _UP + r"](?:[^\W\d_]|['’\-" + "´¨`˜ˆˇ˘¸˙˚" + r"])*"
_NAME_RE = re.compile(_NAME)
_POSSESSIVE = re.compile(r"['’]s$")
# 1f: a year is not glued to a word or an identifier: «MWPotential2014», «RGPIN-2025-05734», «CLU-2023-1-05»,
# «CMSCSST-2025-A09» are not years
_YEAR_ITEM = re.compile(r"(?<![\w/\-])((?:19|20)\d{2})([a-z])?(?![\d/])(?!-\w)")
# the author part of one parenthetical piece ends at the first connector; only the capitalized words BEFORE it are
# candidate surnames ("Smith & Jones" -> Smith; "Nguyễn Văn A" -> Nguyễn, Văn, A; "see Smith" -> Smith)
_CONNECTOR = re.compile(r"\s*(?:,|&|\band\b|\bvà\b|\bet\s+al\b|\bcộng\s+sự\b)", re.IGNORECASE)
# a parenthesis holding at least one year: "(Smith, 2019; Tran & Le, 2020a)", "(Nguyễn Văn A, 2020)", "(Smith 2020)"
_PAREN = re.compile(r"\(([^()]{2,400}?)\)")
# surname prefixes (van Ham, van de Geer, de Boer, von Neumann): skipped when reading the surname, kept in the text.
# NOT «le», «la», «da», «du», «di»: those are also Vietnamese surnames once folded (Lê, Đà, Dư, …).
_PARTICLES = {"van", "von", "de", "der", "den", "del", "della", "ten", "ter", "vander"}
_PARTICLE = r"(?:(?:[Vv]an|[Vv]on|[Dd]e|[Dd]er|[Dd]en|[Dd]el|[Dd]ella|[Tt]en|[Tt]er|[Vv]ander)\s+)"
_PNAME = _PARTICLE + r"*" + _NAME                       # a name with its prefixes: «van de Geer»
# 1f: initials written BEFORE a surname in a citation («J. P. Brodie & J. Strader 2006», «E. Vasiliev & H. Baumgardt
# (2021)», «Y.-f. Fong»): allowed before a name in a narrative, dropped before the surnames are read
_INITIALS_BEFORE = r"(?:[" + _UP + r"]\.\s*(?:-?\s*[" + _UP + r"a-z]\.\s*)*)?"
_IPNAME = _INITIALS_BEFORE + _PNAME
_CIT_INITIALS = re.compile(r"(?<![\w.])[" + _UP + r"]\.(?:\s*-?\s*[" + _UP + r"a-z]\.)*(?=\s|,|;|&|$)")
# the author part of a narrative citation: names joined by spaces, commas, «and» / «&» / «và», or (organizations) by
# «of / for / the / on / in»: «Tran, Nguyen và Le», «Lee and Park», «Department of Energy», «van de Geer & Bühlmann»
_NARR_AUTH = (_IPNAME + r"(?:(?:\s+(?:of|for|the|on|in|and|&|và)\s+|,\s*(?:(?:and|&|và)\s+)?|\s+)" + _IPNAME + r"){0,6}")
# narrative: the author part (+ «et al.» / «và cộng sự») right before "(2020)" / "(2020a, p. 3)"
_NARR = re.compile(
    r"(" + _NARR_AUTH + r")"
    r"(?:,?\s+(?:et\s+al\.?|và\s+cộng\s+sự|cộng\s+sự))?"
    r",?\s*\(\s*(?P<year>(?:19|20)\d{2})(?P<letter>[a-z])?\s*(?:,[^()]{0,30})?\)")
# possessive narrative: «Deci and Ryan’s Self-Determination Theory (2000)» -> Deci & Ryan 2000: between the possessive
# and the year only 1-5 CAPITALIZED words (the name of the work). Not «Moran’s _I_ are both … Geary (1954)» nor
# «Laplace’s method, and Tierney and Kadane (1986)» (found on the old-dev papers, 2026-11-24).
_NARR_POSS = re.compile(
    r"(" + _NARR_AUTH + r")['’]s(?:\s+[" + _UP + r"][\w'’\-]*){1,5}\s*"
    r"\(\s*(?P<year>(?:19|20)\d{2})(?P<letter>[a-z])?\s*(?:,[^()]{0,30})?\)")
# numeric: [3], [3-5], [3–5], [3, 5-7], [1; 4]. Range dashes: - – — and the variants some PDF text layers give for a
# hyphen (U+00AD soft hyphen, U+2010, U+2011, U+2212)
_DASH = "-" + "".join(map(chr, (0x2013, 0x2014, 0x00AD, 0x2010, 0x2011, 0x2212)))
_NUM = re.compile(r"\[(\d{1,3}(?:\s*[" + _DASH + r",;]\s*\d{1,3})*)\]")
_RANGE_MAX = 50          # [3-500] is not a citation range


def _legal_pattern():
    from checker.citation_presence_check import LEGAL_DOC_PATTERN
    return LEGAL_DOC_PATTERN


def _expand_numbers(inner):
    """'3, 5-7' -> [3, 5, 6, 7]; '3–5' -> [3, 4, 5]. A «range» going down or longer than _RANGE_MAX -> its ends only."""
    nums = []
    for part in re.split(r"\s*[,;]\s*", inner.strip()):
        ends = [int(x) for x in re.split(r"\s*[" + _DASH + r"]\s*", part) if x]
        if len(ends) == 2 and 0 < ends[1] - ends[0] <= _RANGE_MAX:
            nums.extend(range(ends[0], ends[1] + 1))
        else:
            nums.extend(ends)
    return nums


# capitalized words that open a parenthesis or a sentence but are not author names: "(Since 2019)", "(Hình 2, 2020)",
# "(Nguồn: Tổng cục Thống kê, 2020)" -> Tổng; compared folded
_NOT_NAMES = {"a", "an", "the", "in", "on", "at", "of", "for", "to", "by", "from", "since", "until", "before", "after",
              "during", "between", "around", "about", "year", "years", "see", "also", "cf", "eg", "ie", "table",
              "figure", "fig", "chapter", "section", "appendix", "equation", "eq", "step", "phase", "version", "nam",
              "tu", "den", "trong", "sau", "truoc", "hinh", "bang", "chuong", "muc", "phu", "luc", "nguon", "theo",
              "xem", "giai", "doan", "ngay", "thang", "quy"}


def _names(text):
    """Capitalized words of `text` that may be author names, possessive dropped («Ryan’s» -> «Ryan»); a capitalized
    surname prefix («Van» of «Van Ham») is dropped when a name follows it."""
    out = [_POSSESSIVE.sub("", m.group()) for m in _NAME_RE.finditer(re.sub(r"[*_]", " ", text))]
    out = [w for w in out if fold(w).strip("'-") not in _NOT_NAMES]
    while len(out) > 1 and fold(out[0]) in _PARTICLES:
        out = out[1:]
    return out


# 1f: words that open a sentence or a clause before the authors («Notably, Lee …», «However, Goold …», «e.g., Brodie …»)
_LEAD_WORDS = {"notably", "similarly", "however", "moreover", "furthermore", "additionally", "also", "recently",
               "previously", "finally", "indeed", "specifically", "thus", "hence", "therefore", "conversely", "likewise",
               "meanwhile", "here", "following", "unlike", "like", "see", "e.g", "eg", "cf", "i.e", "ie", "as", "according",
               "with", "while", "whereas", "then", "first", "second", "third", "both", "only", "even", "instead",
               "alternatively", "consequently", "importantly", "interestingly", "nevertheless", "nonetheless", "overall",
               "together", "yet", "although", "because", "this", "these", "those", "our", "we", "it", "its", "their"}
_LINK_WORDS = {"of", "for", "the", "on", "in"}


def _author_tail(text):
    """The author list written right before the year (1f, BACKLOG 14): read backwards from the end of `text`, keeping
    names, initials, prefixes and connectors («,» «;» «&» «and» «và» «et al.» «cộng sự»; «of / for / the / on / in» inside
    a name), and stopping at a sentence word («Notably», «However», «e.g.»), a lowercase word, a number or a symbol, or an
    acronym followed by more names («MPs, R. Gratton et al.» -> «R. Gratton et al.»; «(WHO, 2019)» keeps WHO).
    -> (tail, its start in `text`); no name found -> (text, 0) (organizations such as «Bộ Giáo dục và Đào tạo»)."""
    t = re.sub(r"[*_]", " ", text)
    toks = list(re.finditer(r"[^\s,;&]+|[,;&]", t))
    start, names = None, 0
    i = len(toks) - 1
    while i >= 0:
        tok = toks[i].group()
        low = fold(tok).strip(".")
        if tok in ",;&" or low in _CONNECTOR_WORDS or low in ("al", "cong", "su", "cs") or low in _PARTICLES \
                or _CIT_INITIALS.fullmatch(tok) or re.fullmatch(r"[" + _UP + r"]\.", tok):
            start = toks[i].start()
        elif low in _LINK_WORDS and i > 0 and toks[i - 1].group()[:1].isupper():
            start = toks[i].start()
        elif re.fullmatch(r"[" + _UP + r"]{2,}s?|[" + _UP + r"][" + _UP + r"a-z]*[" + _UP + r"]s?", tok):    # an acronym
            if names:
                break
            start, names = toks[i].start(), 1
            break
        elif _NAME_RE.fullmatch(_POSSESSIVE.sub("", tok)) and fold(_POSSESSIVE.sub("", tok)).strip("'-") not in \
                _LEAD_WORDS | _NOT_NAMES:
            start, names = toks[i].start(), names + 1
        else:
            break
        i -= 1
    if not names or start is None:
        return text, 0
    while start < len(t) and (t[start] in " ,;&" or t[start:start + 4].lower() == "and "):
        start += 1                                     # no connector at the head of the tail
    return text[start:], start


def _candidates(author_part):
    """The candidate surnames of one author part, in order (only words before the first connector); initials are
    dropped first («J. P. Brodie & J. Strader» -> Brodie)."""
    return _names(_CONNECTOR.split(_CIT_INITIALS.sub(" ", re.sub(r"[*_]", " ", author_part)), maxsplit=1)[0])


_ETAL = re.compile(r"\bet\.?\s*al\b\.?|\bvà\s+cộng\s+sự\b|\bcộng\s+sự\b|\bvà\s+cs\b\.?", re.IGNORECASE)
_AUTHOR_SPLIT = re.compile(r"\s*(?:,|;|&|\band\b|\bvà\b)\s*")
_CONNECTOR_WORDS = {"and", "va", "et", "al"}


def cit_authors(author_text, first=None):
    """The authors written in one citation, from its author part («Jackson, Hough, et al.», «Chan and Eisenstat»,
    «Bộ Giáo dục và Đào tạo»). `first` = the folded surname the match starts from (words before it are dropped:
    «However, Smith» -> Smith). -> {"names": [folded surname per author], "etal": bool, "org": bool}.
    org = a lowercase word that is not a prefix or a connector («Department of Energy», «Bộ Giáo dục và Đào tạo»): one
    author, its count is not checked."""
    t = _CIT_INITIALS.sub(" ", re.sub(r"[*_]", " ", author_text or ""))
    etal = bool(_ETAL.search(t))
    t = _ETAL.sub(" ", t)
    # start at the matched surname (with its prefixes), else at the first name that is not a stop word
    start = None
    for m in re.finditer(_PNAME, t):
        last = _POSSESSIVE.sub("", m.group().split()[-1])
        if first is not None and fold(last) != first:
            continue
        if fold(last).strip("'-") in _NOT_NAMES:
            continue
        start = m.start()
        break
    if start is None:
        return {"names": [first] if first else [], "etal": etal, "org": False}
    t = _POSSESSIVE.sub("", t[start:].strip(" ,"))
    t = re.sub(r"['’]s\b", "", t)
    words = re.findall(r"[^\W\d_][\w'’\-]*", t)
    org = any(w[0].islower() and fold(w) not in _PARTICLES | _CONNECTOR_WORDS for w in words)
    if org:
        ns = _names(t)
        lead = first or (fold(ns[0]) if ns else None)
        return {"names": [lead] if lead else [], "etal": etal, "org": True}
    names = []
    for piece in _AUTHOR_SPLIT.split(t):
        ns = _names(piece)
        if ns:
            names.append(fold(ns[0]))
    return {"names": names, "etal": etal, "org": False}


_NOT_CITATION_PAREN = re.compile(r"[∗†‡]|corresponding author|(?:^|\s)>\s|\bdoi\b|\b10\.\d{4,}/|https?://",
                                 re.IGNORECASE)
# an identifier word right before a «year» («ID 2016», «PID 1269», «grant 2021»): a number, not a citation year. Case
# matters: all capitals («ID», «PID», «PI») or all lowercase («grant», «proposal»); a capitalized «Grant» is a surname
_ID_UPPER = {"ID", "PID", "PI", "NO", "NR", "ISBN", "ISSN", "OBSID"}
_ID_LOWER = {"id", "pid", "no", "nr", "grant", "project", "program", "programme", "proposal", "cycle", "version", "v",
             "release", "run", "arxiv"}


def _paren_items(inner):
    """The (candidates, year, letter, piece, author_text) items of one parenthesis; [] if it is not a citation
    parenthesis."""
    items = []
    # 1f: not a citation: a footnote inserted inside the parenthesis («(Gneiting, > ∗Corresponding author. … 2011)»),
    # a DOI («(doi: 10.54499/…/ 2025)»)
    if _NOT_CITATION_PAREN.search(inner):
        return []
    for piece in inner.split(";"):
        years = list(_YEAR_ITEM.finditer(piece))
        if not years:
            continue
        before = re.findall(r"[^\W\d_]+", piece[:years[0].start()])
        if before and (before[-1] in _ID_UPPER or before[-1] in _ID_LOWER):   # «(Cycle 1 GO proposal, ID 2016, …)»
            continue
        authors = _author_tail(piece[:years[0].start()])[0]       # 1f: only the authors right before the year
        cands = _candidates(authors)
        if not cands:
            continue
        # "(Smith, 2019, 2020b)" -> two citations of Smith; "(Schelling, 1969, 1971a,b)" -> three (1969, 1971a, 1971b);
        # "(Richards, 1997, Duddle, 2009)" (a comma where a ";" belongs) -> Richards 1997 AND Duddle 2009 (owner decision
        # 2026-11-24: the wrong separator is a PRESENTATION error, reported by CITE-INTEXT-FORMAT-01, not a matching one);
        # "(Smith, 2019, p. 2020)" -> one (other text after the years)
        pos = years[0].start()
        while True:
            run, used = _year_run(piece[pos:])
            for year, letter in run:
                items.append((cands, year, letter, piece.strip(), authors))
            pos += used
            nxt = _YEAR_ITEM.search(piece, pos)
            if not nxt:
                break
            between = piece[pos:nxt.start()]
            more = _candidates(_author_tail(between.strip(" ,"))[0])
            if not more or re.search(r"\d", between):
                break
            cands, authors, pos = more, _author_tail(between.strip(" ,"))[0], nxt.start()
    return items


_YEAR_TOKEN = re.compile(r"\s*,?\s*(?:(?<![\w/\-])((?:19|20)\d{2})([a-z])?(?![\d/a-z])(?!-\w)|([a-z])(?![\w.]))")


def _year_run(s):
    """The years written one after the other at the start of `s` -> ([(year, letter)], characters used):
    '1969, 1971a,b, 2006' -> [('1969', ''), ('1971', 'a'), ('1971', 'b'), ('2006', '')]; '2019, p. 23' -> [('2019', '')].
    A lone letter continues the year before it («1971a,b» = 1971a and 1971b)."""
    out, pos, year = [], 0, None
    while True:
        m = _YEAR_TOKEN.match(s, pos)
        if not m or (m.group(3) and year is None):
            break
        if m.group(1):
            year = m.group(1)
            out.append((year, m.group(2) or ""))
        else:
            out.append((year, m.group(3)))
        pos = m.end()
    return out, pos


def recognize(text):
    """Every in-text citation of `text` in reading order -> list of dicts:
        {"start", "end": the marker's span in `text`, "marker": the marker as written,
         "kind": "author_year" | "number" | "legal",
         "cands": [surname, ...] (author_year), "year", "letter", "item": the cited piece as written,
         "number": int (number)}.
    `text` should already have its whitespace runs collapsed to single spaces (see `_collapse`)."""
    out, taken = [], []

    def free(s, e):
        return not any(s < te and ts < e for ts, te in taken)

    for m in _PAREN.finditer(text):
        items = _paren_items(m.group(1))
        if items:
            taken.append((m.start(), m.end()))
            for cands, year, letter, piece, authors in items:
                out.append({"start": m.start(), "end": m.end(), "marker": m.group(), "kind": "author_year",
                            "cands": cands, "year": year, "letter": letter, "item": piece, "authors": authors})
    # possessive narratives first («Deci and Ryan’s … (2000)»), then plain narratives
    for pattern in (_NARR_POSS, _NARR):
        for m in pattern.finditer(text):
            if not free(m.start("year"), m.end()):
                continue
            kept = [w for w in _NAME_RE.finditer(m.group(1))
                    if fold(_POSSESSIVE.sub("", w.group())).strip("'-") not in _NOT_NAMES]
            while len(kept) > 1 and fold(kept[0].group()) in _PARTICLES:      # «Van Ham» -> Ham (the prefix stays in the text)
                kept = kept[1:]
            if not kept:
                continue
            start = m.start(1) + kept[0].start()      # «Theo Nguyễn Văn Bình (2020)» -> «Nguyễn Văn Bình (2020)»
            pre = re.search(_PARTICLE + r"+$", text[m.start(1):start])     # keep a prefix in the text: «van de Geer (2016)»
            if pre:
                start -= len(pre.group())
            # 1f: only the authors right before the year: «Notably, Lee, Miguel and Wolfram (2020)» -> «Lee, Miguel and
            # Wolfram (2020)», «Following Deci and Ryan’s …» -> «Deci and Ryan’s …»
            tail, off = _author_tail(text[start:m.end(1)])
            if tail.strip() and off:
                start += off
            taken.append((start, m.end()))
            # candidate FIRST-author surnames: only the names before the first connector («Tran, Nguyen và Le» -> Tran;
            # «Following Deci and Ryan» -> Following, Deci), as in a parenthesis; the co-authors go to `authors`
            cands = _candidates(text[start:m.end(1)]) or [_POSSESSIVE.sub("", kept[0].group())]
            # several years in the parenthesis: «Schelling (1969, 1971a,b, 2006)» -> four citations
            run = _year_run(text[m.start("year"):m.end() - 1])[0] or [(m.group("year"), m.group("letter") or "")]
            for year, letter in run:
                out.append({"start": start, "end": m.end(), "marker": text[start:m.end()], "kind": "author_year",
                            "cands": cands, "year": year, "letter": letter, "item": text[start:m.end()],
                            # the author part: up to the year's «(» (with «et al.»); a possessive: the names only
                            "authors": (text[start:m.end(1)] if pattern is _NARR_POSS
                                        else text[start:m.start("year")].rsplit("(", 1)[0])})
    for m in _NUM.finditer(text):
        for n in _expand_numbers(m.group(1)):
            out.append({"start": m.start(), "end": m.end(), "marker": m.group(), "kind": "number", "number": n,
                        "item": str(n)})
    for m in _legal_pattern().finditer(text):
        out.append({"start": m.start(), "end": m.end(), "marker": m.group(), "kind": "legal", "item": m.group()})
    out.sort(key=lambda c: (c["start"], c["end"]))
    return out


# ----------------------------------------------------------------------------------------------------------------------
# reference-list entries
# ----------------------------------------------------------------------------------------------------------------------
_ENTRY_LEAD = re.compile(r"^[\s\-\*_#>•–]*(?:\[\d{1,4}\]|\d{1,4}(?:[.):]|(?=[\s\*_])))?[\s\*_]*")
_PRINTED_NUMBER = re.compile(r"^[\s\-\*_#>]*\[?(\d{1,4})[\].\s\*_:)]")
_YEAR4 = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


def entry_printed_number(entry):
    """The number printed in front of an entry: the extractor's id "[n]", else the leading "[n]" / "n." / "**n**"."""
    cid = str(entry.get("id") or "")
    if cid.startswith("[") and cid.strip("[]").isdigit():
        return int(cid.strip("[]"))
    m = _PRINTED_NUMBER.match(entry.get("raw") or "")
    return int(m.group(1)) if m else None


# 1f: an entry written «Given-name Surname» (NeurIPS / ICLR / ACL style: «Morgane Austern and Wenda Zhou. Title. Venue,
# 2025.»): 2-4 capitalized words (middle initials allowed) up to «,» / «and» / «&» / «.», no «Surname, I.» start, and NO
# year right after the authors (APA «Nguyễn Văn Bình. (2020)» is not this style)
_GIVEN_FIRST_AUTHOR = re.compile(
    r"^((?:[" + _UP + r"][\w'’\-]*\.?\s+){1,3}" + _PARTICLE + r"*[" + _UP + r"][\w'’\-]+)(?=\s*(?:,|\band\b|&|\.))")
_URLISH = re.compile(r"https?://\S+|doi:\s*\S+|\b10\.\d{4,}/\S+|arXiv:\s*\S+|\b\d{4}\.\d{4,5}\b", re.IGNORECASE)


def given_first_shape(entry):
    """Is the entry written «Given-name Surname» first, with its year not right after the author list?"""
    s = re.sub(r"[*_]", " ", _ENTRY_LEAD.sub("", entry.get("raw") or "", count=1)).strip()
    if re.match(r"^[^,]{1,40},\s*[" + _UP + r"]\.", s) or re.match(r"^[" + _UP + r"]\.", s):    # «Surname, I.» / «I. Surname»
        return False
    if not _GIVEN_FIRST_AUTHOR.match(s):
        return False
    e = _AUTHORS_END.search(s)
    head = s[:e.end() + 12] if e else s[:80]
    return not re.search(r"\(\s*(?:19|20)\d{2}|(?<!\d)(?:19|20)\d{2}[a-z]?[.,:)]", head)


def entry_key(entry, given_first=False):
    """-> ("legal", number) | (folded surname, year, letter) | None for one reference entry (a dict with "raw", optionally
    "year" from citation_extractor). Surname: IEEE «P. Lewis» -> Lewis, else the first capitalized word after the list
    marker (as compliance_checks_v1._entry_key did). Year: the first 4-digit year of the text, else the
    extractor's year. `given_first` (1f, decided for the whole list by _Index): a «Given-name Surname» entry -> surname =
    the LAST word of its first author, year = the LAST year of the entry outside URLs / DOIs / arXiv ids (the year is at
    the end in that style)."""
    raw = entry.get("raw") or ""
    legal = _legal_pattern().search(raw)
    if legal:
        return ("legal", legal.group())
    s = _ENTRY_LEAD.sub("", raw, count=1)
    if given_first:
        clean = re.sub(r"[*_]", " ", s).strip()
        g = _GIVEN_FIRST_AUTHOR.match(clean)
        years = list(_YEAR4.finditer(_URLISH.sub(" ", clean)))
        if g and years:
            year = years[-1].group()
            lm = re.search(r"(?<!\d)" + year + r"([a-z]?)(?![\d])", _URLISH.sub(" ", clean)[years[-1].start():])
            return (fold(g.group(1).split()[-1]), year, lm.group(1) if lm else "")
    m = re.match(r"^(?:[" + _UP + r"]\.[\s-]*)+" + _PARTICLE + r"*(" + _NAME + r")", s)
    if m:
        name = m.group(1)
    else:
        names = [w.group() for w in _NAME_RE.finditer(re.sub(r"[*_]", " ", s))]
        while len(names) > 1 and fold(names[0]) in _PARTICLES:          # «Van Ham, J.» -> Ham («van Ham» already is)
            names = names[1:]
        name = names[0] if names else None
    # the FIRST year written in the entry (after the authors in APA / Harvard / ACM styles); the extractor's `year` field
    # only when the text has none. Found on the old dev arXiv papers (2026-11-24): the field can be wrong for an entry
    # the splitter merged with the next one («Han, J., Kamber, M., & Pei, J. 2011, …» -> year 2017).
    y = _YEAR4.search(s)
    year = y.group() if y else str(entry.get("year") or "")
    if not re.fullmatch(r"(?:19|20)\d{2}", year):
        year = ""
    if not name or not year:
        return None
    lm = re.search(r"(?<!\d)" + year + r"([a-z]?)(?![\d])", s)      # the letter right after the FIRST occurrence of the year
    letter = lm.group(1) if lm and not re.match(r"[a-z]", s[lm.end():lm.end() + 1] or " ") else ""
    return (fold(name), year, letter)


# an initial: «J.», «J.-F.», «J.C.C.», «O'G.» (Anderson, B. R. O'G.), a lone capital
# 1f: also «Y.-f.» (a lowercase letter after the hyphen): one initial, not an author
_INITIAL = re.compile(r"(?:[" + _UP + r"](?:['’][" + _UP + r"])?\.(?:-?[" + _UP + r"a-z]\.)*-?)+|[" + _UP + r"]")
_NAME_SUFFIX = {"jr", "sr", "ii", "iii", "iv"}
_AUTHORS_END = re.compile(r"[“\"«]|(?<=[^\W\d_]{2})\.\s")          # a title quote, or a period after a full word


_ABBR = re.compile(r"[\[(]([A-Z][A-Z0-9&\-]{1,9})[\])]")


def entry_abbreviations(entry):
    """Abbreviations written in brackets / parentheses in an entry's author part (before its first year), folded:
    «Intergovernmental Panel on Climate Change (IPCC). (2019)» -> {'ipcc'}; «International Telecommunication Union
    [ITU]. (2024)» -> {'itu'}. Only all-capital words of 2-10 characters."""
    s = re.sub(r"[*_]", " ", _ENTRY_LEAD.sub("", entry.get("raw") or "", count=1))
    y = _YEAR4.search(s)
    return {fold(m.group(1)) for m in _ABBR.finditer(s[:y.start()] if y else s)}


_ACRONYM_SKIP = {"of", "the", "for", "on", "and", "va", "cua", "&"}


def entry_acronym(entry):
    """The initials of an ORGANIZATION author's name (no initials in its author part), folded: «World Health
    Organization. (2019)» -> 'who'; «United Nations Framework Convention on Climate Change» -> 'unfccc'. «of / the / for
    / on / and / và / của» are skipped (owner rule 2026-11-25). None for a person author or a one-word name."""
    s = re.sub(r"[*_]", " ", _ENTRY_LEAD.sub("", entry.get("raw") or "", count=1))
    y = _YEAR4.search(s)
    seg = s[:y.start()] if y else s
    e = _AUTHORS_END.search(seg)
    seg = re.sub(r"[\[(][^\])]*[\])]", " ", seg[:e.start()] if e else seg)        # drop «(IPCC)» / «[ITU]»
    if re.search(r"(?<![^\W\d_])[" + _UP + r"]\.", seg) or "," in seg:              # initials or «Surname, …»: a person
        return None
    words = [w for w in re.findall(r"[^\W\d_][\w'’\-]*", seg) if fold(w) not in _ACRONYM_SKIP]
    if len(words) < 2 or not words[0][0].isupper():
        return None
    return fold("".join(w[0] for w in words))


def _fold_words(s):
    """folded, words only, single spaces: «_Global Competitiveness Report_ 2020-2021» -> 'global competitiveness report
    2020 2021'"""
    return " ".join(re.findall(r"[a-z0-9]+", fold(re.sub(r"[*_]", " ", s or ""))))


def _title_text(entry):
    """The folded words of an entry AFTER its first year (title, venue, …), where a document's title is written."""
    s = entry.get("raw") or ""
    y = _YEAR4.search(s)
    return _fold_words(s[y.start():]) if y else ""


def entry_authors(entry, given_first=False):
    """The author list of one entry, from its text before the first year (or a title quote / a period after a full
    word). -> {"surnames": set of folded name words, "order": [set of folded name words of the k-th author],
    "count": int | None, "etal": bool}.
      - with initials («Chan, J. C. C., and E. Eisenstat», «Marsman, M., van den Bergh, D., & Haslbeck, J. M. B.»): one
        author per run of name words between initials / separators;
      - without initials: an organization (a lowercase word that is not a prefix or a connector: «Bộ Giáo dục và Đào
        tạo», «Department of Finance and Administration») -> count None (not checked); else one author per «,» / «;» /
        «&» / «and» / «và» piece («Nguyễn Văn Bình» = 1);
      - «et al.» in the list («Orlando, S., Miceli, M., et al. 2025») -> etal, the count is a lower bound;
      - given_first (1f, a «Given-name Surname» list): one author per «,» / «and» / «&» piece of the text before the first
        «. » after a full word («John Y. Campbell and Samuel B. Thompson. Title» = 2; middle initials don't split)."""
    s = re.sub(r"[*_]", " ", _ENTRY_LEAD.sub("", entry.get("raw") or "", count=1))
    if given_first:
        e = _AUTHORS_END.search(s)
        seg = _ETAL.sub(" ", s[:e.start()] if e else s)
        pieces = [p for p in _AUTHOR_SPLIT.split(seg) if _names(p)]
        order = [{fold(w) for w in _names(p)} for p in pieces]
        return {"surnames": set().union(*order) if order else set(), "order": order, "count": len(pieces) or None,
                "etal": bool(_ETAL.search(s[:e.start()] if e else s))}
    y = _YEAR4.search(s)
    seg = s[:y.start()] if y else s
    e = _AUTHORS_END.search(seg)
    seg = seg[:e.start()] if e else seg
    etal = bool(_ETAL.search(seg))
    seg = _ETAL.sub(" ", seg)
    if re.search(r"(?<![^\W\d_])[" + _UP + r"]\.", seg):
        runs, cur, groups, prev_initial = [], [], 0, False
        for tok in re.findall(r"[^\s,;&()\[\]]+|[,;&]", seg):
            initial = bool(_INITIAL.fullmatch(tok))
            groups += initial and not prev_initial            # «A. J.» = one group; «A. J., G. E.» = two
            prev_initial = initial
            if initial or tok in ",;&" or fold(tok.strip(".")) in _CONNECTOR_WORDS | _NAME_SUFFIX or \
                    not (tok[0].isupper() or fold(tok) in _PARTICLES):
                if cur:
                    runs.append(cur)
                cur = []
            else:
                cur.append(tok.strip("."))
        if cur:
            runs.append(cur)
        runs = [r for r in runs if any(fold(w) not in _PARTICLES for w in r)]
        order = [{fold(w) for w in r if fold(w) not in _PARTICLES} for r in runs]
        # authors = name runs, or initial groups when some co-authors are written with initials only («McMichael, A. J.,
        # G. E., & S. R. D.» = 3 authors; found in the D essays, 2026-11-24)
        return {"surnames": set().union(*order) if order else set(), "order": order,
                "count": max(len(runs), groups) or None, "etal": etal}
    words = re.findall(r"[^\W\d_][\w'’\-]*", seg)
    surnames = {fold(w) for w in words if w[0].isupper() and fold(w) not in _PARTICLES}
    if any(w[0].islower() and fold(w) not in _PARTICLES | _CONNECTOR_WORDS for w in words):
        return {"surnames": surnames, "order": [], "count": None, "etal": etal}
    pieces = [p for p in _AUTHOR_SPLIT.split(seg) if _names(p)]
    order = [{fold(w) for w in _names(p)} for p in pieces]
    return {"surnames": surnames, "order": order, "count": len(pieces) or None, "etal": etal}


# ----------------------------------------------------------------------------------------------------------------------
# matching
# ----------------------------------------------------------------------------------------------------------------------
class _Index:
    def __init__(self, entries):
        self.n = len(entries)
        # 1f: a «Given-name Surname» list (NeurIPS / ICLR / ACL): decided for the whole list (>= 3 entries, >= half of
        # them in that shape); only the entries in that shape are read that way
        shapes = [given_first_shape(e) for e in entries]
        self.given_first = sum(shapes) >= max(3, 0.5 * len(entries))
        self.gf = [self.given_first and sh for sh in shapes]
        self.keys = [entry_key(e, given_first=g) for e, g in zip(entries, self.gf)]
        printed = [entry_printed_number(e) for e in entries]
        self.numbered = any(p is not None for p in printed)
        self.by_number = {}
        for i, p in enumerate(printed):
            if p is not None:
                self.by_number.setdefault(p, i)
        self.printed = printed
        self.max_number = max([p for p in printed if p is not None] + [self.n])
        self.by_surname = {}
        for i, k in enumerate(self.keys):
            if k and k[0] != "legal":
                self.by_surname.setdefault(k[0], []).append(i)
        self.legal = {k[1]: i for i, k in enumerate(self.keys) if k and k[0] == "legal"}
        self.authors = [entry_authors(e, given_first=g) for e, g in zip(entries, self.gf)]
        # an organization author with its abbreviation in brackets is also found under the abbreviation:
        # «International Telecommunication Union [ITU]. (2024)» <- «(ITU, 2024)»; the full name still works
        for i, e in enumerate(entries):
            if self.keys[i] and self.keys[i][0] != "legal":
                for abbr in entry_abbreviations(e):
                    if i not in self.by_surname.setdefault(abbr, []):
                        self.by_surname[abbr].append(i)
        # 1e: an organization author (no initials in its author part) is also found under the initials of its name, used
        # only for an ALL-CAPITAL citation: «World Health Organization. (2019)» <- «(WHO, 2019)» (owner 2026-11-25)
        self.by_acronym = {}
        for i, e in enumerate(entries):
            if self.keys[i] and self.keys[i][0] != "legal":
                acr = entry_acronym(e)
                if acr:
                    self.by_acronym.setdefault(acr, []).append(i)
        self.titles = [_title_text(e) for e in entries]

    def lookup(self, cand):
        """Entries whose first-author surname (or bracketed abbreviation) is `cand`; an all-capital `cand` («WHO») also
        finds organizations by the initials of their name."""
        f = fold(cand)
        out = list(self.by_surname.get(f, []))
        if len(cand) >= 2 and cand.isupper():
            out += [i for i in self.by_acronym.get(f, []) if i not in out]
        return out

    def fits(self, i, ca):
        """Do the citation's authors `ca` (cit_authors) fit entry i? (owner rules 2026-11-24)
          - «et al.» -> the entry has >= 3 authors (or is itself cut with «et al.»);
          - 1 author -> the entry has exactly 1; 2 authors -> exactly those 2; n >= 3 listed -> exactly those n;
          - every extra author written in the citation is the entry's author IN THE SAME POSITION («Jackson, Hough, et
            al.» = Hough second: «Jackson, J., Hough, M., Bradford, B., …», not «Jackson, J., Bradford, B., Hough, M.,
            …»); a position beyond an entry cut with «et al.» is not checked.
        An organization citation, or an entry whose author count is unknown, is not checked (fits)."""
        ea = self.authors[i]
        if ca["org"] or (ea["count"] is None and not ea["etal"]):
            return True
        for k, o in enumerate(ca["names"][1:], 1):
            if k < len(ea["order"]):
                if o not in ea["order"][k]:
                    return False
            elif not ea["etal"]:              # beyond the written list: unknown only if the entry is cut with «et al.»
                return False
        if ca["etal"]:
            return ea["etal"] or ea["count"] >= 3
        n = len(ca["names"]) or 1
        if ea["etal"]:
            return n >= 3
        return ea["count"] == n

    def number(self, n):
        if self.numbered:
            if n in self.by_number:
                return "matched", self.by_number[n], "number"
            if 1 <= n <= self.n and self.printed[n - 1] is None:     # this entry's printed number was lost in extraction
                return "matched", n - 1, "list_position"
        elif 1 <= n <= self.n:
            return "matched", n - 1, "list_position"
        if n > self.max_number or n < 1:
            return "mismatch", None, "number_out_of_range"
        return "mismatch", None, "no_entry_with_number"

    def author_year(self, cit):
        """-> (kind, entry_index, reason_code, candidates). `candidates` = the entries an ambiguous citation could be
        (never reported as uncited)."""
        year, letter = cit["year"], cit["letter"]
        folded = [fold(c) for c in cit["cands"]]
        # exact surname + year, then the letter rule, then the author rules (owner 2026-11-24)
        for cand, f in zip(cit["cands"], folded):
            same = [i for i in self.lookup(cand) if self.keys[i][1] == year]
            if not same:
                continue
            ca = cit_authors(cit.get("authors") or "", first=f)
            if letter:
                pool = [i for i in same if self.keys[i][2] == letter]
                reason = "exact"
                if not pool:
                    plain = [i for i in same if not self.keys[i][2]]
                    if not plain:
                        return "mismatch", same[0], "year_letter_differs", []
                    pool, reason = plain, "letter_not_in_list"
            else:
                pool, reason = same, None
            fit = [i for i in pool if self.fits(i, ca)]
            if not fit:
                if len(pool) == 1:
                    return "mismatch", pool[0], "authors_differ", []
                return "mismatch", pool[0], "ambiguous_same_author_year", list(pool)
            if len(fit) == 1:
                i = fit[0]
                return "matched", i, reason or ("letter_not_in_text" if self.keys[i][2] else "exact"), []
            if not letter and all(self.keys[i][2] for i in fit):
                return "mismatch", fit[0], "ambiguous_year_letter", list(fit)
            plain = [i for i in fit if not self.keys[i][2]]
            if not letter and len(plain) == 1:
                return "matched", plain[0], "exact", []
            return "mismatch", fit[0], "ambiguous_same_author_year", list(fit)
        # same surname, another year -> the closest year (entries the authors fit first)
        for cand, f in zip(cit["cands"], folded):
            same = self.lookup(cand)
            if same:
                ca = cit_authors(cit.get("authors") or "", first=f)
                best = min(same, key=lambda i: (not self.fits(i, ca), abs(int(self.keys[i][1]) - int(year)), i))
                return "mismatch", best, "year_differs", []
        # near surname, same year
        for f in folded:
            near = [i for s, idx in self.by_surname.items() if _near_surname(f, s) for i in idx
                    if self.keys[i][1] == year]
            if near:
                return "mismatch", min(near), "surname_differs", []
        # 1e: cited by the document's TITLE instead of its author («(Global Competitiveness Report, 2021)» for «Diễn đàn
        # Kinh tế Thế giới. (2021). Global Competitiveness Report 2020-2021»): the cited words (>= 2 words, >= 10
        # letters) are in the entry's title part and the year is in the entry (owner 2026-11-25)
        title = _fold_words(cit.get("authors") or "")
        # 1f: a person's name with a prefix («van der Vaart», «van Rijsbergen») is not a document title
        words = (cit.get("authors") or "").split()
        if words and all(fold(w) in _PARTICLES for w in words[:-1]) and len(words) <= 4:
            title = ""
        if len(title.split()) >= 2 and len(title.replace(" ", "")) >= 10:
            hits = [i for i, t in enumerate(self.titles) if t and f" {title} " in f" {t} "
                    and re.search(r"(?<!\d)" + year + r"(?!\d)", t)]
            if hits:
                return "mismatch", hits[0], "cited_by_title", hits[1:]
        return "missing_in_list", None, "not_in_list", []


# the human-readable `reason` of each code (owner wording 2026-11-24); `reason_code` keeps the code for the UI / i18n
_REASON_TEXT = {
    "exact": "khớp đúng",
    "letter_not_in_text": "khớp (bài không ghi chữ sau năm, danh mục chỉ có một mục)",
    "letter_not_in_list": "khớp (danh mục không ghi chữ sau năm)",
    "number": "khớp theo số in trong danh mục",
    "list_position": "khớp theo vị trí trong danh mục (danh mục không in số)",
    "legal_number": "khớp số hiệu văn bản",
    "year_differs": "trích sai: lệch năm, mục gần nhất {ei}",
    "surname_differs": "trích sai: lệch họ, mục gần nhất {ei}",
    "year_letter_differs": "trích sai: lệch chữ sau năm, mục gần nhất {ei}",
    "ambiguous_year_letter": "không rõ trỏ tới {letters}",
    "authors_differ": "trích sai: lệch tác giả, mục gần nhất {ei}",
    "ambiguous_same_author_year": "không rõ trỏ tới mục nào: các mục {cands} cùng tác giả đầu và năm",
    "number_out_of_range": "số vượt quá số mục của danh mục",
    "no_entry_with_number": "không có mục nào mang số này",
    "not_in_list": "không có trong danh mục",
    "cited_by_title": "trích bằng tên tài liệu thay vì tác giả, mục {ei}",
    "in_raw_list_unsplit": "có trong văn bản danh mục gốc, nhưng bộ tách không tách được thành mục riêng",
    "in_list_before_heading": "có trong danh mục, ở phần nằm trước tiêu đề danh mục (thứ tự cột khi trích PDF)",
    "in_other_reference_list": "có trong một danh mục khác của bài (ví dụ danh mục phụ lục)",
}


def reason_text(code, entry_index, index=None, cit=None, candidates=()):
    """`reason` for one classified citation, e.g. «trích sai: lệch năm, mục gần nhất 4», «không rõ trỏ tới 2020a hay
    2020b», «không rõ trỏ tới mục nào: các mục 3, 7 cùng tác giả đầu và năm». Entry indices are 0-based, as in the JSON."""
    letters = ""
    if code == "ambiguous_year_letter" and index is not None and cit is not None:
        lets = sorted({index.keys[i][2] for i in candidates if index.keys[i][2]})
        letters = " hay ".join(cit["year"] + x for x in lets)
    return _REASON_TEXT.get(code, code).format(ei=entry_index, letters=letters,
                                               cands=", ".join(str(i) for i in candidates))


def match(cit, index):
    """-> (kind, entry_index | None, reason_code, candidates) for one recognized citation; `candidates` = the entries an
    ambiguous citation could be (empty otherwise)."""
    if cit["kind"] == "number":
        return index.number(cit["number"]) + ([],)
    if cit["kind"] == "legal":
        i = index.legal.get(cit["item"])
        return ("matched", i, "legal_number", []) if i is not None else ("missing_in_list", None, "not_in_list", [])
    return index.author_year(cit)


# ----------------------------------------------------------------------------------------------------------------------
# the text to scan
# ----------------------------------------------------------------------------------------------------------------------
_PAGE_MARK = re.compile(r"<!--\s*Trang\s+(\d+)\s*-->")
_COMMENT = re.compile(r"<!--.*?-->")    # no re.S: exactly _clean_markdown_noise


def _clean_with_pages(md_text):
    """The text citation_extractor._clean_markdown_noise returns (NFC, no <mark>, no HTML comments), plus the page starts
    [(position in the cleaned text, page number)] read from pdf_to_md's «<!-- Trang N -->» markers before they are removed."""
    t = re.sub(r"<mark>|</mark>", "", unicodedata.normalize("NFC", md_text or ""))
    out, pages, last = [], [], 0
    pos = 0
    for m in _COMMENT.finditer(t):
        out.append(t[last:m.start()])
        pos += m.start() - last
        pm = _PAGE_MARK.fullmatch(m.group())
        if pm:
            pages.append((pos, int(pm.group(1))))
        last = m.end()
    out.append(t[last:])
    return "".join(out), pages


def _body_spans(cleaned):
    """[(start, end)] of `cleaned` to scan: everything except the reference section (the same heading and end point as
    citation_extractor.find_reference_section, so an appendix AFTER the list is still scanned). No reference heading ->
    the sections-based cut of citation_inbody_check.body_without_references is tried; nothing found -> the whole text."""
    from citation_extractor import REFERENCES_HEADER_PATTERN, find_reference_section
    m = REFERENCES_HEADER_PATTERN.search(cleaned)
    if m:
        end = m.end() + len(find_reference_section(cleaned))
        return [(0, m.start()), (end, len(cleaned))]
    return None


def _collapse(text):
    """-> (text with whitespace runs collapsed to one space, map: collapsed index -> original index)."""
    out, idx = [], []
    for m in re.finditer(r"\s+|\S+", text):
        if m.group()[0].isspace():
            out.append(" ")
            idx.append(m.start())
        else:
            out.append(m.group())
            idx.extend(range(m.start(), m.end()))
    return "".join(out), idx


def _page_at(pages, pos):
    page = None
    for p, n in pages:
        if p <= pos:
            page = n
        else:
            break
    return page


# ----------------------------------------------------------------------------------------------------------------------
# 1e: the fallback on the ORIGINAL reference-section text (owner 2026-11-25)
# ----------------------------------------------------------------------------------------------------------------------
_RAW_PARTICLES = r"(?:van|von|de|der|den|del|della|ten|ter|vander)"
# after a surname in first-author position: initials, «et al», «(», «)», «]», «&», «and», «Collaboration» or a year
_AUTHOR_POS = re.compile(r"[\s,]*(?:(?:[a-z]\.[\s-]*)+|et al|\(|\)|\]|&|and\b|(?:19|20)\d\d|collaboration\b)")


class _RawList:
    """The reference section's text before the splitter, folded (markdown * _ dropped), with a map back to the text."""

    def __init__(self, text):
        self.text = text or ""
        out, idx = [], []
        for i, ch in enumerate(self.text):
            if ch in "*_":
                continue
            f = fold(ch)
            out.append(f)
            idx.extend([i] * len(f))
        self.folded, self.idx = "".join(out), idx

    def find(self, surname, year, letter=""):
        """The same rule as the evidence column `reflist_hit` (round 1c): the folded surname in FIRST-author position
        (followed by initials / «et al» / «(» / «)» / «]» / «&» / «and» / «Collaboration» / a year, and not right after
        «,» «&» «and»), with its year (and letter) either within 120 characters after it, the closest occurrence; or, for
        economics-style lists, as a same-author continuation «. (1999):» in the same paragraph within 600 characters
        («Geweke, J. (1989): “…” … (1999): “…”», BACKLOG 12). -> (start, end) in `text`, or None."""
        y = year + letter
        ypat = re.compile(r"(?<!\d)" + re.escape(y) + (r"(?![a-z\d])" if letter else r"(?![\d])"))
        cont = re.compile(r"[.,]\s*\(\s*" + re.escape(y) + r"\s*\)\s*:")
        pat = re.compile(r"(?<![a-z./])" + re.escape(fold(surname)) + r"(?![a-z])")
        best = None
        for m in pat.finditer(self.folded):
            if not _AUTHOR_POS.match(self.folded, m.end()):
                continue
            if re.search(r"(?:[,&]|\band|\bva)\s*(?:" + _RAW_PARTICLES + r"\s+)*$", self.folded[max(0, m.start() - 12):m.start()]):
                continue
            hit = ypat.search(self.folded, m.end(), m.end() + 120)
            if not hit:
                para_end = self.folded.find("\n\n", m.end())
                c = cont.search(self.folded, m.end(), min(m.end() + 600, para_end if para_end != -1 else len(self.folded)))
                hit = c
            if hit and (best is None or hit.start() - m.end() < best[1].start() - best[0].end()):
                best = (m, hit)
        if best is None:
            return None
        return self.idx[best[0].start()], self.idx[min(best[1].end(), len(self.idx)) - 1] + 1

    def snippet(self, span):
        lo = max(0, span[0] - 40)
        return re.sub(r"\s+", " ", self.text[lo:lo + 200]).strip()


def _container(entries, raw_list, span):
    """The parsed entry that holds the raw-list hit (an entry the splitter merged it into, or one it cut the head off:
    «Gallant, E. Ghysels, and G. Tauchen (2003)» for «Chernov, M., A. R. Gallant, …»), or None. The whole hit (surname
    … year) is looked for first, then its last 40 characters."""
    whole = _fold_words(raw_list.text[span[0]:span[1]])
    tail = _fold_words(raw_list.text[max(span[0], span[1] - 40):span[1]])
    for piece in (whole, tail):
        if len(piece) < 10:
            continue
        for i, e in enumerate(entries):
            if piece in _fold_words(e.get("raw") or ""):
                return i
    return None


# ----------------------------------------------------------------------------------------------------------------------
# the analysis
# ----------------------------------------------------------------------------------------------------------------------
def analyze_text(body, entries, *, pages=None, sentences=True, raw_list=None, extra_entries=None):
    """The core, on a body text that has NO reference list in it. -> {"citations": [...], "cited": [bool per entry],
    "sentence_of": [str | None per entry], "uncited": [entry_index], "counts": {...}, "ignored_numbers": [marker]}.
    Numeric markers in a list WITHOUT printed numbers count only when every number in them is 1..N (a «[137]» in a
    pasted log is not a citation; CITE-DUTY-01's old rule); in a numbered list every numeric marker counts.
    `raw_list` = the reference section's text before the splitter (1e): an author-year citation about to be flagged
    `missing_in_list` or `year_differs` is looked up there first (`_RawList.find`); found -> kind `matched_raw`
    (reason_code `in_raw_list_unsplit`, `raw_snippet`): not a citation error, its entry is the parsed entry holding the
    hit (or none), never uncited; the cited flag stays False (there is no entry of its own)."""
    from citation_extractor import _extract_sentence_around
    flat, idx = _collapse(body)
    index = _Index(entries)
    recognized = recognize(flat)
    # whole numeric markers to ignore (unnumbered list, a number outside 1..N)
    by_marker = {}
    for c in recognized:
        if c["kind"] == "number":
            by_marker.setdefault((c["start"], c["end"]), []).append(c["number"])
    bad = {k for k, nums in by_marker.items() if not index.numbered and not all(1 <= x <= index.n for x in nums)}
    # a marker with a 0 is never a citation (numbering starts at 1): «[0, 1]» is an interval, «[0]» an index (found on
    # the old dev arXiv papers, 2026-11-24)
    bad |= {k for k, nums in by_marker.items() if 0 in nums}
    # 1f: a crystal direction / Miller index «[110]», «[111]», «[100]» beyond the list (3 digits of 0 / 1)
    bad |= {k for k, nums in by_marker.items()
            if all(n > index.max_number and re.fullmatch(r"1[01]{2}", str(n)) for n in nums)}     # 100 101 110 111
    citations, cited, sentence_of, ignored = [], [False] * len(entries), [None] * len(entries), []
    raw = _RawList(raw_list) if raw_list else None
    extra = _Index(extra_entries) if extra_entries else None
    for c in recognized:
        if c["kind"] == "number" and (c["start"], c["end"]) in bad:
            if not ignored or ignored[-1] != c["marker"]:
                ignored.append(c["marker"])
            continue
        kind, ei, reason, cands = match(c, index)
        snippet = None
        # 1f: the extra reference regions (entries before the heading, other lists): an exact match there is a source
        # that IS listed, outside the main list -> matched_raw (not an error), with the entry's text as the snippet
        if extra is not None and c["kind"] == "author_year" and (kind == "missing_in_list" or reason == "year_differs"):
            k2, e2, _r2, _c2 = extra.author_year(c)
            if k2 == "matched":
                tag = extra_entries[e2]["_tag"]
                snippet = re.sub(r"\s+", " ", extra_entries[e2]["raw"])[:200]
                kind, ei, cands = "matched_raw", None, []
                reason = "in_list_before_heading" if tag == "before_heading" else "in_other_reference_list"
        if raw is not None and c["kind"] == "author_year" and (kind == "missing_in_list" or reason == "year_differs"):
            for cand in c["cands"]:
                span = raw.find(cand, c["year"], c["letter"])
                if span:
                    snippet = raw.snippet(span)
                    holder = _container(entries, raw, span)
                    kind, ei, reason, cands = "matched_raw", holder, "in_raw_list_unsplit", [holder] if holder is not None else []
                    break
        o_start = idx[c["start"]] if c["start"] < len(idx) else len(body)
        o_end = (idx[c["end"] - 1] + 1) if c["end"] - 1 < len(idx) else len(body)
        sent = _extract_sentence_around(body, o_start, o_end) if sentences else None
        item = {"text": c["marker"], "item": c["item"], "page": _page_at(pages or [], o_start), "sentence": sent,
                "kind": kind, "entry_index": ei, "reason": reason_text(reason, ei, index, c, cands), "reason_code": reason,
                "candidates": list(cands), "style": c["kind"], "raw_snippet": snippet}
        citations.append(item)
        if kind == "matched":
            if not cited[ei]:
                sentence_of[ei] = sent
            cited[ei] = True
    # uncited = never cited at all: an entry that is the near entry of a mismatch («(Brown, 2018)» for Brown 2019) IS
    # cited, wrongly — it is reported once, on that mismatch, not a second time as uncited. Its cited flag stays False
    # (no exact match, so no citing sentence for the semantic part).
    # The candidates of an ambiguous citation (same first author and year, «(Smith, 2020)» for 2020a / 2020b) are not
    # uncited either (owner rule 2026-11-24).
    near = {c["entry_index"] for c in citations if c["kind"] == "mismatch" and c["entry_index"] is not None}
    near |= {i for c in citations for i in c["candidates"]}
    uncited = [i for i, f in enumerate(cited) if not f and i not in near]
    counts = {k: sum(1 for c in citations if c["kind"] == k)
              for k in ("matched", "mismatch", "missing_in_list", "matched_raw")}
    counts.update(citations=len(citations), entries=len(entries), cited_entries=sum(cited), uncited=len(uncited))
    return {"citations": citations, "cited": cited, "sentence_of": sentence_of, "uncited": uncited, "counts": counts,
            "ignored_numbers": ignored}


def analyze(md_text, entries, raw_fallback=True):
    """The main flow: `md_text` = the PDF's Markdown (ctx.md_text, with «<!-- Trang N -->» page markers) or any text;
    `entries` = the reference list (dicts with "raw", optionally "id" / "year"). The reference section is cut out
    (`_body_spans`); without a reference heading the sections-based cut is used, and without either the whole text.
    raw_fallback (1e): look up would-be `missing_in_list` / `year_differs` citations in the reference section's text
    before the splitter (only when the section was found by its heading)."""
    cleaned, pages = _clean_with_pages(md_text)
    spans = _body_spans(cleaned)
    if spans is None:
        from citation_inbody_check import body_without_references
        body = body_without_references(cleaned)
        if body != cleaned:          # the cut changes positions; pages can't be mapped -> none
            pages = []
        return analyze_text(body, entries, pages=pages)
    (a0, a1), (b0, b1) = spans
    # 1f: the other reference regions — the entries just BEFORE the heading (two-column page read out of order) and every
    # further reference list (a supplement) — are cut out of the body too (their lines are never in-text citations) and
    # are matched against as extra lists (matched_raw); the main list `entries` is unchanged
    extras = _extra_reference_regions(cleaned, a1, b0)
    merged = []
    for s, e in sorted([(a1, b0)] + [(s, e) for s, e, _tag in extras]):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    kept, prev = [], 0
    for s, e in merged:
        kept.append((prev, s))
        prev = e
    kept.append((prev, len(cleaned)))
    gap = "\n\n"
    parts, body_pages, out = [], [], 0
    for ks, ke in kept:
        if parts:
            out += len(gap)
        body_pages += [(out + p - ks, n) for p, n in pages if ks <= p < ke]
        before = [n for p, n in pages if p < ks]
        if before and not any(p == ks for p, _ in pages):
            body_pages.append((out, before[-1]))        # the page in effect where this kept part starts
        parts.append(cleaned[ks:ke])
        out += ke - ks
    body = gap.join(parts)
    body_pages = sorted(set(body_pages))
    raw_text = cleaned[a1:b0] + "".join(gap + cleaned[s:e] for s, e, _t in extras)
    extra_entries = [dict(raw=p, _tag=tag) for s, e, tag in extras for p in _entry_paragraphs(cleaned[s:e])]
    return analyze_text(body, entries, pages=body_pages, raw_list=raw_text if raw_fallback else None,
                        extra_entries=extra_entries)


_ENTRY_PARA = re.compile(r"^\s*(?:-\s+)?(?:\[\d{1,4}\]\s*|\d{1,4}\.\s+)?(?:[" + _UP + r"][\w'’\-´¨]+,\s+(?:[" + _UP + r"]\.|"
                         r"[" + _UP + r"][a-z]+)|(?:[" + _UP + r"]\.\s*)+[" + _UP + r"][\w'’\-]+|(?:[" + _UP + r"][\w'’\-]+\s+)"
                         r"{1,3}[" + _UP + r"][\w'’\-]+(?:,|\s+and\b))")


def _entry_paragraphs(text):
    """The paragraphs of a reference region that look like entries (a name start and a year)."""
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)
            if _ENTRY_PARA.match(p) and _YEAR4.search(p)]


def _extra_reference_regions(cleaned, a1, b0):
    """[(start, end, tag)] of the reference text outside the main section [a1, b0):
      - «before_heading»: the run of entry paragraphs (>= 3, page numbers / blank lines allowed between) right before a
        reference heading — PDF text read out of column order puts part of the list there (owner case 2611.06190);
      - «other_list»: every further reference heading's section (a supplement's list, 2611.10383) and the run before it."""
    from citation_extractor import REFERENCES_HEADER_PATTERN, find_reference_section
    regions = []
    for h in REFERENCES_HEADER_PATTERN.finditer(cleaned):
        if h.start() != a1 and not (a1 <= h.start() < b0):
            end = h.start() + len(h.group()) + len(find_reference_section(cleaned[h.start():]))
            regions.append((h.start(), end, "other_list"))
        # the entry paragraphs just before this heading
        start, n_entries, pos = h.start(), 0, h.start()
        paras = list(re.finditer(r"[^\n]+(?:\n(?!\s*\n)[^\n]*)*", cleaned[:h.start()]))
        for m in reversed(paras):
            p = m.group()
            if _ENTRY_PARA.match(p) and _YEAR4.search(p):
                n_entries += 1
                start = m.start()
            elif re.fullmatch(r"\s*\d{1,4}\s*", p) or not p.strip():
                continue                                    # a page number between the entries
            else:
                break
        if n_entries >= 3:
            regions.append((start, h.start(), "before_heading" if h.start() == a1 else "other_list"))
    return [(s, e, t) for s, e, t in regions if e > s and not (s >= a1 and e <= b0)]


def json_block(analysis):
    """The `in_text` block of the unified JSON: {citations: [{text, page, sentence, kind, entry_index, reason, reason_code,
    item, style}], uncited: [entry_index], counts}. entry_index = the 0-based index in `citations[]` of the JSON (for a
    mismatch: the near entry, or null); `item` = the cited piece ("Smith, 2019", or the number of a range)."""
    return {"citations": [dict(c) for c in analysis["citations"]], "uncited": list(analysis["uncited"]),
            "counts": dict(analysis["counts"])}


def empty_block():
    return {"citations": [], "uncited": [], "counts": {"matched": 0, "mismatch": 0, "missing_in_list": 0, "matched_raw": 0,
                                                      "citations": 0, "entries": 0, "cited_entries": 0, "uncited": 0}}
