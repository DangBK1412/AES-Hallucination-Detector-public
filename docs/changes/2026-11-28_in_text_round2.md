# 2026-11-28 — 3F round 2: in-text citations on the result page (cautious version)

Branch `feature/in-text-check`, on top of tag `in-text-1f` (+ the docs commits after it). UI work only: the matcher
(`checker/in_text_citations.py`) is byte-identical to the tag; verdicts, S̄ and `config_hash` are unchanged. No network
call; every run below was offline (`tests/net_guard`, recorded lookups replayed).

## Why «links only»
Measured on two samples not seen during development, with labels by the reviewer (round-1 change log,
`docs/changes/2026-11-24_in_text_round1.md`, «Precision / recall … on UNSEEN data» and «FINAL measurement»):

| | sample 3 · tag 1e | sample 4 · tag 1f |
|---|---|---|
| matched citations, sampled, right | 30 / 30 | 30 / 30 |
| matched_raw citations, sampled, right | 20 / 20 | 20 / 20 |
| correct citations found (estimated) | 0.781 | 0.783 |
| **flag precision** (`missing_in_list` + `mismatch`), pooled | **2 / 230 = 0.01** | **0 / 115 = 0.00** |
| wrong flags / all citations | 0.219 | 0.217 |

A matched link was right on every sampled row; a flag was almost never right, and about one citation in five got a
wrong flag. So the page shows the links and never presents a flag as a warning.

## What the page shows
- **The essay**: every sentence holding a matched citation (`matched`, `matched_raw`) gets a very light neutral
  highlight. A sentence citing a source whose verdict is Fabricated, Not found, Doubtful or Needs verification keeps
  that verdict's color. A switch «Hiện mọi câu trích / Chỉ câu cần xem» («Show every citing sentence / Only sentences
  to review»), default «Chỉ câu cần xem»: the neutral sentences show only in the first mode.
  Note: before, only the Fabricated / Not found sources had their (single) citing sentence highlighted; now every
  matched sentence of a Doubtful / Needs verification source is highlighted in its verdict color too, in both modes.
- **A source's details**: its citing sentences with their page; the first one and «+N câu khác» («+N more») that opens
  the rest; clicking (or Enter on) a sentence scrolls the essay to it (a neutral sentence switches the mode to «every
  citing sentence» so it is visible). The sentence was there before only for screen readers (class `sr`); it is now
  visible, and still read by screen readers. A citation matched through the reference-list text (`matched_raw`) carries
  «ghép theo văn bản danh mục» («matched through the reference-list text»). Under «Khớp câu trích» («Matches the citing
  sentence») in the source score: the sentence that was compared («Câu đã dùng để so:»).
- **Citations not matched** (`missing_in_list`): a neutral group «Chưa ghép được với danh mục» («Not yet matched to
  the reference list») with the line «Có thể do định dạng danh mục hoặc nguồn chưa được liệt kê — hãy tự kiểm.»
  («May be caused by the reference-list format or by a source missing from the list — check by hand.»; the first
  wording, «… không có nghĩa là thiếu nguồn», was changed before 1.2.0, see below). It is hidden on
  load behind its own switch, folded when shown, has no warning color, and is not counted in «Nên kiểm trước», «Cần
  xem» or «Cần xem lại N/M».
- **Never shown**: `mismatch` (year / surname / authors differ, ambiguous, cited by title) and `uncited`. They stay in
  the JSON; new key `in_text.display = "links_only"` records the display policy.

## JSON (display additions only)
- `in_text.display`: `"links_only"` (also in the empty block).
- `in_text.citations[i].pdf_boxes`: where the citing sentence is in the PDF, for `matched` / `matched_raw` (`[]` for
  the others, or when not located). Filled at the annotate step with the same locator as the citing sentences
  (`pdf_annotate.locate(..., in_text=)`, one search per distinct sentence); not drawn in the annotated PDF copy, not
  counted in `run.annotation`. `tests/unified_schema.py` checks both keys.

