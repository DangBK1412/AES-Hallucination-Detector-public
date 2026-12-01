# 2026-11-24 — 3F round 1: one in-text citation matcher, and the in-text ↔ reference-list check

Branch `feature/in-text-check` (from tag `v2-candidate-1`, 585d95e). Type: BUG FIX (matching) + NEW FEATURE (`in_text`
block). Basis: `docs/changes/IN_TEXT_CITATION_inventory.md` (branch `docs/in-text-inventory`), sections C2–C5.
No network call; every run below was offline (`tests/net_guard`). Verdicts, S̄ and `config_hash` of the demo are unchanged.

## What changed

**One recognizer and one matcher**, `checker/in_text_citations.py`. Before, the citing sentence
(`citation_extractor.find_context_sentence`) and the cited flag / CITE-DUTY-01 (`citation_inbody_check`,
`compliance_checks_v1`) had separate patterns and separate mappings (inventory C2). Now all of these call `analyze()`:

| user | before | now |
|---|---|---|
| cited flag `citations[i].in_body`, `overview.in_body_rate` | `in_body_citation_flags`: CITE-DUTY-01's keys, `[n]` = list **position** | `analyze()["cited"]` |
| citing sentence `citations[i].context_sentence` (→ semantic part c) | `find_context_sentence`: `[n]` = **printed** number, first-author surname + year | `analyze()["sentence_of"]` = the sentence of the first citation matched to the entry |
| new `in_text` block (unified JSON) | — | `json_block(analyze())` |
| CITE-DUTY-01 / xref (with a rubric linking `trich_dan`) | `_citation_keys` / `_entry_key` | `analyze_text()` on the same PDF-span text as before |

Callers changed: `checker/one_step_check.citation_results` (+ `in_text_analysis`, memoized in `ctx`),
`checker/unified_run.run_unified` (the `in_text` block, built at step 2), `app.py` `/scan` (LAB),
`citation_inbody_check.in_body_citation_flags` / `annotate_in_body` (optional `analysis=`),
`compliance_checks_v1.check_intext_citation_and_xref` (xref only; the presence count is unchanged).
`find_context_sentence` is no longer called by the main flow or `/scan`; it is kept unchanged (its own tests still use it).
`_citation_keys`, `_entry_key` and `_NAME_TOKEN` were removed from `compliance_checks_v1` (no other user).

### The four matching fixes (task A)
1. **Accent folding.** Surnames are compared after NFKD + dropping combining marks + `đ→d` + casefold: «Trần» = «Tran»,
   «Müller» = «Muller», «Đặng» = «Dang».
2. **Year letters kept.** 2020a ≠ 2020b. A citation without a letter matches a lettered entry only if it is the only
   entry with that surname and year (`letter_not_in_text`); the reverse also matches (`letter_not_in_list`). A
   citation without a letter that fits 2020a **and** 2020b is a `mismatch` (`ambiguous_year_letter`).
3. **Ranges.** `[3-5]`, `[3–5]`, `[3, 5-7]` count every number. A «range» going down or longer than 50 counts its ends
   only. Range dashes: `- – —` and U+00AD / U+2010 / U+2011 / U+2212 (some PDF text layers give these for a hyphen).
4. **One mapping.** `[n]` → the entry whose **printed** number is n (id `[n]`, or a leading `[n]` / `n.`); list position
   only when the list has no printed numbers, or for an entry whose printed number was lost. Author–year → (folded
   surname, year, letter). The flag and the sentence are the same mapping: on every fixture, an entry is cited if and only
   if it has a citing sentence.

### Classification (task B)
| kind | when | `entry_index` | `reason_code` |
|---|---|---|---|
| `matched` | exactly one entry | that entry | `exact`, `letter_not_in_text`, `letter_not_in_list`, `number`, `list_position`, `legal_number` |
| `mismatch` | a near entry, but no exact match | the near entry, or `null` for numbers | `year_differs` (same surname, closest year), `surname_differs` (edit distance 1 for 4–6 letters, 2 from 7; never under 4 letters; same year), `year_letter_differs`, `ambiguous_year_letter`, `authors_differ`, `ambiguous_same_author_year` (round 1c; replaces `duplicate_entries`), `number_out_of_range`, `no_entry_with_number` |
| `missing_in_list` | nothing near | `null` | `not_in_list` |

`reason` is the readable text of the code (owner wording, 2026-11-24): «trích sai: lệch năm, mục gần nhất 4», «trích sai:
lệch họ, mục gần nhất 1», «không rõ trỏ tới 2020a hay 2020b», «không có trong danh mục», … (`in_text_citations.
_REASON_TEXT`). `reason_code` keeps the code, for the UI (round 2, both languages).

`uncited` = entries no citation points to. An entry that is only the near entry of a mismatch («(Brown, 2018)» for
Brown 2019) is **not** uncited (it is reported once, on the mismatch), but its cited flag stays `false` (only an exact
match is «cited», so it gets no citing sentence). CITE-DUTY-01's direction B uses the same rule.

Numeric markers: in a list with printed numbers every `[n]` counts (a number beyond the list → `mismatch`); in a list
without printed numbers a marker counts only if all its numbers are 1..N (CITE-DUTY-01's old rule: a «[137]» in a pasted
log is not a citation). A marker with a 0 is never a citation («[0, 1]» is an interval).

**Recognizer.** Parenthetical: any `( … )` whose `;`-separated pieces have a year with capitalized words before it
(«(Nguyễn Văn A, 2020)», «(Smith 2020)», «(Smith, 2019, 2020)», «(Nguồn: Tổng cục Thống kê, 2020)»; a comma where a «;»
belongs, «(Richards, 1997, Duddle, 2009)», reads both sources); the candidate
surnames are the capitalized words before the first connector (`,`, `&`, `and`, `và`, `et al`, `cộng sự`), and each
is tried in order. A fixed list of capitalized non-names is skipped («Since», «Hình», «Bảng», «Table», «Theo», «Nguồn»…).
Narrative: up to 4 capitalized words (or a comma list «Tran, Nguyen và Le») + optional «et al.» / «và cộng sự» / «& Name»
before «(2020)». A name starts with an uppercase letter that does not continue a word (so «mới (2021)» is not «ới
(2021)»); a possessive is dropped («Ryan’s» → Ryan). Legal numbers: `LEGAL_DOC_PATTERN` as before.

**Entry key.** Surname: the IEEE «P. Lewis» form, else the first capitalized word after the list marker. Year: the
first 4-digit year of the entry text, else the extractor's `year` field (the field is wrong for some entries the splitter
merged, e.g. «Han, J., Kamber, M., & Pei, J. 2011, …» → 2017).

**Text scanned.** `ctx.md_text` cleaned like `_clean_markdown_noise`, minus the reference section (same heading and end
point as `find_reference_section`, so an appendix after the list is scanned, as the old flag did). Pages come from
pdf_to_md's `<!-- Trang N -->` markers.

### JSON
New top-level key `in_text`, between `citations` and `content` (`tests/unified_schema.py` updated; no old key changed):
```
in_text = {citations: [{text, item, page, sentence, kind, entry_index, reason, reason_code, style}], uncited: [entry_index],
           counts: {matched, mismatch, missing_in_list, citations, entries, cited_entries, uncited}}
```
`text` = the marker as written («[3-5]», «(Tran & Le, 2021; Nguyen, 2020)»); `item` = the cited piece («Nguyen, 2020»,
or «4» for a range); `style` = `author_year` / `number` / `legal`; `entry_index` is 0-based in `citations[]`.
Fields beyond the spec: `item`, `reason_code`, `style`, and the extra `counts` keys.

## Measurement (task C): `tests/fixtures/in_text/` (self-authored, built by `tests/build_in_text_fixtures.py`)

