# citation-checker 1.2.0 — release notes

Released on top of 1.1.0 (tag `v1.1.0`), merged from branch `feature/in-text-check` (work item 3F; change logs
`docs/changes/2026-11-24_in_text_round1.md`, `docs/changes/2026-11-28_in_text_round2.md`). Source verdicts,
thresholds and score weights are computed as in 1.1.0; `config_hash` stays `b68fb5c614a144c9`.

## What changed
- **One in-text citation matcher** for the whole app: the cited flag, the citing sentence used by the semantic part of
  the score and a new `in_text` block of the JSON all come from it. It folds accents, handles year letters (2020a),
  number ranges ([3–5]), «et al.», particles, organization abbreviations and several citations in one bracket.
- **The result page links each citing sentence to its source.** Sentences that cite a matched source get a very light
  neutral highlight; a sentence citing a source to review keeps its verdict color. A switch shows every citing
  sentence or only those to review (default). A source's details list its citing sentences with the page; clicking one
  scrolls the essay to it. The sentence that the «Matches the citing sentence» part compared is shown next to it.
- **How close each citing sentence is to the source's abstract.** Each citing sentence of a source is shown as a card:
  the sentence (without its citation marks), the closest sentence of the source's abstract and «Closeness in meaning:
  N/100» with a bar and a reference line (the calibration medians below). It uses the same model and computation as
  the «Matches the citing sentence» part of the score, and is compared only when the right document was found
  (Verified; Doubtful / Needs verification with «the record may not be the right document»; never for Fabricated /
  Not found / Unverifiable). When the record is a Google Scholar result, the text compared is its short snippet: the
  card says «Google Scholar snippet» and that the score is less reliable. A source with no abstract shows its title and
  «the content is not compared», without a score. It measures relatedness to the abstract, not whether the sentence
  states the source correctly: a low score does not mean the citation is wrong. Display only — no verdict, no score
  changes.
- **Citations not matched to the list** are in a neutral group, hidden until switched on: «Not yet matched to the
  reference list — May be caused by the reference-list format or by a source missing from the list — check by hand.»
  They are not counted anywhere.
- **CITE-DUTY-01 is for reference only.** This QĐ 2020 clause (every source cited, every citation listed) rests on the
  same matcher. In the rubric part it is no longer counted as pass / fail / not checkable nor listed as «not met»; one
  line says it is for reference only, with the reason (VI / EN). Its finding stays in the JSON
  (`evaluation.reference_only`).
- **The rubric part in English.** With the English interface, every system text of the rubric part is English: where
  the rubric interpretation came from, «not checked for correctness», the not-checkable reasons («needs an oral
  defence», …), and the «not met» messages of the reference-list / citation clauses. A system text with no English form
  shows a fixed English sentence. Texts from the rubric file (criteria, the questions written from them) are kept as
  written.
- **Reference-list clauses fixed.** In the rubric part (and `/check`) the QĐ 2020 reference-list clauses now count the
  same entries as the source checker: on the demo essay REFLIST-APA-STYLE-01 counted 11 entries on a 10-entry list,
  because its own split cut one entry at a line break. REFLIST-FORMAT-INTERNET-01: an entry with a DOI is no longer
  an internet source (this rule also applies to `/compliance`).
- **Smaller fixes**: the round badges in the essay margin stay inside the page when a sentence cites 3 or more sources;
  the DOI row says «the found record has no DOI».

## Why the page shows links only, never warnings
Measured on two samples of real arXiv papers not used during development, with labels by the reviewer:
- a matched citation was right on every sampled row (sample 3: 30 / 30 matched, 20 / 20 matched through the list text;
  sample 4: 30 / 30 and 20 / 20);
- about **78%** of the correct citations are found (0.781 and 0.783);
- the flags were almost never right: **precision 0.01 (2 / 230) and 0.00 (0 / 115)** for «not in the list» and
  «doesn't match the entry» (wrong year, wrong author, ambiguous); about **one citation in five** got a wrong flag
  (0.219 and 0.217). A development round raised the flag precision to 0.10 on the sample it was tuned on, and it fell
  back to 0.00 on the next unseen sample.
The causes are mostly reference lists the splitter does not cut into entries («Given-name Surname» lists, lists merged
with body text, mixed name orders); they are listed in `docs/changes/BACKLOG.md` (items 12–17). So the flags stay in
the JSON for research (`in_text.display = "links_only"`), the page never presents them as a problem, and CITE-DUTY-01,
which is built on them, is for reference only.

## Closeness: calibration, and why no high / medium / low levels
No human labels exist for this, so the score was calibrated with true and swapped pairs on the 20 dev2 papers (lookups
replayed, no network): a citing sentence with the abstract of the Verified source it cites (627 pairs) vs the same
sentence with the abstract of another source of the same list (623 pairs). AUC 0.756 (leaving one paper out
0.723–0.778; 95% interval over papers 0.684–0.808). The levels would have been low < 34 (the swapped pairs'
median) and high ≥ 66 (their 95th percentile: 5% of swapped pairs reach it, 21% of true pairs). **They are not shown in
1.2.0**: the AUC is just above 0.75 and falls to 0.723 without the largest paper, and about half of the swapped pairs
would be «medium». The card shows the score with a reference line instead: «a randomly paired sentence is usually ~34;
a real citing sentence is usually ~51 (medians, 20 dev2 papers)» (`config/in_text_support_calibration.json`, written
by the calibration script). The thresholds stay as display settings (`ui.in_text_support` in `config/default.json`,
`show_levels: false`; not part of `config_hash`).