## Files
`checker/unified_run.py`, `checker/pdf_annotate.py` (the boxes); `ui_view.py` (`in_text_view`, marks of kind `cite`,
the compared sentence); `templates/unified_result.html`; `static/result.js`, `static/result_pdf.mjs`,
`static/unified.css`; `static/i18n/vi.json`, `en.json` (14 keys `tb.*`, both languages).
Self-authored demo: `tests/build_in_text_demo.py` → `tests/fixtures/demo_in_text.pdf` (the demo essay's 10 entries, so
the recorded lookups replay the same verdicts; repeated citations, 3 works not in the list, one wrong year
«Breiman, 2003»). A second list after the main one is read as part of it, so the demo has no `matched_raw`; the UI
test and the screenshots mark one matched citation as `matched_raw` in the JSON.

## Tests
`tests/test_ui_playwright.py` part l (both languages, Edge):
- highlighted sentences counted in each mode (the default = the sentences of sources to review; then every matched
  sentence);
- the «not yet matched» group hidden on load, shown by its switch, folded, the right number of rows, no warning color
  (computed colors checked against the warning tokens), no verdict icon / badge, «Cần xem lại 6/10» unchanged;
- with every details / list opened, no mismatch text («Breiman, 2003» and its sentence) and no «uncited» text or
  element;
- clicking a citing sentence (Enter on the focused sentence, then a mouse click) scrolls the essay to it, and the page
  shown next to it is the highlight's page; «+N more» opens and closes the list;
- the `matched_raw` note; the compared sentence;
- WCAG AA: every new text element ≥ 4.5:1 against its background;
- 0 browser requests outside 127.0.0.1 (213 requests).
Part c (badges) and d (selected highlights) now include the neutral `cite` marks.
`tests/test_unified_web.py`: the demo's 10 citing sentences are now counted in the sources' sentence lists
(`<ol class="cite-list">`) as well as the old `<blockquote>` (kept for a source with a context sentence but no
matched in-text citation).
Screenshots: `tests/shoot_in_text_screens.py` → `docs/img/in_text_vi.png`, `in_text_en.png` (every citing sentence, a
source's sentences opened, the second one clicked) and `in_text_unmatched_vi.png`, `in_text_unmatched_en.png` (default
mode, the «not yet matched» group shown), taken from the self-authored in-text demo only; the «ghép theo văn bản danh
mục» note on the LeCun et al. source is set by the test (one matched citation marked `matched_raw` in the JSON, since
the demo has no real one — BACKLOG 17).

## Checks
- `tests/run_all.py`: 98 / 98 files pass (3 449 s), including `test_thesis_constants.py`, `test_ui_playwright.py`.
- Demo (`tests/fixtures/demo_essay.pdf`), tag `in-text-1f` vs this branch: `citations[]` and `overview` identical,
  S̄ 65, the same 10 statuses (4 Verified, 3 Needs verification, 1 Not found, 2 Fabricated), `config_hash`
  `b68fb5c614a144c9`, `run.annotation` identical; `in_text` identical except the new `display` key and `pdf_boxes`.
- Docker: image `citation-checker:in-text-r2` built locally (target `runtime`, VERSION 1.1.0 — not bumped), run with
  `CITATION_REPLAY=/app/demo/demo_essay_responses.json`; the demo essay uploaded in Edge: S̄ 65, «Cần xem lại 6/10»,
  10 sources, the mode switch, 10 citing-sentence links, 4 highlighted sentences in «only to review» / 8 in «every
  citing sentence», JSON `in_text.display` = `links_only`, `config_hash` `b68fb5c614a144c9`; 0 browser requests
  outside the container. Container removed afterwards.

## Before merging 1.2.0 (owner checks, 2026-11-28)
One commit per item on `feature/in-text-check`, each with a test on self-authored data; source verdicts and
`config_hash` unchanged (demo: S̄ 65, the same 10 statuses, `b68fb5c614a144c9`).