Four short essays (reportlab, Times New Roman; the answer key is `ANSWERS` in the builder and `answers.json`):
`apa_en`, `apa_vi` (author–year), `numeric_en`, `numeric_vi` (numbered; the numbering of `numeric_vi` skips 4, so position ≠
printed number). Seeded: not in the list (3), wrong year (2), misspelled surname (2), number beyond the list (2), a gap
number (1), 2020a / 2020b, a lone 2015a cited as 2015, an ambiguous «(Smith, 2020)», `[3-5]`, `[10–11]`,
`[3, 5-7]`, accented surnames both ways, a Vietnamese full name, an organization author, a legal number, uncited entries (4).

| | matched P / R | mismatch P / R | missing_in_list P / R | uncited P / R |
|---|---|---|---|---|
| matcher, true reference lists | 1.00 / 1.00 (36) | 1.00 / 1.00 (8) | 1.00 / 1.00 (3) | 1.00 / 1.00 (4) |
| end to end, lists from the parser | 1.00 / 0.94 (34 of 36) | 1.00 / 1.00 (8) | 0.60 / 1.00 (3 + 2 false) | 1.00 / 1.00 (4) |

Target «no false `missing_in_list` on correct citations»: met by the matcher (0). End to end there are **2**, both caused
by the reference parser, not the matcher: in `apa_en`, `parse_references_from_sections` merges «Okafor, C. (2016). …» and
the next entry «Lee, D., & Park, S. (2022). …» into one entry (`parse_references` on the same text splits them), so
«Lee and Park (2022)» and «(Lee & Park, 2022)» find no entry. Not fixed (the splitter is frozen for 3A-7 round 3): BACKLOG
item 12, with `tests/test_backlog_reflist_bullets.py` and the fixtures `tests/fixtures/backlog/*.md` (also «- O'Neil, C.» →
«Neil, C.», and an entry lost after «- Lee, D., & Park, S. …»). The test asserts exactly these two.

Caveat: the fixtures were written together with the matcher, so 1.00 is an upper bound, not an estimate on real essays.

## Before / after

**Demo** (`tests/fixtures/demo_essay.pdf`): the 10 citing sentences and the 10 cited flags are identical to the tag's
(compared string by string), so the semantic inputs are unchanged. `in_text`: 10 matched, 0 mismatch, 0 missing, 0
uncited; «100% of the sources are cited» before and after. S̄ 65, the 10 statuses and `config_hash` are checked by
`tests/test_end_to_end.py` / `tests/test_config.py` / `tests/test_thesis_constants.py` (see the test run).

**All 73 tracked fixture PDFs with a reference list** (seeded, golden theses, boundary, formula, semantic, demo;
`tests/fixtures/in_text/` excluded), tag vs this branch:

| | before | after |
|---|---|---|
| entries cited (`in_body`) | 777 / 798 (97.4%) | 782 / 798 (98.0%) |
| entries that lost the flag | — | 0 |
| entries with a citing sentence changed | — | 211, all «none → a sentence»: entries already flagged cited but with no sentence (the 2 legal entries and the «Department of Finance and Administration» entry of every seeded essay, …); no existing sentence changed |

The 5 newly cited entries: `golden_thesis_2026-09-23` Smith 2010 («(Nguồn: Smith, 2010)» in a figure caption);
`golden_thesis_2026-09-24` Tran, Nguyen & Le 2019 («Tran, Nguyen và Le (2019)»); `seeded/cite_group_comma_separated`
Richards 1997, Duddle 2009 and Simon et al. 2009 (the parenthesis «(Richards, 1997, Duddle, 2009; Simon, Smith & West,
2009)» used to be unreadable as a whole). On these 73 fixtures every in-text citation is `matched`. The other 19 tracked
fixtures have no usable reference list (`seeded/no_reference_list`, `seeded/reflist_unparsable`, the 17 `semantic/*`
essays); their 70 in-text citations are all `missing_in_list`, as expected.

Effect on scores outside the demo: an entry that gains a citing sentence gets its semantic part computed when its
lookup record has an abstract, so its S(r) can change. Offline (no abstract) nothing changes.

**CITE-DUTY-01** (`run_all` on 76 fixtures, tag vs branch), changes only on xref:
- `golden_thesis_2026-09-24`: FAIL → **PASS** (Tran, Nguyen & Le 2019 now cited).
- `golden_thesis_2026-09-23`: FAIL → FAIL, uncited 3 → 2 (Smith 2010 now cited; the 2 legal entries are uncited in both
  versions, not investigated).
- `seeded/cite_group_comma_separated`: FAIL → **PASS** (owner decision: both sources are read). Its seeded expectation
  is updated, with the reason, in `tests/build_seeded_fixtures.py` (`CITE-DUTY-01/xref: đạt`); the wrong separator is
  still reported on its own by CITE-INTEXT-FORMAT-01 (`không đạt`, unchanged; that rule does not use the matcher).
- `seeded/reflist_unparsable`: same verdict and counts; the evidence now names the citation as written with the reason,
  e.g. «Tran (2016) (không có mục nào gần)», instead of the key `('tran', '2016')`.
- The xref evidence for a non-matched citation now gives its kind: «… : (Brown, 2018) (lệch năm với mục: Brown, T.
  (2019) …)». The message counts («N nguồn được trích trong bài») = distinct matched entries + distinct unmatched
  citations.

## Owner decisions (resolved 2026-11-24)
1. **«(Richards, 1997, Duddle, 2009)»**: both sources are read; the seeded expectation is updated (see above).
   CITE-INTEXT-FORMAT-01 keeps reporting the separator as a presentation error, separately from matching.
2. **An entry cited only with an error** (wrong year / misspelled surname): `in_body` stays `false`; `reason` = «trích
   sai: <lệch năm / lệch họ>, mục gần nhất <entry_index>».
3. **«(Smith, 2020)» with 2020a and 2020b listed**: `mismatch`, `reason` = «không rõ trỏ tới 2020a hay 2020b».
4. **The reference-splitter findings**: BACKLOG item 12 (not fixed now; the splitter is frozen for 3A-7 round 3).

## Release note
The in-text matching fixes find a citing sentence for **211 more entries** on the tracked sample files (entries that
were already counted as cited but had no sentence: legal documents, organization authors, «(Nguồn: …)» in captions, …)
and mark 5 more entries as cited. On real reports the per-source score can therefore change (its «Khớp câu trích» /
«Matches the citing sentence» part, weight 30%, is now computed for those entries when the lookup record has an
abstract), and so can S̄. **The verdict on each source (Đã xác minh / Bịa / Không tìm thấy / …) does not change**: the
citing sentence is only used for the semantic part (`verifier.verify_citation` step D), and a low semantic score adds a
note without lowering the verdict (3B-8 round 2 (f)). The demo is unchanged (S̄ 65, the same 10 statuses, the same
`config_hash`).

## Check on real data, offline (owner request 2026-11-24)
The split + match step only (no lookup, no AI), under `tests/net_guard` (0 blocked connections), on the 10 D essays
(`eval/compare/dataset/ai/D01–D10.pdf`, through pdf_to_md) and the 10 OLD-dev arXiv papers (`split.json` «dev» of
`archive/thesis-2026-11-10`; Markdown from the dev2 cache, the same Markdown as the v2 measurement). test2 was not used.
Output (gitignored): `eval_scratch/in_text_review/flags_for_review.csv`, holding every `mismatch` and `missing_in_list`
(79) plus 30 random `matched` (seed 20261124). Columns: `id, doc, page, sentence, citation_text, item, kind, reason,
reason_code, entry_index, nearest_entry_raw, label, note` (`label` and `note` are left empty). Also `summary.json` (per
paper).

| | citations | matched | mismatch | missing_in_list |
|---|---|---|---|---|
| D (10 essays, all author–year) | 134 | 116 | 0 | 18 |
| old dev (10 papers; 5 numbered, 5 author–year) | 871 | 810 | 41 | 20 |
| total | 1 005 | 926 | 41 | 38 |