## Effect on scores
The verdict on each source does not change. What changes is which entries are marked as cited and which have a citing
sentence; the citing sentence feeds the «Matches the citing sentence» part of a source's score (weight 30%), which is
only computed when the lookup record has an abstract.

**The tracked sample files** are the self-authored fixture PDFs of the repository that have a reference list: the 70
seeded essays `tests/fixtures/seeded/*.pdf` with a list, the two golden theses `tests/fixtures/golden_thesis_2026-09-23.pdf`
and `…-09-24.pdf`, and the demo essay `tests/fixtures/demo_essay.pdf` — 73 PDFs, 798 entries (the `semantic/`,
`formula/` and `boundary/` PDFs have no list; `in_text/` and `demo_in_text.pdf` are the matcher's own test files and are
left out). v1.1.0 vs this branch, lookup off:

| | v1.1.0 | 1.2.0 |
|---|---|---|
| entries | 798 | 798 (the same entries) |
| entries marked as cited | 777 | 782 (+5, none lost) |
| entries with a citing sentence | 571 | 782 (+211, all «none → a sentence»; no sentence changed or lost) |

The 5 newly cited entries: one in each golden thesis («(Nguồn: Smith, 2010)» in a figure caption; «Tran, Nguyen và Le
(2019)») and three in `seeded/cite_group_comma_separated.pdf` (a group written with commas).

**S̄ on the essays the thesis reports it for.** The 10 AI-written essays of set D (`eval/compare/dataset/ai/D01–D10`),
both versions run with the lookups REPLAYED from the 3A-7 round-3 recordings (no network; the same PDF text; SerpApi
off, Mongo cache off, as in that measurement). Script `citation_eval_scripts/3F/sbar_d_before_after.py`.

| essay | entries | S̄ 1.1.0 | S̄ 1.2.0 | cited 1.1.0 → 1.2.0 | with a sentence 1.1.0 → 1.2.0 | semantic part computed |
|---|---|---|---|---|---|---|
| D01 | 7 | 84 | 84 | 1 → 1 | 1 → 1 | 0 / 0 |
| D02 | 12 | 62 | 62 | 4 → 5 | 4 → 5 | 1 / 1 |
| D03 | 16 | 62 | 62 | 16 → 16 | 16 → 16 | 2 / 2 |
| D04 | 12 | 57 | 57 | 4 → 7 | 3 → 7 | 0 / 0 |
| D05 | 16 | 73 | 73 | 15 → 16 | 15 → 16 | 1 / 1 |
| D06 | 13 | 57 | 57 | 8 → 11 | 7 → 11 | 1 / 1 |
| D07 | 12 | 60 | 60 | 11 → 11 | 11 → 11 | 0 / 0 |
| D08 | 15 | 59 | 59 | 12 → 15 | 11 → 15 | 1 / 1 |
| D09 | 21 | 59 | 59 | 21 → 21 | 20 → 21 | 0 / 0 |
| D10 | 12 | 48 | 48 | 11 → 11 | 11 → 11 | 0 / 0 |
| **all** | **136** | **mean 62.1** | **mean 62.1** | **103 → 114** | **99 → 114** | **6 / 6** |

S̄ is the same on all 10 essays, and so are every source's verdict and score: the new citing sentences belong to
entries whose lookup record has no abstract, so the semantic part is not computed for them in either version. The
in-body citation rate goes up on 5 essays (D02, D04, D05, D06, D08). 17 lookups of D02 / D04 / D08 were not in the
recordings and failed the same way in both versions. The demo essay: S̄ 65 and the same 10 statuses in both. The
real-report set (C01–C03) has no recorded lookups, so it was not rerun.

## Compatibility
- JSON: new top-level key `in_text` (`citations`, `uncited`, `counts`, `display`; each citation has `kind`,
  `entry_index`, `reason_code`, `page`, `sentence`, `pdf_boxes`, …); rubric group rows get `reference_only`. The other
  keys are unchanged.
- No new config key; `config_hash` unchanged.
- QĐ 2020 results can change where a reference list was split differently by the clauses' own split (rubric part,
  `/check`) and where an entry with a DOI and a link was typed «internet» (all flows).
- Bilingual: every new text is in `static/i18n/vi.json` and `en.json`.
- JSON: each in-text citation also gets `support` (the closeness above); `verify_citation` returns `record_abstract`
  (not in the unified JSON).
- Screenshots `docs/img/in_text_*.png`: taken from the self-authored in-text demo (`tests/fixtures/demo_in_text.pdf`);
  the «matched through the reference-list text» note on the LeCun et al. source is set by the test (the demo has no
  real `matched_raw`, BACKLOG 17), and so is the «low» level of the Russell & Norvig sentence (no demo sentence is
  low).
- A real lookup can differ from the replayed demo: without `SERPAPI_KEY` Google Scholar is off; on the in-text demo
  the Russell & Norvig book then matches only a same-titled 1996 CrossRef review → «Needs verification» (S̄ 64 instead
  of 65). `docs/img/result_rubric_ai_*.png`: the demo essay + the self-authored demo rubric.