| # | item | before | after | commit |
|---|---|---|---|---|
| 1 | rubric part with EN | interpretation source, «chưa kiểm chứng …», «cần vấn đáp», question reasons and the REFLIST-* messages in Vietnamese | all in English (`content_i18n.py`, display only); criteria / questions from the rubric kept as written, marked `lang="vi"`; unknown system text -> a fixed English sentence | `de1c2fc` |
| 2 | REFLIST-APA-STYLE-01 on the demo | «11 mục: 10 APA, 0 IEEE, 1 không khớp khuôn nào» — fail | «10 mục: 10 APA …» — pass | `b520864` |
| 3 | REFLIST-FORMAT-INTERNET-01 on the demo | fail, «3/3 mục tài liệu internet thiếu …» (the 3 entries with a doi.org link) | not checkable (CAP-REFLIST-TYPE: 6/10 entries typed); journal entries 3 -> 5 (pass); the Reimers entry is now a conference paper -> CONFERENCE fail 1/1 (editors, place) | `c849369` |
| 4 | CITE-DUTY-01 in the rubric part | counted (demo: 2 × not checkable) | for reference only: not counted, not listed as not met, one line with the reason (VI / EN); `evaluation.reference_only` in the JSON | `153a537` |
| 5 | «not yet matched» explanation | «Thường do định dạng danh mục; không có nghĩa là thiếu nguồn.» | «Có thể do định dạng danh mục hoặc nguồn chưa được liệt kê — hãy tự kiểm.» / EN «May be caused by …» | `932d58c` |
| 6 | margin badges, sentence citing 3+ sources | the 3rd badge outside the page (demo_in_text p. 2, entry 8: x 60–82 px, page from 81 px) | two columns then one row down; every badge inside the page at 1366 / 390 px | `ca31317` |
| 7 | DOI row | EN «the result does not record the DOI of the record» | EN «the found record has no DOI», VI «bản ghi tìm thấy không có DOI» | `581e4db` |
| 9 | BACKLOG 17 | — | a second list after the main one is read as part of it | `d9143a0` |
| 10 | screenshots | — | `docs/img/in_text_*` (4) and `result_rubric_ai_{vi,en}.png` retaken; `tests/shoot_rubric_screens.py` | `bab819b` |

Demo rubric row «Trích dẫn và tài liệu tham khảo» (demo essay + demo rubric, local Ollama): before — pass 2, fail 3
(APA-STYLE, SORT, INTERNET), not checkable 13; after — pass 3, fail 2 (SORT, CONFERENCE), not checkable 11, and the
CITE-DUTY-01 reference line. The test fixture `tests/fixtures/demo_rubric_content.json` was re-recorded with the new code.
Item 8 (release notes «Effect on scores»: the tracked sample files named, S̄ of set D v1.1.0 vs 1.2.0 with replayed
lookups) is in `docs/changes/RELEASE_NOTES_1.2.0.md`; the measurement files are in
`eval_scratch/in_text_review/release_1_2_0/` (not tracked).

## Round 2b: closeness in meaning of each citing sentence to the source abstract (2026-11-28)
Prompt `3F_dot2b_do_khop_noi_dung.md`. Display + measurement only: verdicts, S(r), c(r) and S̄ computed as before;
`config_hash` unchanged (`b68fb5c614a144c9`) — the thresholds are in the new display section `ui.in_text_support` of
`config/default.json`, outside `HASHED_SECTIONS`.