`mismatch` by reason: `duplicate_entries` 24, `year_differs` 17. Found while checking the file before handing it over,
and fixed (each with a test in `test_recognizer_edges`):
- a lowercase Vietnamese letter was taken as a name start («… mới (2021)» → «ới (2021)»): 2 false `missing_in_list` in D04;
- `[0]` / `[0, 1]` (intervals) were read as citation numbers: 4 false `mismatch` in 2 arXiv papers;
- the entry year came from the extractor's field, which is wrong for merged entries: 3 false `year_differs` in 2610.35181.

Not changed then, left for the owner's review: most `duplicate_entries` are two entries with the same first author and
year told apart by the second author («Jackson, Hough, et al. (2012)» / «Jackson, Bradford, et al.»). Done in round 1c
below.

## Round 1c: author rules (owner review of `flags_for_review`, 2026-11-24)
The owner proposed labels for 64 of the 109 rows (`eval_scratch/in_text_review/flags_for_review_de_xuat.csv`, column
`nguoi_gan`). Matcher changes (the splitter is not touched):

| rule | what | test |
|---|---|---|
| 2a | the extra authors written in a citation pick the entry, **by position**: «Jackson, Hough, et al. (2012)» = Hough second → «Jackson, J., Hough, M., Bradford, B., …», not «Jackson, J., Bradford, B., Hough, M., …» (both lists hold both names) | `test_rule_a_extra_authors_pick_the_entry` |
| 2b | «et al.» matches only an entry with ≥ 3 authors; a 1-author citation only a 1-author entry; a 2-author citation only an entry with exactly those 2; a single candidate that fails → `mismatch` `authors_differ` («trích sai: lệch tác giả, mục gần nhất N»). Not checked for an organization, or an entry whose author count can't be read | `test_rule_b_author_counts`, `test_entry_author_counts` |
| 2c | still ambiguous after these rules → `mismatch` `ambiguous_same_author_year` («không rõ trỏ tới mục nào: các mục 3, 7 cùng tác giả đầu và năm»), new field `candidates`; the candidates are not `uncited`. Replaces `duplicate_entries` | `test_rule_c_still_ambiguous` |
| 2d | read correctly: «Deci and Ryan’s Self-Determination Theory (2000)» (1–5 capitalized words between the possessive and the year, so «Moran’s _I_ are …» and «Laplace’s method, …» are not taken), «Department of Energy (2022)» (of / for / the / on / in inside a name), surname prefixes van / van de / de / von (also capitalized, also in the entry key: «Van Ham, J.» → Ham) | `test_rule_d_reading` |

How the authors are read. Citation: the author part is split at «,» «;» «&» «and» «và», «et al.» / «và cộng sự» noted;
a lowercase word that is not a prefix or a connector means an organization (not checked). Entry: the text before the first
year (or a title quote / a period after a full word); with initials, one author per run of name words, or per group of
initials when some co-authors have initials only («McMichael, A. J., G. E., & S. R. D.» = 3, found in D08); «O'G.» and
«Jr.» are part of a name; without initials, an organization is not counted, else one author per «,» / «&» / «and» / «và»
piece («Nguyễn Văn Bình» = 1). The first-author candidates of a narrative stop at the first connector («Tran, Nguyen và Le»
→ Tran), as in a parenthesis.

**Tracked fixtures and demo:** unchanged by round 1c (73 fixtures with a reference list: 782 / 798 entries cited, 0
citing sentences changed vs round 1b); the demo's 10 citing sentences and flags are still identical to the tag's.
On real reports the release note above still holds: entries matched in round 1c that weren't before («Jackson, Hough, et
al.» → its own entry, …) gain a citing sentence; an entry cited only as «Chan (2026)» loses it (`authors_differ`).

**Evidence for the 45 rows without a label** (task 1, no label added): columns `reflist_hit` (co / khong),
`reflist_snippet` (≤ 200 characters from 40 before the hit) and `reflist_searched` (what was searched) in
`flags_for_review_de_xuat.csv`. Search: the citation's first-author surname (accent-folded, case-insensitive, with its
van / de prefix if written; then the bare surname) in first-author position (followed by initials, «et al», «(», «)»,
«]», «&», «and», «Collaboration» or a year; not right after «,» «&» «and») and its year (with its letter) within 120
characters, in the reference section's text BEFORE the splitter (the same Markdown the check used). 28 «co», 17 «khong».
IT019: «Schelling T.C. (1971a)» found; 1971b in the snippet column.

**Rerun on D + old dev** (offline, 0 blocked connections), by `reason_code` (before = round 1b, after = round 1c):

| | D before → after | old dev before → after | total before → after |
|---|---|---|---|
| matched | 116 → 117 | 810 → 820 | 926 → 937 |
| `not_in_list` | 18 → 16 | 20 → 21 | 38 → 37 |
| `year_differs` | 0 → 0 | 17 → 17 | 17 → 17 |
| `duplicate_entries` | 0 → 0 | 24 → 0 | 24 → 0 |
| `ambiguous_same_author_year` | — | 0 → 7 | 0 → 7 |
| `authors_differ` | 0 → 1 | 0 → 6 | 0 → 7 |

Per citation (round 1b → 1c): 17 mismatch → matched (Jackson ×7, Chan & Eisenstat ×4, Chan & Grant, Epskamp ×2,
Marsman ×2, Zhang, Wang & Gu), 2 missing → matched (Deci & Ryan, Department of Energy), 7 matched → `authors_differ`
(«Chan (2026)» ×6 against the only Chan 2026 entry «Chan, Yu, and Zhang»; D04 «Nguyễn & Lê, 2021» against «Nguyễn, Q.
(2021)», one author), 1 matched → missing («Chernov, Gallant, Ghysels, and Tauchen (2003)»: the splitter cut the entry to
«Gallant, E. Ghysels, and G. Tauchen (2003)»; round 1b matched it only through the second name), 2 `year_differs` with
another nearest entry («Chan, 2023» → the 1-author Chan 2017). Found and fixed while checking this rerun: initials-only
co-authors (3 false `authors_differ` in D08), «O'G.» read as a name (1 in D10), and a possessive pattern too wide (lost
«Geary (1954)» and «Tierney and Kadane (1986)»); each has a test.

**The 64 labeled rows** (`eval_scratch/in_text_review/recheck_labeled.csv`, one line per row: old and new kind / reason /
entry, `flag_now`):
- 36 labeled «dung»: 29 were `matched` and are still matched to the same entry; 7 («Zhang et al. (2026)», two Zhang 2026
  entries with 3 authors each) keep their flag, now `ambiguous_same_author_year`.
- 28 labeled «sai»: 19 lose their flag, matched to the entry the label names; 1 («Chan (2026)», IT098, wrongly matched
  before) becomes `authors_differ`; 8 keep their flag, all caused by the splitter: Geweke 1999 / Creal 2017 ×5
  (BACKLOG 12, economics style) and «van Ham» / «van Bork» / «van de Geer» ×3 (the splitter merged those entries into
  the entry before them: «Tyler, T. R. (2006) … van Bork, R., …», «Taylor H. (1984) …»; BACKLOG 12, added after the owner's review together
  with the cut head of the Chernov entry, whose `missing_in_list` the owner accepted).