**What it computes** (`checker/in_text_support.py`). For each matched citing sentence (`matched`, `matched_raw`):
the sentence without its citation markers (the recognized markers, then any «[n]» / «(…, Year)» left), compared with
the abstract of the record that verified the source — the SAME model and function as c(r)
(`TextSimilarityChecker.semantic_match`: SBERT all-MiniLM-L6-v2, cosine with each abstract sentence, the maximum),
score 0–100, and the closest abstract sentence. No abstract -> the title (`basis = "title"`, no level: the calibration
used abstracts). Compared only when the right document was found: Verified; Doubtful / Needs verification with
«the record may not be the right document»; never for Fabricated / Not found / Unverifiable. JSON:
`in_text.citations[i].support = {score, level, basis, best_span, compared, reason_not_compared, record_may_differ,
multi_source, sentence_clean}` (None for a mismatch / a missing citation). To have the abstract, `verify_citation` now
also returns `record_abstract` (the text step D already compared; not in the unified JSON, not used by any verdict).
It measures RELATEDNESS to the abstract, not whether the sentence states the source correctly.

**Calibration** (`citation_eval_scripts/3F/support_calibration.py`, data in
`eval_scratch/in_text_review/release_1_2_0/support_calib.json`). The 20 dev2 papers (NOT test2, NOT samples 3 / 4),
lookups replayed from the 3A-7 round-2 recordings, no network (0 blocked; 59 requests not in the recordings, those
entries Unverifiable). True pair = a sentence + the abstract of the Verified source it cites; swapped pair = the same
sentence + the abstract of another Verified source with an abstract of the same list, not cited in that sentence (seed
20261128).

| | true pairs | swapped pairs |
|---|---|---|
| pairs | 627 | 623 |
| score quantiles 5 / 25 / 50 / 75 / 95 | 24 / 40 / 51 / 64 / 76 | 13 / 25 / 34 / 45 / 66 |
| histogram 0–19 / 20–39 / 40–59 / 60–79 / 80–99 | 15 / 135 / 269 / 198 / 10 | 78 / 309 / 178 / 57 / 1 |

AUC (P(true > swapped)) **0.756**; leaving one paper out 0.723–0.778 (without 2411.19212, which holds 192 of the 627
true pairs: 0.723); bootstrap over papers, 95% interval 0.684–0.808. Swapped pairs at or above a score: 25 → 0.75,
34 → 0.51, 45 → 0.25, 55 → 0.13, 66 → 0.05, 75 → 0.006 (true pairs: 25 → 0.94, 34 → 0.85, 45 → 0.66, 55 → 0.43,
66 → 0.21, 75 → 0.06).
Thresholds: **low < 34** (the swapped pairs' median), **high ≥ 66** (their 95th percentile). With them: true pairs
93 low / 402 medium / 132 high; swapped pairs 303 / 288 / 32. The AUC is just above the 0.75 bar and below it without
the largest paper.
**Levels turned OFF for 1.2.0** (owner, 2026-11-29: `ui.in_text_support.show_levels = false`): AUC 0.756 is just above
0.75, 0.723 without the largest paper (2411.19212, 192 of the 627 true pairs), 95% interval 0.684–0.808. The card shows
the score and the bar only, with a reference line under the bar: «Tham chiếu: câu ghép ngẫu nhiên thường ~34; câu
trích thật thường ~51 (trung vị, 20 bài dev2).» — its numbers come from `config/in_text_support_calibration.json`,
written from the calibration pairs by `citation_eval_scripts/3F/support_calibration_summary.py` (not typed). The line
«Có câu trích gần nghĩa thấp với tóm tắt» is removed.
**Title only** (1.2.0): when the record has no abstract and the sentence was compared with the title, the card shows
the title with «Nguồn không có tóm tắt — không so nội dung.» («The source has no abstract — the content is not
compared.») and no score, no bar; the JSON keeps the score (`basis = "title"`).
**Google Scholar snippet** (1.2.0): when the matching record comes from Google Scholar, its «abstract» is the short
snippet of the results page: `basis = "snippet"`, the card says «Đoạn trích Google Scholar» with «Chỉ so với đoạn trích
ngắn Google Scholar trả về, không phải tóm tắt — điểm kém tin cậy hơn.», score and bar but no reference line (the
calibration used abstracts: SerpApi was off in the dev2 recordings). In the in-text demo: Russell & Norvig.
**Broken glyphs in `docs/img/in_text_vi.png`** («Kecursive», «multilin_ual», «pr_uning», «writin_»; owner, 2026-11-29):
not the highlight layer and not the app's code. Comparing, on the same page, the screenshot, the screenshot with every
highlight hidden and the pdf.js canvas's own pixels (`toDataURL`): the bad pixels are in the canvas itself, at
different places on every run, and gone in every run with the browser's GPU off (`--disable-gpu`) — the headless
browser's GPU canvas rendering on this machine (Intel UHD + RTX 2050). `tests/shoot_in_text_screens.py` now uses
software rendering, no smooth scrolling, waits until the visible pages are painted, and no longer shows the level the
UI test sets; all six `docs/img/in_text_*.png` retaken. (If a user ever sees this in a real browser, pdf.js can be
told to draw on a software canvas — not done: not seen outside the headless capture.)

**Page** (source details -> «Trích trong bài»): one card per citing sentence — «Trong bài» (the cleaned sentence, page,
click / Enter scrolls the essay), «Gần nhất trong tóm tắt nguồn» (or «Tên bài của nguồn»), «Mức gần nghĩa: N/100 ·
cao / trung bình / thấp» with a small neutral bar (low: the blue accent, never red); the caption «So với tóm tắt nguồn,
không phải toàn văn; điểm thấp không có nghĩa là trích sai — hãy tự đọc nguồn.»; not compared -> «Chưa tìm thấy đúng
tài liệu — không so.» / «Nguồn không có tóm tắt — chỉ so với tên bài.» / «Không có dữ liệu để so.»; a source with a
low sentence got «Có câu trích gần nghĩa thấp với tóm tắt.» at the top (removed in 1.2.0, levels off) — its group and
«Cần xem» were unchanged. VI / EN.

**Demo** (`demo_in_text.pdf`, replayed): Vaswani 87 high and 58 medium, Russell & Norvig 37 medium (abstract = a
Scholar snippet); LeCun, Reimers, Page, Quellmore, Okonkwo-Lindqvist on the title only; Martinez & Okafor, Breiman,
Halvorsen-Pike not compared. No sentence of the demo is low: the UI test marks the Russell & Norvig sentence low in the
JSON to show the low look. S̄ 65 and the same 10 statuses on `demo_essay.pdf`.

**Tests.** `tests/test_in_text_support.py` (marker cleaning; the maximum over abstract sentences with the real model;
no comparison for Fabricated / Not found / Unverifiable; `basis` title / none; levels; the annotation of a sentence
citing several sources). `tests/test_ui_playwright.py` part o (the three parts of a card, VI / EN; a Fabricated
source «not found»; no red at the low level; the low line; group and «to review» unchanged; 0 outbound); the contrast
check covers the new texts. Screenshots `docs/img/in_text_support_{vi,en}.png` (the self-authored in-text demo,
Vaswani et al.).

**Checks.** `tests/run_all.py`: 104 files, all pass (one key rename after the first full run: the level keys are
`ht.muc.high|medium|low`, a dotted prefix as `test_ui_i18n` expects). Demo essay replayed: S̄ 65, the same 10
statuses, `config_hash` `b68fb5c614a144c9`.

**Why a real lookup gave S̄ 64 and 7/10 on cc-test** (the owner's run of `demo_in_text.pdf`, job 99e19a03, vs the
replayed run): only entry 4, Russell & Norvig 2010, changed: replayed -> matched to a **Google Scholar** record
(recorded with SerpApi) -> Verified, score 76; real -> the cc-test container has no `SERPAPI_KEY`, so Google Scholar is
off and only CrossRef is searched; CrossRef's same-titled record is a 1996 review by Nilsson (a journal article) ->
«same title, different document type» -> Needs verification, existence 0.6, semantic not computed, score 73. S̄ 65 ->
64, «to review» 6/10 -> 7/10. Not a new Crossref record: the missing Google Scholar source. Reported only, not changed.