## Round 1d: abbreviations, multi-year citations, precision by the labels (owner 2026-11-25)
**Matcher changes** (the splitter is not touched), each with a test:
- An organization entry with its abbreviation in brackets / parentheses in its author part («International
  Telecommunication Union [ITU]. (2024)», «Intergovernmental Panel on Climate Change (IPCC). (2019)», «UN Framework
  Convention on Climate Change (UNFCCC). (2015)») is also found under the abbreviation: «(ITU, 2024)», «IPCC (2019)»,
  «(UNFCCC, 2015)»; the full name still matches (`entry_abbreviations`; all-capital words of 2-10 characters before the
  entry's first year) — `test_organization_abbreviations`.
- Several years after one author are separate citations, in a parenthesis and in a narrative: «(Schelling, 1969,
  1971a,b)» = 1969, 1971a, 1971b; «Schelling (1969, 1971a,b, 2006)» = four; «(Schelling, 1969, p. 488)» = one
  (`_year_run`) — `test_multi_year_citations`.

**Labels:** `eval_scratch/in_text_review/flags_for_review_nhan_du.csv`, 109 rows: 51 «dung», 56 «sai», 2 «khong_ro»
(IT005, IT016; left out). **All 109 labels were proposed by Claude** (column `nguoi_gan`: 64 «đề xuất», 45 «đề xuất từ
cột bằng chứng») **and are awaiting the owner's review.** A label says whether the row's output in the file (round 1b) is
right. Cause of a wrong output = the note's prefix «bộ ghép» / «bộ tách»; the 7 notes without one: the three «van …»
rows → splitter (checked in round 1c: those entries are merged into the one before), Deci & Ryan, Department of Energy,
«Chan (2026)» → matcher, IT019 (Schelling) → matcher + splitter before (years not split; 1971a / 1971b not in the parsed
list), splitter only after.

**After** = the latest matcher (round 1c + 1d) on the same 107 rows. A row whose output is unchanged keeps its label;
the 26 rows whose output changed were judged one by one against the label's note (`eval_scratch/in_text_review/
judgements_after.json`, **also by Claude, awaiting review**): all 26 now give the result the note asks for (e.g. IT021
«Jackson, Hough, et al. (2012)» → entry 22 «Jackson, J., Hough, M., …»; IT003 «(ITU, 2024)» → entry 2; IT098 «Chan
(2026)» → `authors_differ`).

Precision = right outputs / outputs of that kind, on the labeled rows (107; khong_ro excluded). `ambiguous` =
`duplicate_entries` (before) / `ambiguous_same_author_year` + `ambiguous_year_letter`; `mismatch` = the other mismatch
reasons (`year_differs`, …). Wrong outputs by cause:

| | before (round 1b) | wrong: matcher / splitter | after (1c + 1d) | wrong: matcher / splitter |
|---|---|---|---|---|
| mismatch | 2 / 17 = 0.12 | 0 / 14 (+1 both) | 2 / 17 = 0.12 | 0 / 15 |
| missing_in_list | 13 / 36 = 0.36 | 6 / 17 | 13 / 30 = 0.43 | 0 / 17 |
| ambiguous | 7 / 24 = 0.29 | 17 / 0 | 7 / 7 = 1.00 | 0 / 0 |
| authors_differ | — | — | 1 / 1 = 1.00 | 0 / 0 |
| **all flags** | **22 / 77 = 0.29** | 23 / 31 (+1 both) | **23 / 55 = 0.42** | 0 / 32 |
| matched | 29 / 30 = 0.97 | 1 / 0 | 52 / 52 = 1.00 | 0 / 0 |

Reading the table:
- After 1c + 1d every remaining wrong flag on the labeled rows is a splitter error (BACKLOG 12: merged / cut / lost
  entries, Geweke / Creal, «van …», Orlando 2022, Borsboom 2021, Schelling 1971a / 1971b, …). The matcher's own errors
  on these rows went from 24 (23 flags + 1 matched) to 0.
- The rows are not a random sample of all citations: they are every flag of round 1b plus 30 random `matched`; the
  «after» `matched` row also holds the 23 rows that were wrong flags and are now matched. So the precisions describe
  these rows, not a rate over the whole D + old-dev set.
- **Flags that appear only after the fix are not labeled** (they were `matched` in round 1b, outside the 30-row
  sample): 10 — «Chan (2026)» ×5 more (the same case as IT098), D04 «Nguyễn & Lê, 2021» against «Nguyễn, Q. (2021)»
  (`authors_differ`), «Chernov, Gallant, Ghysels, and Tauchen (2003)» (`missing_in_list`, splitter, accepted), and three
  Schelling 1971a / 1971b citations created by the multi-year split (`year_differs`, splitter: entries lost).
- The two `khong_ro` rows can be resolved from the parsed lists: D08 has «World Health Organization. (2019)» (entry 13),
  cited as «(WHO, 2019)» with no bracketed abbreviation in the entry (not matched; not part of this change); D04 has
  an entry «Diễn đàn Kinh tế Thế giới. (2021). _Global Competitiveness Report 2020-2021_», cited by the report's title.

## Round 1e: initials of organizations, citations by title, the raw-list fallback (owner 2026-11-25)
**Labels added** to `flags_for_review_nhan_du.csv` (proposed by Claude, **reviewed by the owner** on 2026-11-25; column
`nguoi_gan` = «Claude (đề xuất, chủ dự án duyệt 2026-11-25)»; the file before the change is kept as
`flags_for_review_nhan_du.before_1e.csv`): IT016 «sai» (the entry «World Health Organization. (2019)» is in the list),
IT005 «sai» (the entry is in the list; should be a mismatch «cited by the document's title»); 10 new rows IT110-IT119 for
the flags that appeared in round 1d: «Chan (2026)» ×5 «dung», D04 «Nguyễn & Lê, 2021» «dung» (provisional), Chernov and
the 3 Schelling 1971a / 1971b citations «sai» (splitter). The file now has 119 rows (57 dung, 62 sai).

**Matcher changes** (the splitter is not touched), each with a test:
- An organization's abbreviation matches the initials of its full name, «of / the / for / on / and / và / của» skipped,
  also when the entry writes no abbreviation: «(WHO, 2019)» → «World Health Organization. (2019)»; only for an
  all-capital citation, so a person called «Who, A. B.» is not affected (`entry_acronym`, `_Index.lookup`) —
  `test_acronym_from_initials`.
- A citation by the document's title instead of its author → `mismatch`, reason_code `cited_by_title` («trích bằng tên
  tài liệu thay vì tác giả, mục N»): the cited words (≥ 2 words, ≥ 10 letters) appear after the entry's first year (its
  title part) and the year is the entry's — `test_cited_by_title`.
- **The raw-list fallback.** Before an author-year citation is flagged `missing_in_list` or `year_differs`, its
  first-author surname + year is looked up in the reference section's text BEFORE the splitter, with the rule of the
  evidence column `reflist_hit` (round 1c): the surname in first-author position, its year (and letter) within 120
  characters, the closest. One addition for the economics style (BACKLOG 12): the year as a same-author continuation
  «. (1999):» in the same paragraph within 600 characters. Found → kind **`matched_raw`**, reason_code
  `in_raw_list_unsplit` («có trong văn bản danh mục gốc, nhưng bộ tách không tách được thành mục riêng»), new field
  `raw_snippet` (200 characters); `entry_index` / `candidates` = the parsed entry holding the hit (the one the splitter
  merged it into, or whose head it cut), which is then not uncited; the cited flag stays false (no entry of its own); not
  counted as a citation error; `counts.matched_raw`. Not found → the flag stays. Only in the main flow (`analyze`; the
  section found by its heading); CITE-DUTY-01 has no raw-list text and is unchanged. `analyze(…, raw_fallback=False)`
  turns it off (used for the measurement) — `test_raw_list_fallback` (fixtures `van_prefix_entries.md`,
  `entry_head_cut_mixed_name_order.md`, `econ_same_author_years.md`).
- JSON: kind `matched_raw`, fields `raw_snippet` and `counts.matched_raw` (`tests/unified_schema.py`).

**4a. Precision on the labeled rows, before / after the fallback.** Same method as round 1d (`precision_rows_1e.json`;
the expected output of a row comes from its label: «dung» → keep the output, «sai» + matcher → the output the note asks
for, «sai» + splitter → `matched_raw`).

| the 107 rows of round 1d | 1d | 1e, fallback off | 1e, fallback on |
|---|---|---|---|
| mismatch | 2 / 17 = 0.12 | 2 / 17 = 0.12 | 2 / 2 = 1.00 |
| missing_in_list | 13 / 30 = 0.43 | 13 / 30 = 0.43 | 13 / 13 = 1.00 |
| ambiguous | 7 / 7 = 1.00 | 7 / 7 = 1.00 | 7 / 7 = 1.00 |
| authors_differ | 1 / 1 = 1.00 | 1 / 1 = 1.00 | 1 / 1 = 1.00 |
| **all flags** | **23 / 55 = 0.42** (32 wrong: splitter) | 23 / 55 = 0.42 | **23 / 23 = 1.00** |
| matched_raw | — | — | 32 / 32 = 1.00 |
| matched | 52 / 52 = 1.00 | 52 / 52 = 1.00 | 52 / 52 = 1.00 |

On all 119 labeled rows (+ IT005, IT016, IT110-IT119): all flags 29 / 67 = 0.43 (1d) → 30 / 66 = 0.45 (1e, fallback
off: IT005 → `cited_by_title`, IT016 → matched) → **30 / 30 = 1.00** (fallback on); matched_raw 36 / 36; matched 53 / 53.
The fallback turned 36 flags into `matched_raw`, all on rows labeled as splitter errors; it turned none of the 15 correct
flags of the «not in the list» kind (13 `missing_in_list`, 2 «Chan, 2023» `year_differs`) into `matched_raw`. Over every
citation of D + old dev (1 010): `not_in_list` 31 → 13, `year_differs` 20 → 2, `matched_raw` 0 → 36; nothing else
changes.

**These numbers are optimistic, for two reasons.** (1) These rows are the sample the rules were drawn from (rounds 1c-1e
were written against them). (2) For the splitter rows, the labels were themselves proposed from the evidence column
`reflist_hit`, which uses the same search as the fallback, so the fallback agrees with those labels largely by
construction. The new sample below is the check.

**4b. New sample: the OLD test half of dev2** (10 arXiv papers, `split.json` «test» of `archive/thesis-2026-11-10`; not
used before in this round; **not test2**), Markdown from the dev2 cache, offline (0 blocked connections):
`eval_scratch/in_text_review/flags_for_review_2.csv` (+ `summary_review_2.json`), labels empty. 1 109 citations: 1 104
matched, 5 flags (2 `missing_in_list`, 2 `number_out_of_range`, 1 `authors_differ`), **0 `matched_raw`**; rows: the 5
flags + 30 random matched (seed 20261125); no `matched_raw` to sample. Evidence columns as in round 1c. Limits of this
sample: 8 of the 10 papers cite by number; only 2 (2610.30431, 2610.33390) and one citation of 2610.35236 are author-year
(114 citations), so it says little about the author-year rules and nothing yet about the fallback. Seen while building
the file, NOT changed (this is the measurement sample): two grant numbers in parentheses read as citations
(«(Individual Discovery Grant RGPIN-2025-05734)», «(SEED-Project LIT-2022-11-131)»), and «Fong, Liu, and Meng (2022)» →
`authors_differ` against «Fong, Y.-f., T. Liu, and X. Meng (2022)» (most likely the initial «Y.-f.» read as a name).

## Tests
- New: `tests/test_in_text_citations.py` (each fix, the kinds, the recognizer edges, pages, the JSON block, CITE-DUTY-01
  on the shared matcher, the fixture measurement). New fixtures: `tests/fixtures/in_text/*.pdf` + `answers.json`, builder
  `tests/build_in_text_fixtures.py` (not added to the byte-for-byte gate `test_fixtures_match_builder`).
- New: `tests/test_backlog_reflist_bullets.py` + `tests/fixtures/backlog/*.md` (BACKLOG item 12; asserts the current
  wrong output of the splitter).
- Changed: `tests/unified_schema.py` (the `in_text` key and its item fields); `tests/build_seeded_fixtures.py`
  (`cite_group_comma_separated`: `CITE-DUTY-01/xref` → `đạt`, with the reason); `tests/run_all.py` now sets UTF-8 output
  for itself too (it already did for each test process), so a Vietnamese result line no longer stops the run on a cp1252
  console; README: the Python path of the project environment.

## After round 1e (owner 2026-11-25): an author-year sample, prepared, not run
- BACKLOG 13: the two errors seen on the old-test half (grant numbers read as citations; the initial «Y.-f.» counted as
  an author), to fix after the author-year sample is measured.
- The author-year sample (`flags_for_review_3.csv`) needs arXiv (the API to list candidate papers, then the PDFs), so
  nothing was queried or downloaded: another session measures arXiv until round 3 of 3A-7 is finished. The scripts are in
  `C:\Users\anhem\citation_eval_scripts\3F\` (outside the repo; README.txt): `sample3_select_download.py` (network, only
  with `--go`) and `sample3_run.py` (offline, `tests/net_guard`). Selection, deterministic for a given arXiv listing:
  seed 20261125; submission window 2026-11-01 .. 2026-11-20; econ / stat / q-bio / astro-ph by primary category; minus
  the 20 dev2 ids and the 10 test2 ids (test2: only `ids.txt`, through `git show`); each group shuffled with the seed;
  round-robin download; kept if author-year by a marker count that does not use the matcher under test (≥ 15 author-year
  markers, ≥ 70 % of all markers, reference heading found); 2 per group, then up to 10; every candidate logged. So the
  list of 10 papers exists only after the run. Checked offline: the style test classifies the 20 dev2 papers as their
  known style (6 author-year, 14 numeric); `sample3_run.py` on two local author-year papers gives the same results as
  round 1e (113 citations, 2 flags).
- **Run 2026-11-26** (owner: round 3 of 3A-7 finished, no other session on arXiv). `sample3_select_download.py --go`
  (stop on HTTP 429 / any HTTP error added before the run; none happened), then `sample3_run.py` (offline, 0 blocked
  connections). Candidates in the window after excluding dev2 / test2: econ 211, stat 175, q-bio 156, astro-ph 259.
  Tried / kept: econ 3 / 3, stat 9 / 3, q-bio 12 / 1 (the cap of 12 reached: q-bio is short by one), astro-ph 6 / 3.
  `sample3_ids.txt`: 2611.08031, 2611.10383, 2611.33187 (econ), 2611.04157, 2611.08113, 2611.08238 (stat), 2611.12472
  (q-bio), 2611.06648, 2611.06190, 2611.05496 (astro-ph). 1 075 citations, all author-year: 667 matched, 171
  matched_raw, 209 `not_in_list`, 22 `authors_differ`, 3 `cited_by_title`, 3 `ambiguous_same_author_year`.
  `flags_for_review_3.csv`: 287 rows (237 flags + 30 matched + 20 matched_raw), labels empty.
- **Owner review of the run (2026-11-26).** The 10 papers are kept as they are. Deviation: **q-bio has 1 paper**, below
  the minimum of 2 per group (the cap of 12 downloads was reached; 8 of the 11 rejected q-bio papers cite by number);
  the cap is NOT raised (also recorded in `sample3/selection_log.json`, keys `deviation`, `stop_rule`). **Stop rule
  added to `sample3_select_download.py` before the run:** an HTTP 429, or any other HTTP / network error, stops the
  whole run at once (exception `Stop`), saves `sample3_ids.txt` / `selection_log.json` so far with the reason, exit
  code 2; checked with a simulated 429 before the real run; not triggered during it. The contact e-mail is taken only
  from the environment, for the User-Agent; no file is read for it.

### Diagnosis of the author-year sample before labeling (2026-11-26; offline, no code change)
`C:\Users\anhem\citation_eval_scripts\3F\sample3_diagnose.py` → `eval_scratch/in_text_review/diagnosis_3.json` and
`flags_for_review_3b.csv` (the 287 rows of `flags_for_review_3.csv`, which is not touched, + `doc_hit`, `doc_hit_page`,
`doc_hit_in_ref_region`, `doc_hit_snippet`, `doc_hit_searched`, `paper_cause`).

| paper | heading (page) | region pages (chars) | entries | raw list chars | citations | matched | matched_raw | missing | mismatch | «Given Surname» entries | flags: doc_hit in region / elsewhere / none |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2611.08031 | yes (p22) | 22–25 (55159–63036 of 78995) | 35 | 7859 | 61 | 51 | 4 | 6 | 0 | 0 | 3 / 0 / 3 |
| 2611.10383 | yes (p35, 2 headings) | 35–39 (84119–91949 of 557662) | 73 | 7812 | 169 | 129 | 21 | 18 | cited_by_title 1 | 0 | 2 / 8 / 9 |
| 2611.33187 | yes (p24, 2 headings) | 24–28 (54129–61466 of 148800) | 42 | 7319 | 68 | 0 | 11 | 57 | 0 | 38 | 46 / 11 / 0 |
| 2611.04157 | yes (p36) | 36–43 (67542–75889 of 122834) | 52 | 8329 | 82 | 82 | 0 | 0 | 0 | 0 | — |
| 2611.08113 | yes (p11) | 11–13 (39380–49655 of 110449) | 43 | 10261 | 61 | 0 | 1 | 60 | 0 | 36 | 51 / 6 / 3 |
| 2611.08238 | yes (p26) | 26–33 (54237–69851 of 69851) | 24 | 15597 | 29 | 28 | 0 | 0 | ambiguous_same_author_year 1 | 0 | 1 / 0 / 0 |
| 2611.12472 | yes (p6) | 6–9 (19081–26350 of 26350) | 18 | 7251 | 37 | 37 | 0 | 0 | 0 | 8 (*) | — |
| 2611.06648 | yes (p12) | 12–13 (47734–54393 of 54393) | 61 | 6646 | 94 | 57 | 4 | 9 | authors_differ 22, ambiguous_same_author_year 2 | 0 | 30 / 2 / 1 |
| 2611.06190 | yes (p12) | 12–15 (78228–93679 of 118220) | 113 | 15433 | 256 | 128 | 75 | 51 | cited_by_title 2 | 0 | 6 / 44 / 3 |
| 2611.05496 | yes (p15) | 15–16 (87922–98339 of 98339) | 106 | 10399 | 218 | 155 | 55 | 8 | 0 | 0 | 5 / 2 / 1 |

(*) a false positive of the diagnostic test: «Byrska-Bishop M, Evani US, …» is Vancouver style (surname first), and all
37 citations of that paper are matched.

`doc_hit` (evidence for the labeler only, not in the system): the citation's first-author surname and year within 300
characters of each other anywhere in the extracted text, the citing sentence itself excluded; a hit inside the
reference region preferred. Of the 237 flags: 144 hit inside the reference region, 73 hit elsewhere, 20 no hit.

**Causes per paper** (column `paper_cause`):
- **2611.33187, 2611.08113 — the entries are written «Given-name Surname»** (machine-learning conference style:
  «Morgane Austern and Wenda Zhou. Title. Venue, 2025.»; 38 of 42 and 36 of 43 entries). The region is found and the
  entries are split correctly (42, 43), but the matcher's entry key takes the first capital word, i.e. the GIVEN name
  (`morgane`, `hillel`, `jurgen`, …), while the citations use the surname; the raw-list fallback misses them too (no
  initials after the surname; the year at the end of the entry, > 120 characters away). So it is a matcher error (the
  entry key) — not the region, not the PDF text, not a misread citation. Five examples each:
  - 2611.33187: «Gu et al., 2020» / «Shihao Gu, Bryan Kelly, and Dacheng Xiu. …»; «Campbell and Thompson, 2008» / «John
    Y. Campbell and Samuel B. Thompson. …»; «Welch and Goyal, 2008» / «Ivo Welch and Amit Goyal. …»; «Rapach et al.,
    2010» / «David E. Rapach, Jack K. Strauss, and Guofu Zhou. …»; «Fleming et al., 2001» / «Jeff Fleming, Chris Kirby,
    and Barbara Ostdiek. …».
  - 2611.08113: «Bolz et al., 1989» / «Jürgen Bolz, Charles D Gilbert, and Torsten N Wiesel. …»; «Cohen & Newsome, 2004»
    / «Marlene R Cohen and William T Newsome. …»; «Histed et al., 2013» / «Mark H Histed, Amy M Ni, and John HR Maunsell.
    …»; «Fenno et al., 2011» / «Lief Fenno, Ofer Yizhar, and Karl Deisseroth. …»; «Adesnik & Abdeladim, 2021» / «Hillel
    Adesnik and Lamiae Abdeladim. …».
  - A smaller second cause in 2611.33187: a footnote of the PDF inserted inside a parenthesis is read as a citation
    («(Gneiting, > ∗Corresponding author. I thank …»).
- The same cause in the other 8 papers: none (0 «Given Surname» entries; the 8 of 2611.12472 are the false positive
  above). Other causes found, checked by hand:
  - **2611.06190 — the region is cut**: in the extracted text the first half of the list (entries Bonaldi … Dasarathy,
    probably the other column of page 12) comes BEFORE the «References» heading, so the splitter misses those entries
    (44 of its 53 flags hit outside the region, on page 12).
  - **2611.10383 — a second reference list is not used**: 2 «References» headings (page 35 and page 180, a supplement);
    the splitter takes the first only; sources listed only in the supplement's list become `missing_in_list`.
  - **2611.06648 — the citation's authors are misread**: citations written with initials before the surname («J. P.
    Brodie & J. Strader 2006», «A. P. Milone & A. F. Marino 2022») → the matcher reads «J» as a surname and miscounts
    the authors (`authors_differ` ×22).
  - 2611.08031, 2611.05496, 2611.08238: a few flags each, no paper-wide cause.

**Precision will be reported two ways** once the rows are labeled: over all flags together, and per paper then
averaged (the two «Given Surname» papers hold 117 of the 237 flags).

### Precision / recall of the round-1e matcher on UNSEEN data (2026-11-26)
Labels: `eval_scratch/in_text_review/flags_for_review_3b_nhan.csv` (287 rows) and `flags_for_review_2_nhan.csv` (35
rows), proposed by Claude. **The labels of sample 3 (and of sample 4, below) are by the reviewer**: `nguoi_gan` =
«Claude (đề xuất 26/11, Đăng duyệt)» (the file was replaced on 2026-11-28 by the copy with this column filled in; the
labels are unchanged and the numbers below were recomputed identical, 2 / 230). The `nguoi_gan` column of the 35 rows
of `flags_for_review_2_nhan.csv` still reads «Claude (đề xuất 26/11, chờ người duyệt)». Checked before use: same rows as the source files (35,
287), the same `id` / `doc` / `kind` / `item` in the same order, no empty label. A label says whether the row's OUTPUT is
right; `khong_ro` rows (7, sample 3 only) are left out, and also counted as wrong / right for a lower / upper bound.
Script: `C:\Users\anhem\citation_eval_scripts\3F\sample3_precision.py` → `precision_samples_2_3.json`. These papers were
not used to write any rule: these are the first numbers on data the matcher has not seen.

**Sample 3 — 10 new author-year arXiv papers** (1 075 citations):

| | precision | khong_ro bounds |
|---|---|---|
| **flags, pooled** (missing_in_list + mismatch) | **2 / 230 = 0.01** | 2 / 237 = 0.01 … 9 / 237 = 0.04 |
| **flags, per paper then averaged** (7 papers with a labeled flag) | **0.010** | 0.008 … 0.201 (*) |
| missing_in_list | 0 / 203 = 0.00 (+6 khong_ro) | |
| mismatch · authors_differ | 0 / 22 = 0.00 | |
| mismatch · cited_by_title | 0 / 3 = 0.00 | |
| mismatch · ambiguous_same_author_year | 2 / 2 = 1.00 (+1 khong_ro) | |
| matched (random sample 30 of 667) | 30 / 30 = 1.00 | |
| matched_raw (random sample 20 of 171) | 20 / 20 = 1.00 | |

(*) the upper bound adds 2611.08238, whose only flag is `khong_ro`, as a paper with 1 / 1.

Per paper (flags, khong_ro excluded): 2611.33187 0 / 57, 2611.08113 0 / 60, 2611.06190 0 / 53, 2611.06648 2 / 30
(+3 khong_ro), 2611.10383 0 / 19, 2611.05496 0 / 7 (+1), 2611.08031 0 / 4 (+2); 2611.04157 and 2611.12472 have no flag,
2611.08238 only a khong_ro one.

Recall, estimated (the sample precisions extrapolated to all citations; khong_ro excluded):
- **correct citations found** (matched or matched_raw, among the citations that are not errors): ≈ 838 / (838 + 228) =
  **0.79** — the 228 wrong flags are correct citations the matcher did not find in the list;
- **citation errors found**: 2 / (2 + 0) = 1.00, but this rests on 0 errors in 50 sampled matched / matched_raw rows;
  with the «rule of three» up to ≈ 10 % of the 667 matched (≈ 67) and ≈ 15 % of the 171 matched_raw could still be
  errors at 95 %, so the error recall is not measured by this sample (lower bound ≈ 2 / 2+93 ≈ 0.02).

Reading: on unseen author-year papers almost every flag is wrong (precision 0.01); the wrong flags come from the
causes in BACKLOG 14 (entry keys of «Given Surname» lists: 117 flags; part of the list before the heading; the
supplement's list; citation authors with initials first; a word before the name taken as the surname; appendix lines
read as citations). `matched` and `matched_raw` were right on every sampled row.

**Sample 2 — old-test half of dev2** (8 of 10 papers numbered; 1 109 citations): flags 0 / 5 = 0.00 pooled, per paper
averaged 0.00 (3 papers); matched 30 / 30 = 1.00 (of 1 104); no matched_raw; correct citations found ≈ 1 104 / (1 104 + 5)
= 0.995.

## Round 1f: matcher fixes from BACKLOG 13-14 (owner 2026-11-27)
`main` (v1.1.0) merged into the branch first (merge commit `5710cf3`; the only conflict was `docs/changes/BACKLOG.md`,
where both sides added an item 12: main's item is kept as **15** with the note «numbered 12 on main»). main brought no
matcher / splitter code. One commit per cause, each with a self-authored test in `tests/test_in_text_citations.py`; the
splitter is not changed, and the main reference list (the entries that are verified and scored) is not changed either.

| # | commit | cause (BACKLOG) | fix | test |
|---|---|---|---|---|
| 1 | `9c00426` | «Given-name Surname» lists (14) | a list where ≥ 3 and ≥ half of the entries are «Given-name Surname» with no year right after the authors (NeurIPS / ICLR / ACL): surname = the last word of the first author, year = the last year outside URLs / DOIs / arXiv ids; author count by «,» / «and» pieces (middle initials don't split) | `test_1f_given_name_first_lists` |
| 2 | `ba0c656` | part of the list before the heading (14) | a run of ≥ 3 entry paragraphs right before the reference heading (page numbers allowed between) is cut out of the body and matched as an extra list → `matched_raw`, reason_code `in_list_before_heading` | `test_1f_entries_before_the_heading` |
| 3 | `f6117ae` | several reference lists (14) | every other reference heading's section (a supplement) is cut out of the body (its lines are never read as citations) and matched as an extra list → `matched_raw`, `in_other_reference_list` | `test_1f_several_reference_lists` |
| 4 | `a4a72be` | initials before the surname in a citation (14) | «J. P. Brodie & J. Strader 2006», «E. Vasiliev & H. Baumgardt (2021)»: initials allowed before a name in a narrative and dropped before the surnames are read | `test_1f_initials_before_surname_in_citations` |
| 5 | `535351f` | the word before a name taken as the surname (14) | only the author list right before the year: read backwards, stopping at a sentence word («Notably», «However», «Similarly», «e.g.»), a lowercase word, a number / symbol, or an acronym followed by more names («MPs, R. Gratton et al.»); an organization keeps its whole name | `test_1f_only_the_authors_before_the_year` |
| 6 | `c025320` | not citations (13, 14) | no year glued to a word or inside an identifier («MWPotential2014», «RGPIN-2025-05734», «CLU-2023-1-05», «CMSCSST-2025-A09»); no citation in a parenthesis holding a footnote («∗», «Corresponding author», «>») or a DOI; a year after «ID» / «PID» / «PI» / lowercase «grant», «proposal» … (case matters: «Grant» is a surname); Miller indices «[110]», «[111]» beyond a numbered list are ignored | `test_1f_not_citations` |
| 7 | `6d1363d` | «Y.-f.», prefixes in `cited_by_title`, separated diacritics (13, 14) | «Y.-f.» is one initial; a prefixed surname («van der Vaart», «van Rijsbergen») is never a cited title; a diacritic written as a separate character («Krajnovi´c», «Pr¨uss-Ust¨un») is part of the name and folds away | `test_1f_initials_prefixes_diacritics` |

New reason codes: `in_list_before_heading`, `in_other_reference_list` (kind `matched_raw`). Demo: the 10 citing
sentences and cited flags are identical to the tag's; S̄ 65 / statuses / `config_hash` checked by the test suite: `tests/run_all.py` 98 / 98 on the 1f code.

### Development measurement (OPTIMISTIC: the 1f rules were written from these samples' labels)
Reviewed labels of `flags_for_review_3b_nhan.csv` (sample 3) and `flags_for_review_2_nhan.csv` (sample 2), khong_ro
left out. The true outcome of a row comes from its label (`C:\Users\anhem\citation_eval_scripts\3F\eval_1f.py`;
«dung» → keep the 1e output, «sai» + «Không phải trích dẫn» → no longer recognized, other «sai» → found: matched to an
entry holding the surname and year, or matched_raw). 1e reproduces the label-based numbers exactly (2 / 230).

**Sample 3** (10 author-year papers, 280 labeled rows):

| | 1e | 1f |
|---|---|---|
| **flags, all** | **2 / 230 = 0.01** | **2 / 20 = 0.10** |
| missing_in_list | 0 / 203 | 0 / 10 |
| authors_differ | 0 / 22 | — (0 flags) |
| cited_by_title | 0 / 3 | — |
| year_differs | — | 0 / 5 |
| ambiguous | 2 / 2 | 2 / 5 = 0.40 |
| matched | 30 / 30 | 157 / 157 |
| matched_raw | 20 / 20 | 79 / 79 |
| non-citations no longer recognized | 0 / 24 | 24 / 24 |
| labeled rows whose source is in the list, found | 50 / 254 = 0.20 | 236 / 254 = 0.93 |
| correct citations found, estimated over all citations | ≈ 838 / (838 + 235) = 0.78 | ≈ 1 064 / (1 064 + 22) = 0.98 |

The 18 flags still wrong on sample 3 (all «the source is in the list»): «Becker–DeGroot–Marschak (1964)» ×2 (names
joined by dashes: only the last is read), «Prüss-Ustün et al., 2014», «West (1996)» ×5 (`year_differs`), «Gneiting
(2011)» ×2, «Wong et al. (2020)» ×3 (`ambiguous`), «FitzHugh, 1961», «Jin-ichi Nagumo et al., 1962», «Wiegert et al.,
2017», «Yerushalmy 1947», «Ohlson, submitted et al. 2026» — not investigated in this round.

**Sample 2** (old-test half of dev2, 35 labeled rows): flags 0 / 5 → no flag left (all 5 were not citations or misread:
the 2 Miller indices and 2 grant codes are no longer recognized, «Fong, Liu, and Meng (2022)» is matched); matched 30 /
30 → 31 / 31; correct citations found ≈ 0.995 → 1.000.

### Sample 4 (final measurement) — chosen, NOT measured
`docs/changes/3F_samples/sample4_ids.txt` (commit `283076a`, before any matcher run): seed 20261127, the same procedure,
excluding dev2, test2 and sample 3; 12 downloads (econ 3 / 3, stat 3 / 3, q-bio 3 / 2, astro-ph 3 / 2), no HTTP 429. Only
the download and the citation-style check were run. To be measured after the owner tags the 1f code `in-text-1f`
(`flags_for_review_4.csv` with `doc_hit`).

### Sample 4 run on tag `in-text-1f` (2026-11-27)
Tag `in-text-1f` (annotated, on `f8217ef`, not pushed). `C:\Users\anhem\citation_eval_scripts\3F\sample4_run.py`
(refuses to run unless the worktree's matcher code is the tagged one), offline under `tests/net_guard`, 0 blocked
connections; no code changed after seeing the results. Output `eval_scratch/in_text_review/flags_for_review_4.csv`
(165 rows: 115 flags + 30 random matched + 20 random matched_raw, seed 20261127; evidence columns `reflist_*` and
`doc_hit*`; `paper_cause` and `label` empty) and `summary_review_4.json`. All 54 matched_raw of sample 4 are
`in_raw_list_unsplit` (no `in_list_before_heading` / `in_other_reference_list` occurred), so the 20 sampled are too.

531 citations: 362 matched, 54 matched_raw, 86 `not_in_list`, 15 `authors_differ`, 12 `ambiguous_same_author_year`,
1 `surname_differs`, 1 `year_differs`. Not labeled yet; no precision computed.

| paper | group | reference heading (page) | entries | citations | matched | matched_raw | missing | mismatch | flags: doc_hit in region / elsewhere / none |
|---|---|---|---|---|---|---|---|---|---|
| 2611.07698 | econ | yes (p14) | 65 | 77 | 59 | 6 | 0 | ambiguous_same_author_year 12 | 12 / 0 / 0 |
| 2611.02504 | econ | yes (p32) | 11 | 17 | 2 | 0 | 0 | authors_differ 15 | 15 / 0 / 0 |
| 2611.14938 | econ | yes (p32) | 69 | 125 | 122 | 0 | 3 | 0 | 3 / 0 / 0 |
| 2611.05708 | stat | yes (p27) | **1** | 37 | 0 | 0 | 37 | 0 | 36 / 0 / 1 |
| 2611.02198 | stat | yes (p9) | 14 | 23 | 22 | 0 | 0 | surname_differs 1 | 0 / 0 / 1 |
| 2611.01942 | stat | yes (p20) | 46 | 78 | 78 | 0 | 0 | 0 | — |
| 2611.14560 | q-bio | yes (p7) | **1** | 33 | 0 | 0 | 33 | 0 | 10 / 16 / 7 |
| 2611.19708 | q-bio | yes (p11) | 15 | 41 | 30 | 5 | 6 | 0 | 5 / 0 / 1 |
| 2611.05934 | astro-ph | yes (p22) | 28 | 58 | 39 | 12 | 6 | year_differs 1 | 7 / 0 / 0 |
| 2611.04168 | astro-ph | yes (p6) | 9 | 42 | 10 | 31 | 1 | 0 | 1 / 0 / 0 |

Seen in the table, not diagnosed (final sample): in 2611.05708 and 2611.14560 the splitter gives 1 entry for the whole
list (BACKLOG 15 style), and the raw-list fallback does not find their citations either.

### FINAL measurement: tag `in-text-1f` on sample 4 (unseen data, 2026-11-27)
Labels: `eval_scratch/in_text_review/flags_for_review_4_nhan.csv` (165 rows, proposed by Claude; labels by the reviewer:
`nguoi_gan` = «Claude (đề xuất 27/11, Đăng duyệt)»). Checked: 165 rows, the ids IF001 … IF165 in the original order,
no empty label, no `khong_ro`. Two things in the file, handled without changing it: the header of the id column is
empty (the values are the ids), and the `doc` of one paper lost its trailing zero («2611.1456» for «2611.14560», 33
rows — a spreadsheet read it as a number); restored when reading. Script `C:\Users\anhem\citation_eval_scripts\3F\
final_table.py` → `final_table_3f.json`. No code was changed.

| | sample 3 · 1e (unseen) | sample 3 · 1f (development) | **sample 4 · 1f (unseen, final)** |
|---|---|---|---|
| citations | 1 075 | 1 089 | 531 |
| flags | 237 | 25 | 115 |
| **flag precision, pooled** | 2 / 230 = 0.01 | 2 / 20 = 0.10 | **0 / 115 = 0.00** |
| khong_ro: lower … upper | 2 / 237 = 0.01 … 9 / 237 = 0.04 | 2 / 20 … 2 / 20 | 0 / 115 … 0 / 115 |
| **flag precision, per paper averaged** | 0.010 (7 papers) | 0.167 (6 papers) | **0.000 (9 papers)** |
| khong_ro: lower … upper | 0.008 … 0.201 | 0.167 … 0.167 | 0.000 … 0.000 |
| · missing_in_list | 0 / 203 | 0 / 10 | 0 / 86 |
| · authors_differ | 0 / 22 | — | 0 / 15 |
| · ambiguous | 2 / 2 | 2 / 5 | 0 / 12 |
| · year_differs | — | 0 / 5 | 0 / 1 |
| · surname_differs | — | — | 0 / 1 |
| · cited_by_title | 0 / 3 | — | — |
| matched (random sample) | 30 / 30 | 157 / 157 (*) | 30 / 30 |
| matched_raw (random sample) | 20 / 20 | 79 / 79 (*) | 20 / 20 |
| **correct citations found (estimated)** | 0.781 | 0.979 | **0.783** |
| **wrong flags / all citations** | 235 / 1 075 = 0.219 | 22 / 1 089 = 0.021 | **115 / 531 = 0.217** |

(*) sample 3 · 1f: the labeled rows that are matched / matched_raw after 1f (the 50 sampled ones plus the former flags
now found), not a random sample; development numbers, optimistic.

Reading: on unseen data the 1f matcher is no better than 1e on its flags — every one of the 115 flags of sample 4 is
wrong, and about one citation in five gets a wrong flag (0.217, as 0.219 for 1e on sample 3). The development gain on
sample 3 (0.021) did not carry over: the errors of sample 4 come from other causes. `matched` and `matched_raw` were
right on every sampled row on all three columns.

Causes of the 115 wrong flags of sample 4 (from the label notes):
- 59 — two «Given-name Surname» lists cut into 1 entry by the splitter (2611.05708: 36, 2611.14560: 23 by the label
  notes); the splitter side is BACKLOG 15, and the raw-list fallback does not find these either (no initials after the
  surname, the year at the end);
- 15 — 2611.02504: entries written «Surname, Given and Given Surname (Year)» (BACKLOG 16);
- 12 — 2611.07698: the «nearest entry» is a paragraph of the paper's text split into the list, so a single correct
  entry looks ambiguous (BACKLOG 16);
- 2 — a lost hyphen or space in the citing text («PérezSilva et al., 2018», «Aouadetal.2019» in a table; BACKLOG 16);
- the rest one to five each: «Zhao, Yifan, Zhao, Yitian, …» ×5, «Chitta et al. 2023, 2025» ×4, «Surname AB, Surname
  C (Year)» ×3, group authors («GRAVITY Collaboration», «… Team et al.», «Anthropic (2026a/b)»), «— .» same-author
  entries, two non-citations («Winter 2025» a term in the acknowledgements, «February 2015 to 2016» a period).
